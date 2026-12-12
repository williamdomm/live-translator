from livetrans.adapters.media.subtitles import Cue
from livetrans.application.batch.translate import Sectioner, SectionFeed
from livetrans.config.hardware import Hardware
from livetrans.config.profiles import PROFILES, fit_to
from livetrans.domain.types import Lang

MAC, WIN = PROFILES["mac-m1"], PROFILES["win-940mx"]


def test_reference_machines_keep_their_models():
    m1 = fit_to(MAC, Hardware("mac", 16.0, "Apple M1"))
    assert (m1.mt, m1.memory_llm, m1.mt_slots, m1.overlap_stages) == ("hymt3-7b-q4", "qwen3-4b-q4", 2, False)
    mx = fit_to(WIN, Hardware("windows", 12.0, "NVIDIA GeForce 940MX", 2.0))
    # two contexts ran the 2 GB card out of memory: one scene at a time there, two from 3 GB
    assert (mx.mt, mx.gpu_memory_mb, mx.mt_slots, mx.overlap_stages) == ("hymt3-1.8b-q4", 2048, 1, True)
    assert fit_to(WIN, Hardware("windows", 16.0, "NVIDIA GeForce GTX 1060 3GB", 3.0)).mt_slots == 2
    assert mx.context_lines == WIN.context_lines
    # Windows reports a little less than the installed 12 GB; the 940MX laptop measured 11.89
    reported = fit_to(WIN, Hardware("windows", 11.89, "NVIDIA GeForce 940MX", 2.0))
    assert reported.overlap_stages


def test_smaller_machines_step_down_and_larger_ones_step_up():
    small = fit_to(MAC, Hardware("mac", 8.0, "Apple M1"))
    assert (small.mt, small.memory_llm, small.mt_slots, small.overlap_stages) == (
        "hymt3-1.8b-q4",
        None,
        1,
        False,
    )
    big = fit_to(MAC, Hardware("mac", 64.0, "Apple M4 Max"))
    assert (big.mt, big.mt_slots) == ("hymt3-7b-q4", 4)
    rtx = fit_to(WIN, Hardware("windows", 32.0, "NVIDIA GeForce RTX 4070", 12.0))
    assert (rtx.mt, rtx.mt_slots, rtx.memory_llm, rtx.gpu_memory_mb) == (
        "hymt3-7b-q4",
        3,
        "qwen3-4b-q4",
        12288,
    )
    split = fit_to(WIN, Hardware("windows", 16.0, "NVIDIA GeForce RTX 3050", 6.0))
    assert split.mt == "hymt3-7b-q4" and not split.overlap_stages  # 7B spills onto the processor
    low_ram = fit_to(WIN, Hardware("windows", 8.0, "NVIDIA GeForce 940MX", 2.0))
    assert not low_ram.overlap_stages  # no room for recognition and translation together


def test_unknown_values_never_step_up():
    unknown = fit_to(WIN, Hardware("windows"))
    assert unknown.mt == "hymt3-1.8b-q4" and not unknown.overlap_stages and unknown.gpu_memory_mb == 2048


def test_sectioner_hands_over_after_long_silence_and_merges():
    feed = SectionFeed()
    sectioner = Sectioner(feed, Lang.EN, max_lines=3)
    sectioner.add([Cue(0, 1, "I told you"), Cue(1.5, 2, "to keep it."), Cue(3, 4, "No.")])
    assert feed.lines == 0  # the scene may go on
    sectioner.add([Cue(20, 21, "Later."), Cue(22, 23, "Run."), Cue(24, 25, "Hide."), Cue(30, 31, "Now.")])
    sectioner.close()
    sections = []
    while (s := feed._queue.get_nowait()) is not None:
        sections.append([c.text for c in s])
    assert sections[0] == ["I told you to keep it.", "No."]
    assert sum(len(s) for s in sections) == 6 and all(len(s) <= 3 for s in sections)
