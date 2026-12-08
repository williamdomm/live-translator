"""ffmpeg / ffprobe wrappers. Works the same on Windows and macOS (argument lists, no shell)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

TEXT_SUB_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}
IMAGE_SUB_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}


def require(tool: str) -> str:
    exe = shutil.which(tool)
    if exe:
        return exe
    hint = {"win32": "winget install Gyan.FFmpeg", "darwin": "brew install ffmpeg"}.get(sys.platform,
                                                                                        "install ffmpeg")
    raise SystemExit(f"`{tool}` not found on PATH. Install it: {hint}")


def run(args: list[str]) -> None:
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-8:])
        raise RuntimeError(f"{Path(args[0]).name} failed ({proc.returncode}):\n{tail}")


@dataclass
class Stream:
    index: int
    kind: str          # audio | subtitle | video
    codec: str
    language: str | None = None
    title: str | None = None


@dataclass
class MediaInfo:
    path: Path
    duration: float
    streams: list[Stream] = field(default_factory=list)

    def of(self, kind: str) -> list[Stream]:
        return [s for s in self.streams if s.kind == kind]


def probe(path: Path) -> MediaInfo:
    out = subprocess.run([require("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams",
                          "-show_format", str(path)], capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe cannot read {path}: {out.stderr.strip()[:300]}")
    data = json.loads(out.stdout)
    streams = [Stream(s["index"], s.get("codec_type", ""), s.get("codec_name", ""),
                      (s.get("tags") or {}).get("language"), (s.get("tags") or {}).get("title"))
               for s in data.get("streams", [])]
    return MediaInfo(path, float((data.get("format") or {}).get("duration") or 0), streams)


def extract_subtitle(video: Path, stream_index: int, out_srt: Path) -> None:
    run([require("ffmpeg"), "-y", "-v", "error", "-i", str(video), "-map", f"0:{stream_index}",
         "-c:s", "srt", str(out_srt)])


def extract_audio(video: Path, out_wav: Path, sample_rate: int = 16_000) -> None:
    run([require("ffmpeg"), "-y", "-v", "error", "-i", str(video), "-map", "0:a:0", "-vn", "-ac", "1",
         "-ar", str(sample_rate), "-c:a", "pcm_s16le", str(out_wav)])


def time_stretch(samples, sample_rate: int, factor: float):
    """Speed speech up by `factor` without changing pitch (ffmpeg atempo, 0.5-2.0)."""
    import numpy as np

    if abs(factor - 1.0) < 0.02 or len(samples) == 0:
        return samples
    proc = subprocess.run(
        [require("ffmpeg"), "-v", "error", "-f", "f32le", "-ar", str(sample_rate), "-ac", "1", "-i", "pipe:0",
         "-filter:a", f"atempo={min(2.0, max(0.5, factor)):.4f}", "-f", "f32le", "pipe:1"],
        input=np.asarray(samples, dtype=np.float32).tobytes(), capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode(errors="replace")[-300:])
    return np.frombuffer(proc.stdout, dtype=np.float32)


def mix_voice_over(video: Path, dub_wav: Path, out_audio: Path) -> None:
    """Original audio ducked under the voice-over (sidechain), like Vietnamese 'thuyết minh'."""
    graph = ("[0:a:0]aresample=48000,aformat=channel_layouts=stereo[o];"
             "[1:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[d1][d2];"
             "[o][d1]sidechaincompress=threshold=0.015:ratio=12:attack=15:release=350[duck];"
             "[duck][d2]amix=inputs=2:normalize=0:duration=first[mix]")
    run([require("ffmpeg"), "-y", "-v", "error", "-i", str(video), "-i", str(dub_wav), "-filter_complex", graph,
         "-map", "[mix]", "-c:a", "aac", "-b:a", "192k", str(out_audio)])


def mux(video: Path, out: Path, info: MediaInfo, *, srt: Path | None = None, audio: Path | None = None,
        lang3: str = "vie", audio_title: str = "Thuyết minh", sub_title: str = "Livetrans") -> None:
    """Copy every original stream into an MKV and add the new subtitle / audio track as default."""
    args = [require("ffmpeg"), "-y", "-v", "error", "-i", str(video)]
    extra = []
    if audio:
        args += ["-i", str(audio)]
        extra.append(("a", len(extra) + 1))
    if srt:
        args += ["-i", str(srt)]
        extra.append(("s", len(extra) + 1))
    args += ["-map", "0"]
    for _, i in extra:
        args += ["-map", f"{i}:0"]
    args += ["-c", "copy"]
    n_audio, n_sub = len(info.of("audio")), len(info.of("subtitle"))
    for kind, _ in extra:
        if kind == "a":
            args += [f"-metadata:s:a:{n_audio}", f"language={lang3}", f"-metadata:s:a:{n_audio}",
                     f"title={audio_title}", "-disposition:a", "0", f"-disposition:a:{n_audio}", "default"]
        else:
            # SRT is copied as-is into MKV; existing PGS/ASS tracks stay untouched.
            args += [f"-metadata:s:s:{n_sub}", f"language={lang3}", f"-metadata:s:s:{n_sub}",
                     f"title={sub_title}", "-disposition:s", "0", f"-disposition:s:{n_sub}", "default"]
    run(args + [str(out)])
