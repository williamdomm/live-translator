"""Video/audio I/O. Probing uses PyAV (bundled FFmpeg libraries); transforms run the ffmpeg binary that
imageio-ffmpeg ships, so neither Windows nor macOS needs a separate FFmpeg install.
A system ffmpeg on PATH is used as a fallback.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from livetrans.config.runtime import no_window_flags
from livetrans.domain.ports import FloatArray
from livetrans.errors import MediaError, ToolMissingError

TEXT_SUB_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}
# Silence where a track starts late or has a gap, so a position in the audio is a position in the film.
_IN_SYNC = "aresample={rate}:async=1:first_pts=0"
IMAGE_SUB_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}


@lru_cache(maxsize=1)
def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError):
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
    raise ToolMissingError(
        "ffmpeg not available: install the 'batch' extra (imageio-ffmpeg) or ffmpeg itself."
    )


def _run(args: list[str]) -> None:
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-y", "-v", "error", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        # the windowed desktop app has no console: without this Windows opens one for ffmpeg, and closing
        # it kills the run (exit code 0xC000013A)
        creationflags=no_window_flags(),
    )
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-8:])
        raise MediaError(f"ffmpeg failed ({proc.returncode}):\n{tail}")


def _run_to(out: Path, container: str, args: list[str]) -> None:
    """Write `out` through a `.part` file: a run that is cut off never leaves a broken file that looks
    finished (and, for the voice-over, would be reused)."""
    part = out.with_name(out.name + ".part")
    try:
        _run([*args, "-f", container, str(part)])
        part.replace(out)
    finally:
        part.unlink(missing_ok=True)


@dataclass
class Stream:
    index: int
    kind: str  # audio | subtitle | video
    codec: str
    language: str | None = None
    title: str | None = None
    forced: bool = False  # subtitles for foreign-language lines only, not the whole dialogue
    commentary: bool = False  # people talking about the film, or describing it


@dataclass
class MediaInfo:
    path: Path
    duration: float
    streams: list[Stream] = field(default_factory=list)

    def of(self, kind: str) -> list[Stream]:
        return [s for s in self.streams if s.kind == kind]


def _says(stream: Any, word: str) -> bool:
    return word in (stream.metadata.get("title") or "").lower()


def probe(path: Path) -> MediaInfo:
    import av
    from av.stream import Disposition

    try:
        with av.open(str(path)) as container:
            streams = [
                Stream(
                    s.index,
                    s.type,
                    s.codec_context.name if s.codec_context else "",
                    s.metadata.get("language"),
                    s.metadata.get("title"),
                    forced=bool(s.disposition & Disposition.forced) or _says(s, "forced"),
                    commentary=bool(s.disposition & (Disposition.comment | Disposition.visual_impaired))
                    or _says(s, "commentary"),
                )
                for s in container.streams
            ]
            duration = (container.duration or 0) / av.time_base
    except av.error.FFmpegError as exc:
        raise MediaError(f"cannot read {path.name}: {exc}") from exc
    return MediaInfo(path, float(duration), streams)


def extract_subtitle(video: Path, stream_index: int, out_srt: Path) -> None:
    _run(["-i", str(video), "-map", f"0:{stream_index}", "-c:s", "srt", str(out_srt)])


def extract_audio(video: Path, out_wav: Path, sample_rate: int = 16_000, track: int = 0) -> None:
    """`track`: which of the video's audio tracks, counted from 0."""
    _run(
        [
            "-i",
            str(video),
            "-map",
            f"0:a:{track}",
            "-vn",
            "-af",
            _IN_SYNC.format(rate=sample_rate),
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ]
    )


def time_stretch(samples: FloatArray, sample_rate: int, factor: float) -> FloatArray:
    """Speed speech up by `factor` without changing pitch (ffmpeg atempo, 0.5-2.0)."""
    if abs(factor - 1.0) < 0.02 or len(samples) == 0:
        return samples
    proc = subprocess.run(
        [
            ffmpeg_exe(),
            "-v",
            "error",
            "-f",
            "f32le",
            "-ar",
            str(sample_rate),
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-filter:a",
            f"atempo={min(2.0, max(0.5, factor)):.4f}",
            "-f",
            "f32le",
            "pipe:1",
        ],
        input=np.asarray(samples, dtype=np.float32).tobytes(),
        capture_output=True,
        check=False,
        creationflags=no_window_flags(),
    )
    if proc.returncode != 0:
        raise MediaError(proc.stderr.decode(errors="replace")[-300:])
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def mix_voice_over(video: Path, dub_wav: Path, out_audio: Path, track: int = 0) -> None:
    """Original audio ducked under the voice-over (sidechain compression), as in a broadcast voice-over."""
    graph = (
        f"[0:a:{track}]{_IN_SYNC.format(rate=48000)},aformat=channel_layouts=stereo[o];"
        "[1:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[d1][d2];"
        "[o][d1]sidechaincompress=threshold=0.015:ratio=12:attack=15:release=350[duck];"
        "[duck][d2]amix=inputs=2:normalize=0:duration=first[mix]"
    )
    _run_to(
        out_audio,
        "ipod",  # .m4a
        [
            "-i",
            str(video),
            "-i",
            str(dub_wav),
            "-filter_complex",
            graph,
            "-map",
            "[mix]",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
        ],
    )


def mux(
    video: Path,
    out: Path,
    info: MediaInfo,
    *,
    srt: Path | None = None,
    audio: Path | None = None,
    lang3: str = "vie",
    audio_title: str = "Voice-over",
    sub_title: str = "Livetrans",
) -> None:
    """Copy every original stream into an MKV and add the new subtitle / audio track as default."""
    args = ["-i", str(video)]
    extra: list[str] = []
    if audio:
        args += ["-i", str(audio)]
        extra.append("a")
    if srt:
        args += ["-i", str(srt)]
        extra.append("s")
    args += ["-map", "0", "-dn", "-ignore_unknown"]  # timecode and other data tracks: not allowed in MKV
    for i, _ in enumerate(extra, 1):
        args += ["-map", f"{i}:0"]
    args += ["-c", "copy"]
    for i, s in enumerate(info.of("subtitle")):
        if s.codec == "mov_text":  # MP4's own subtitle format does not exist in MKV
            args += [f"-c:s:{i}", "srt"]
    n_audio, n_sub = len(info.of("audio")), len(info.of("subtitle"))
    if "a" in extra:
        args += [
            f"-metadata:s:a:{n_audio}",
            f"language={lang3}",
            f"-metadata:s:a:{n_audio}",
            f"title={audio_title}",
            "-disposition:a",
            "0",
            f"-disposition:a:{n_audio}",
            "default",
        ]
    if "s" in extra:  # SRT is copied as-is into MKV; existing PGS/ASS tracks stay untouched
        args += [
            f"-metadata:s:s:{n_sub}",
            f"language={lang3}",
            f"-metadata:s:s:{n_sub}",
            f"title={sub_title}",
            "-disposition:s",
            "0",
            f"-disposition:s:{n_sub}",
            "default",
        ]
    _run_to(out, "matroska", args)
