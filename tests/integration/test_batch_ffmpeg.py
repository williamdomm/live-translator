"""End-to-end batch run on a generated video with the bundled ffmpeg (fake translator, no models)."""

import subprocess

import pytest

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
