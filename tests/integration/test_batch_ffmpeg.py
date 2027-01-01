"""End-to-end batch run on a generated video with the bundled ffmpeg (fake translator, no models)."""

import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from livetrans.adapters.media import ffmpeg as media
from livetrans.application.batch.job import BatchOptions, plan_video, run_video
from livetrans.config.profiles import PROFILES
from livetrans.domain.types import Lang
from livetrans.testing.fakes import FakeTranslator

pytest.importorskip("av")
pytest.importorskip("imageio_ffmpeg")

SRT = """1
00:00:01,000 --> 00:00:02,500
<i>If you walk out that door,</i>

2
00:00:02,700 --> 00:00:04,000
don't bother coming back.

3
00:00:20,000 --> 00:00:21,000
{\\an8}Mark, wait!
"""


class FakeEngines:
    profile = PROFILES["win-940mx"]

    def __init__(self):
        self.mt = FakeTranslator()

    def translator(self):
        return self.mt

    def memory(self):
        return None


@pytest.fixture
def clip(tmp_path):
    srt = tmp_path / "in.srt"
    srt.write_text(SRT, encoding="utf-8")
    video = tmp_path / "clip.mkv"
    subprocess.run(
        [
            media.ffmpeg_exe(),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=160x90:d=25",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=300:duration=25",
            "-i",
            str(srt),
            "-map",
            "0",
            "-map",
            "1",
            "-map",
            "2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-c:s",
            "srt",
            "-metadata:s:s:0",
            "language=eng",
            "-shortest",
            str(video),
        ],
        check=True,
    )
    return video


@pytest.mark.integration
async def test_end_to_end_with_real_ffmpeg(tmp_path, clip):
    video = clip
    opts = BatchOptions(frozenset({"text"}), Lang.VI, out_dir=tmp_path / "out")
    plan = plan_video(video, opts, FakeEngines.profile)
    assert plan.source == "stream" and plan.source_lang is Lang.EN
    out = await run_video(plan, opts, FakeEngines(), log=lambda m: None)
    info = media.probe(out["video"])
    subs = info.of("subtitle")
    assert len(subs) == 2 and subs[-1].language == "vie"


@pytest.mark.integration
def test_a_cut_off_mux_leaves_no_broken_video(tmp_path, clip, monkeypatch):
    out = tmp_path / "film.vi.mkv"
    info = media.probe(clip)

    def cut_off(args):
        Path(args[-1]).write_bytes(b"half a file")
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(media, "_run", cut_off)
        with pytest.raises(KeyboardInterrupt):
            media.mux(clip, out, info)
    assert not out.exists() and not list(tmp_path.glob("*.part"))
    media.mux(clip, out, info)
    assert media.probe(out).of("video")


@pytest.mark.integration
def test_the_voice_over_is_mixed_into_an_m4a(tmp_path, clip):
    wav, mixed = tmp_path / "a.wav", tmp_path / "voice.m4a"
    media.extract_audio(clip, wav)
    media.mix_voice_over(clip, wav, mixed)
    assert media.probe(mixed).of("audio")[0].codec == "aac"


@pytest.mark.integration
def test_an_mp4_with_subtitles_and_timecode_can_be_muxed(tmp_path, clip):
    mp4, out, srt = tmp_path / "film.mp4", tmp_path / "film.vi.mkv", tmp_path / "new.srt"
    srt.write_text("1\n00:00:00,500 --> 00:00:02,000\nxin chào\n", encoding="utf-8")
    convert = ["-c", "copy", "-c:s", "mov_text", "-timecode", "00:00:00:00"]
    subprocess.run([media.ffmpeg_exe(), "-v", "error", "-i", str(clip), *convert, str(mp4)], check=True)
    info = media.probe(mp4)
    assert info.of("subtitle")[0].codec == "mov_text" and info.of("data")
    media.mux(mp4, out, info, srt=srt)
    assert [s.language for s in media.probe(out).of("subtitle")] == ["eng", "vie"]


@pytest.mark.integration
def test_audio_that_starts_late_keeps_its_place_in_the_film(tmp_path):
    film, wav, mixed = tmp_path / "late.mkv", tmp_path / "a.wav", tmp_path / "voice.m4a"
    inputs = ["-f", "lavfi", "-i", "testsrc=s=64x64:d=6", "-itsoffset", "3", "-f", "lavfi", "-i", "sine=d=3"]
    subprocess.run([media.ffmpeg_exe(), "-v", "error", *inputs, "-c:a", "aac", str(film)], check=True)
    media.extract_audio(film, wav)
    silence = tmp_path / "silence.wav"
    sf.write(silence, np.zeros(6 * 16_000), 16_000)
    media.mix_voice_over(film, silence, mixed)
    media.extract_audio(mixed, tmp_path / "b.wav")
    for heard in (wav, tmp_path / "b.wav"):
        samples, rate = sf.read(heard)
        assert np.argmax(np.abs(samples) > 0.02) / rate == pytest.approx(3.0, abs=0.1)
