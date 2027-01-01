import pytest

from livetrans.adapters.media import ffmpeg as media
from livetrans.adapters.media.subtitles import (
    Cue,
    lang_from_tag,
    parse_subtitles,
    read_subtitles,
    wrap,
    write_srt,
)
from livetrans.application.batch.discover import find_videos, parse_selection, sidecar_subtitles
from livetrans.application.batch.job import BatchOptions, clashing_names, plan_video, run_video
from livetrans.application.batch.translate import merge_cues, section_size, split_sections, translate_cues
from livetrans.config.profiles import PROFILES
from livetrans.domain.text import detect_lang
from livetrans.domain.types import Lang
from livetrans.testing.fakes import FakeTranslator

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


def test_srt_roundtrip_and_cleanup(tmp_path):
    cues = parse_subtitles(SRT)
    assert [c.text for c in cues] == [
        "If you walk out that door,",
        "don't bother coming back.",
        "Mark, wait!",
    ]
    assert cues[1].start == 2.7 and cues[2].end == 21.0
    for c in cues:
        c.translation = "Một câu dịch rất dài để kiểm tra việc tự xuống dòng của phụ đề tiếng Việt nhé"
    p = tmp_path / "x.srt"
    write_srt(cues, p, Lang.VI, bilingual=True)
    back = read_subtitles(p)
    assert len(back) == 3 and back[0].start == 1.0 and "If you walk" in back[0].text
    assert "\n" in p.read_text(encoding="utf-8").split("\n\n")[0]


def test_detect_lang():
    assert detect_lang("Where were you last night?") is Lang.EN
    assert detect_lang("おじいちゃん、まだ起きてるの？") is Lang.JA
    assert detect_lang("陛下，边关急报！") is Lang.ZH
    assert detect_lang("Tối qua anh đi đâu vậy?") is Lang.VI


def test_selection():
    assert parse_selection("all", 4) == [0, 1, 2, 3]
    assert parse_selection("1,3-4", 5) == [0, 2, 3]
    with pytest.raises(ValueError, match="outside"):
        parse_selection("7", 5)


def test_find_videos_and_sidecars(tmp_path):
    (tmp_path / "s1").mkdir()
    for name in ["b.mkv", "a.mp4", "notes.txt", "s1/c.avi", "a.en.srt", "a.vie.srt"]:
        (tmp_path / name).write_text("x", encoding="utf-8")
    vids = find_videos([tmp_path])
    assert [v.name for v in vids] == ["a.mp4", "b.mkv", "c.avi"]
    assert [v.name for v in find_videos([tmp_path], recursive=False)] == ["a.mp4", "b.mkv"]
    assert [(p.name, t) for p, t in sidecar_subtitles(tmp_path / "a.mp4")] == [
        ("a.en.srt", "en"),
        ("a.vie.srt", "vie"),
    ]


def fake_probe(streams, duration=600.0):
    return lambda path: media.MediaInfo(path, duration, [media.Stream(*s) for s in streams])


V = [(0, "video", "h264"), (1, "audio", "aac", "eng")]


def test_plan_prefers_text_subs_and_reuses_target(tmp_path):
    video = tmp_path / "m.mkv"
    video.write_text("x", encoding="utf-8")
    prof = PROFILES["win-940mx"]
    opts = BatchOptions(to=frozenset({"text"}), target=Lang.VI)
    plan = plan_video(video, opts, prof, fake_probe([*V, (2, "subtitle", "subrip", "eng")]))
    assert (plan.source, plan.source_ref, plan.source_lang) == ("stream", 2, Lang.EN)
    (tmp_path / "m.en.srt").write_text(SRT, encoding="utf-8")
    plan = plan_video(
        video,
        opts,
        prof,
        fake_probe([*V, (2, "subtitle", "subrip", "eng"), (3, "subtitle", "subrip", "vie")]),
    )
    assert plan.source == "sidecar" and plan.est_lines == 3
    assert plan.existing_target == ("stream", 3) and any("reusing" in n for n in plan.notes)


def test_plan_falls_back_to_audio_when_subs_are_images(tmp_path):
    video = tmp_path / "m.mkv"
    video.write_text("x", encoding="utf-8")
    plan = plan_video(
        video,
        BatchOptions(frozenset({"speech"}), Lang.VI),
        PROFILES["mac-m1"],
        fake_probe([*V, (2, "subtitle", "hdmv_pgs_subtitle", "eng")], duration=3600),
    )
    assert plan.source == "audio" and any("image subtitles" in n for n in plan.notes)
    assert plan.est_s > 0


def test_merge_cues_uses_gaps_between_cues():
    cues = parse_subtitles(SRT)
    merged = merge_cues(cues, Lang.EN)
    assert [c.text for c in merged] == ["If you walk out that door, don't bother coming back.", "Mark, wait!"]
    assert (merged[0].start, merged[0].end) == (1.0, 4.0)
    far = [Cue(0, 1, "Wait,"), Cue(5, 6, "no.")]  # 4 s apart: not one sentence
    assert len(merge_cues(far, Lang.EN)) == 2


def test_recognized_line_without_closing_punctuation_joins_the_next():
    cut = [Cue(16.79, 17.35, "I told you"), Cue(17.91, 18.6, "to keep it with you."), Cue(18.61, 19.0, "Go.")]
    merged = merge_cues(cut, Lang.EN, recognized=True)
    assert [c.text for c in merged] == ["I told you to keep it with you.", "Go."]
    # subtitle files often drop final periods: there it is no signal
    assert len(merge_cues(cut[:2], Lang.EN)) == 2
    # and a long pause still ends the line
    late = [Cue(0, 1, "I told you"), Cue(2.5, 3, "Run.")]
    assert len(merge_cues(late, Lang.EN, recognized=True)) == 2


async def test_translate_cues_lookahead_resume_and_scene_cut():
    cues = [Cue(0, 1, "a"), Cue(1, 2, "b"), Cue(2, 3, "c"), Cue(40, 41, "d")]
    mt = FakeTranslator()
    saved = []
    out = await translate_cues(
        cues, Lang.EN, Lang.VI, mt, lookahead=2, on_progress=saved.append, save_every=2
    )
    assert [c.translation for c in out] == ["[vi] a", "[vi] b", "[vi] c", "[vi] d"]
    assert mt.contexts[0].upcoming == ("b", "c") and mt.contexts[2].upcoming == ()  # "d" is another scene
    assert len(mt.contexts[2].lines) == 2 and mt.contexts[3].lines == ()  # 37 s gap = new scene
    assert saved
    mt2 = FakeTranslator()
    again = await translate_cues(cues, Lang.EN, Lang.VI, mt2, done=out[:3])
    assert mt2.calls == 1 and again[3].translation == "[vi] d"


def test_build_dub_fits_lines_without_ffmpeg(tmp_path):
    np = pytest.importorskip("numpy")
    sf = pytest.importorskip("soundfile")
    from livetrans.application.batch.dub import build_dub

    class Synth:
        sample_rate = 100

        def synthesize(self, text):
            return np.ones(int(len(text) * 10), np.float32) * 0.5, None  # 0.1 s per character

    calls = []

    def stretch(a, sr, f):
        calls.append(round(f, 2))
        return a[: int(len(a) / f)]

    cues = [
        Cue(0, 1, "x", "aaaaa"),
        Cue(1, 2, "y", "bbbbbbbbbbbbbbbbbbbb"),
        Cue(2, 2.2, "-", ""),
        Cue(2.5, 3, "z", "c"),
    ]
    out = tmp_path / "dub.wav"
    stats = build_dub(cues, Synth(), 5.0, stretch, out, max_speed=1.35, subtype="FLOAT")
    track, sr = sf.read(out, dtype="float32")
    assert sr == 100
    # line 2 needs 2.0 s but has 1.42 s before line 4 -> capped at x1.35 -> 1.48 s
    assert stats.lines == 3 and stats.sped_up == 1 and calls == [1.35]
    assert track[0] == 0.5 and len(track) == 550
    assert track[250] == 0 and track[256] == 0.5  # line 4 waits for line 2 to finish (+gap)


def test_build_dub_turns_down_only_the_line_that_clips(tmp_path):
    np = pytest.importorskip("numpy")
    sf = pytest.importorskip("soundfile")
    from livetrans.application.batch.dub import build_dub

    class Synth:
        sample_rate = 100

        def synthesize(self, text):
            return np.full(50, 2.0 if text == "loud" else 0.5, np.float32), None

    cues = [Cue(0, 1, "a", "loud"), Cue(2, 3, "b", "soft")]
    out = tmp_path / "dub.wav"
    build_dub(cues, Synth(), 4.0, lambda a, sr, f: a, out, subtype="FLOAT")
    track, _ = sf.read(out, dtype="float32")
    assert len(track) == 450 and abs(track[10] - 0.99) < 1e-6 and track[210] == 0.5


class FakeEngines:
    profile = PROFILES["win-940mx"]

    def __init__(self):
        self.mt = FakeTranslator()

    def translator(self):
        return self.mt

    def memory(self):
        return None


async def test_run_video_text_from_sidecar_and_resume(tmp_path):
    video = tmp_path / "m.mkv"
    video.write_text("x", encoding="utf-8")
    (tmp_path / "m.en.srt").write_text(SRT, encoding="utf-8")
    opts = BatchOptions(frozenset({"text"}), Lang.VI, out_dir=tmp_path / "out", mux=False)
    plan = plan_video(video, opts, FakeEngines.profile, fake_probe(V))
    eng = FakeEngines()
    out = await run_video(plan, opts, eng, log=lambda m: None)
    cues = read_subtitles(out["srt"])
    assert [c.text for c in cues] == [
        "[vi] If you walk out that door, don't bother coming back.",
        "[vi] Mark, wait!",
    ]
    eng2 = FakeEngines()
    await run_video(plan, opts, eng2, log=lambda m: None)
    assert eng2.mt.calls == 0  # everything came from the work folder


def test_engines_continue_without_missing_memory_model(tmp_path, monkeypatch):
    from livetrans.application.batch.engines import Engines
    from livetrans.config.settings import get_settings

    monkeypatch.setenv("LIVETRANS_MODELS_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        with Engines(PROFILES["mac-m1"], allow_download=False, log_dir=tmp_path) as eng:
            assert eng.memory() is None  # Qwen3-4B GGUF absent and downloads not allowed
    finally:
        get_settings.cache_clear()


def test_find_videos_skips_our_own_outputs(tmp_path):
    for name in ["film.mkv", "film.vi.mkv", "other.en.mkv"]:
        (tmp_path / name).write_text("x", encoding="utf-8")
    (tmp_path / "film.livetrans").mkdir()
    # film.vi.mkv is ours (work folder next to it); other.en.mkv is a user file
    assert [v.name for v in find_videos([tmp_path])] == ["film.mkv", "other.en.mkv"]


async def test_short_line_that_drifts_to_the_next_line_is_retried_without_lookahead():
    class Drifty:
        def __init__(self):
            self.calls = []

        async def translate(self, seg, target, ctx):
            self.calls.append(ctx.upcoming)
            if ctx.upcoming and seg.text == "Star Wars":
                yield "Thuyền trưởng, chúng ta phải hủy bỏ ngay bây giờ!"  # the next line, not this one
            else:
                yield f"[{seg.text}]"

    mt = Drifty()
    cues = [Cue(0, 1, "Star Wars"), Cue(2, 3, "Captain, we have to abort!")]
    out = await translate_cues(cues, Lang.EN, Lang.VI, mt, lookahead=1)
    assert out[0].translation == "[Star Wars]"
    assert mt.calls[0] == ("Captain, we have to abort!",) and mt.calls[1] == ()


async def test_line_that_copies_an_earlier_translation_is_retried_on_its_own():
    class Copycat:
        def __init__(self):
            self.contexts = []

        async def translate(self, seg, target, ctx):
            self.contexts.append(len(ctx.lines))
            if seg.text == "Holy shit, we're so fucked." and ctx.lines:
                yield ctx.lines[0].translation  # repeats line 1 instead of translating line 2
            else:
                yield f"[{seg.text}]"

    mt = Copycat()
    cues = [Cue(0, 1, "Shut up!"), Cue(5, 6, "Holy shit, we're so fucked.")]
    out = await translate_cues(cues, Lang.EN, Lang.VI, mt, lookahead=0)
    assert out[1].translation == "[Holy shit, we're so fucked.]"
    assert mt.contexts == [0, 1, 0]


def test_whisper_segment_filter():
    from livetrans.adapters.stt.whisper import keep_detected_speech as keep

    assert keep(0.1, -0.3, 1.5, "We have to go.")
    assert keep(0.1, -1.4, 1.5, "Run!")  # a short shout often has low confidence: still speech
    assert keep(0.8, -0.3, 1.5, "No!")  # "not speech" alone is not enough to drop detected speech
    assert not keep(0.8, -1.4, 1.5, "Hmm")  # both signals agree: not speech
    assert not keep(0.1, -0.3, 2.9, "go go go go go go go go go go")  # repetitive loop
    assert not keep(0.1, -0.3, 1.5, "Transcribed by ESO. Translated by —")
    assert not keep(0.1, -0.3, 1.5, " Subtitles by the Amara.org community")
    assert not keep(0.1, -0.3, 1.5, "Thanks for watching!")
    assert keep(0.1, -0.3, 1.5, "Thank you.")  # real dialogue
    assert keep(0.1, -0.3, 1.5, "He translated the letter by hand.")


def test_engines_keep_one_heavy_model_group_in_memory(tmp_path):
    from livetrans.application.batch.engines import Engines

    released = []

    class Model:
        def __init__(self, name):
            self.name = name

        def release(self):
            released.append(self.name)

    class Server:  # stands in for a llama-server process
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            released.append("llama-server")

    eng = Engines(PROFILES["mac-m1"], allow_download=False, log_dir=tmp_path)
    eng._stt, eng._synth = Model("whisper"), Model("vieneu")
    eng._translator = eng._llm_stack.enter_context(Server())
    eng._only("tts")
    assert released == ["whisper", "llama-server"] and eng._synth is not None
    eng._only("stt")
    assert released[-1] == "vieneu" and eng._synth is None
    released.clear()
    eng.release_all()
    assert released == []  # nothing left to free


def test_videos_that_would_share_results_are_found(tmp_path):
    a, b, c = tmp_path / "s1" / "Ep1.mkv", tmp_path / "s2" / "ep1.mp4", tmp_path / "s1" / "Ep2.mkv"
    assert clashing_names([a, c]) == []
    assert clashing_names([a, a]) == []  # the same file twice is not a clash
    assert clashing_names([a, b, c]) == ["ep1"]


def test_wrap_never_makes_a_third_line():
    text = "Từ phía bắc tới đây rồi. Đi cầu thang. Tao yểm trợ. Lên đi, lên đi, lên đi!"
    lines = wrap(text, Lang.VI).split("\n")
    assert len(lines) == 2
    assert " ".join(lines) == text
    assert abs(len(lines[0]) - len(lines[1])) < 12
    assert wrap("Nằm xuống!", Lang.VI) == "Nằm xuống!"
    assert wrap("援護する、行け行け行け！", Lang.JA) == "援護する、行け行け行け！"


def test_sections_split_at_long_silences_cuts_and_size():
    cues = [Cue(t, t + 1, f"l{t}") for t in (0, 2, 4, 30, 32, 34, 36, 50, 52)]
    assert split_sections(cues) == [(0, 3), (3, 7), (7, 9)]  # 26 s and 14 s of silence
    assert split_sections(cues, gap_s=20) == [(0, 3), (3, 9)]
    assert split_sections(cues, cuts=[33.0]) == [(0, 3), (3, 5), (5, 7), (7, 9)]
    sized = split_sections(cues, gap_s=100, max_lines=4)
    assert all(b - a <= 4 for a, b in sized) and sized[0] == (0, 3)  # cut at the longest pause first
    assert section_size(500, 1) == 0 and section_size(500, 2) == 84 and section_size(60, 4) == 40


async def test_slots_translate_sections_at_once_in_film_order():
    class Pinned(FakeTranslator):
        def __init__(self) -> None:
            super().__init__(token_delay_s=0.001)
            self.slots: list[int] = []

        def for_slot(self, slot: int) -> FakeTranslator:
            self.slots.append(slot)
            return self

    cues = [Cue(t * 20, t * 20 + 1, f"line {t}") for t in range(6)]  # six scenes
    mt = Pinned()
    out = await translate_cues(cues, Lang.EN, Lang.VI, mt, slots=3)
    assert [c.text for c in out] == [c.text for c in cues]
    assert all(c.translation == f"[vi] {c.text}" for c in out)
    assert sorted(mt.slots) == [0, 1, 2]
    again = await translate_cues(cues, Lang.EN, Lang.VI, FakeTranslator(), done=out[:4], slots=3)
    assert [c.translation for c in again] == [c.translation for c in out]  # resumed by line, not index


def test_episodes_are_listed_in_natural_order(tmp_path):
    for name in ("Show E10.mkv", "show e2.mkv", "Show E1.mkv", "Show E02b.mkv"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    assert [v.name for v in find_videos([tmp_path])] == [
        "Show E1.mkv",
        "show e2.mkv",
        "Show E02b.mkv",
        "Show E10.mkv",
    ]


def test_missing_paths_stop_the_command_line_but_not_the_app(tmp_path):
    film = tmp_path / "film.mkv"
    film.write_text("x", encoding="utf-8")
    gone = tmp_path / "renamed while dragging.mkv"
    with pytest.raises(SystemExit):
        find_videos([film, gone])
    assert find_videos([film, gone], strict=False) == [film]


@pytest.mark.parametrize("damage", ['[{"start": 0, "en', "", '[{"unknown": 1}]'])
async def test_a_damaged_result_from_an_earlier_run_is_redone(tmp_path, damage):
    video = tmp_path / "m.mkv"
    video.write_text("x", encoding="utf-8")
    (tmp_path / "m.en.srt").write_text(SRT, encoding="utf-8")
    opts = BatchOptions(frozenset({"text"}), Lang.VI, mux=False)
    plan = plan_video(video, opts, FakeEngines.profile, fake_probe(V))
    await run_video(plan, opts, FakeEngines(), log=lambda m: None)
    for name in ("source.json", "translated.vi.json"):
        (tmp_path / "m.livetrans" / name).write_text(damage, encoding="utf-8")
    messages: list[str] = []
    again = FakeEngines()
    out = await run_video(plan, opts, again, log=messages.append)
    assert again.mt.calls == 2 and len(read_subtitles(out["srt"])) == 2
    assert sum("is damaged" in m for m in messages) == 2


async def test_a_folder_that_cannot_be_written_is_reported_before_any_work(tmp_path):
    from livetrans.errors import MediaError

    video = tmp_path / "m.mkv"
    video.write_text("x", encoding="utf-8")
    (tmp_path / "m.en.srt").write_text(SRT, encoding="utf-8")
    not_a_folder = tmp_path / "results"
    not_a_folder.write_text("x", encoding="utf-8")
    opts = BatchOptions(frozenset({"text"}), Lang.VI, out_dir=not_a_folder, mux=False)
    engines = FakeEngines()
    with pytest.raises(MediaError, match="choose another results folder"):
        await run_video(plan_video(video, opts, engines.profile, fake_probe(V)), opts, engines)
    assert engines.mt.calls == 0


def test_macos_companion_files_on_external_drives_are_not_videos(tmp_path):
    for name in ("film.mkv", "._film.mkv"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    assert [v.name for v in find_videos([tmp_path])] == ["film.mkv"]


def test_forced_subtitles_are_not_taken_for_the_whole_dialogue(tmp_path):
    video = tmp_path / "m.mkv"
    video.write_text("x", encoding="utf-8")
    (tmp_path / "m.en.forced.srt").write_text(SRT, encoding="utf-8")
    tracks = [*V, (2, "subtitle", "subrip", "vie", "Forced", True)]
    opts = BatchOptions(frozenset({"text"}), Lang.VI)
    plan = plan_video(video, opts, PROFILES["mac-m1"], fake_probe(tracks))
    assert plan.source == "audio" and plan.existing_target is None


@pytest.mark.parametrize(
    ("languages", "source", "track"),
    [
        (["vie", "eng"], None, 1),  # a Vietnamese dub first, the original second
        (["eng", "jpn"], None, 0),
        (["eng", "jpn"], Lang.JA, 1),
        (["vie"], None, 0),
        ([None, None], Lang.JA, 0),
        (["commentary", "eng"], None, 1),
    ],
)
def test_the_audio_track_with_the_original_dialogue_is_used(tmp_path, languages, source, track):
    video = tmp_path / "m.mkv"
    video.write_text("x", encoding="utf-8")
    audio = [(i, "audio", "aac", tag, None, False, tag == "commentary") for i, tag in enumerate(languages, 1)]
    opts = BatchOptions(frozenset({"text"}), Lang.VI, source=source)
    plan = plan_video(video, opts, PROFILES["mac-m1"], fake_probe([V[0], *audio]))
    assert plan.audio_track == track


def test_subtitles_are_found_whatever_the_case_of_their_name(tmp_path):
    (tmp_path / "Film.mkv").write_text("x", encoding="utf-8")
    (tmp_path / "film.EN.SRT").write_text(SRT, encoding="utf-8")
    assert [(p.name, tag) for p, tag in sidecar_subtitles(tmp_path / "Film.mkv")] == [("film.EN.SRT", "EN")]


@pytest.mark.parametrize(
    ("tag", "lang"),
    [
        ("vi-VN", Lang.VI),
        ("en_US", Lang.EN),
        ("ja-JP", Lang.JA),
        ("zh-Hant", Lang.ZH),
        ("cn", Lang.ZH),
        ("fr-FR", None),
        (None, None),
    ],
)
def test_language_tags_may_name_a_region(tag, lang):
    assert lang_from_tag(tag) is lang


async def test_a_film_with_subtitles_in_the_target_language_is_not_recognized(tmp_path):
    video = tmp_path / "m.mkv"
    video.write_text("not a real film: recognizing its audio would fail", encoding="utf-8")
    (tmp_path / "m.vi.srt").write_text(SRT, encoding="utf-8")
    opts = BatchOptions(frozenset({"text"}), Lang.VI, mux=False)
    plan = plan_video(video, opts, FakeEngines.profile, fake_probe(V))
    assert plan.source == "audio" and plan.est_s == 0
    out = await run_video(plan, opts, FakeEngines(), log=lambda m: None)
    assert read_subtitles(out["srt"])[-1].text == "Mark, wait!"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
async def test_subtitles_the_user_already_has_are_left_as_they_are(tmp_path, monkeypatch, encoding):
    video, own = tmp_path / "m.mkv", tmp_path / "m.vi.srt"
    video.write_text("x", encoding="utf-8")
    own.write_bytes(SRT.encode(encoding))
    muxed = []
    monkeypatch.setattr(media, "mux", lambda *a, srt, **k: muxed.append(srt.read_text(encoding="utf-8")))
    opts = BatchOptions(frozenset({"text"}), Lang.VI)
    plan = plan_video(video, opts, FakeEngines.profile, fake_probe(V))
    out = await run_video(plan, opts, FakeEngines(), log=lambda m: None)
    assert out["srt"] == own and own.read_bytes() == SRT.encode(encoding)
    assert "Mark, wait!" in muxed[0]


async def test_the_voice_over_is_made_again_when_the_translation_changed(tmp_path, monkeypatch):
    from livetrans.application.batch import dub

    spoken = []

    def build_dub(cues, *args, **kwargs):
        spoken.append([c.translation for c in cues])
        return dub.DubStats(lines=len(cues))

    monkeypatch.setattr(dub, "build_dub", build_dub)
    monkeypatch.setattr(media, "mix_voice_over", lambda video, wav, out, track: out.write_bytes(b"audio"))
    video = tmp_path / "m.mkv"
    video.write_text("x", encoding="utf-8")
    (tmp_path / "m.en.srt").write_text(SRT, encoding="utf-8")
    opts = BatchOptions(frozenset({"speech"}), Lang.VI, mux=False)
    plan = plan_video(video, opts, FakeEngines.profile, fake_probe(V))
    engines = FakeEngines()
    engines.synth = lambda target: None
    for _ in range(2):
        await run_video(plan, opts, engines, log=lambda m: None)
    assert len(spoken) == 1  # nothing changed: reused
    done = tmp_path / "m.livetrans" / "translated.vi.json"
    edited = done.read_text(encoding="utf-8").replace("[vi] Mark, wait!", "[vi] khoan!")
    done.write_text(edited, encoding="utf-8")
    await run_video(plan, opts, engines, log=lambda m: None)
    assert len(spoken) == 2 and "khoan" in spoken[1][-1]


async def test_uncompressed_audio_is_deleted_once_used(tmp_path, monkeypatch):
    from livetrans.application.batch import dub

    monkeypatch.setattr(dub, "build_dub", lambda c, s, d, x, out, **k: out.write_bytes(b"") or dub.DubStats())
    monkeypatch.setattr(media, "mix_voice_over", lambda video, wav, out, track: out.write_bytes(b"audio"))
    video, work = tmp_path / "m.mkv", tmp_path / "m.livetrans"
    video.write_text("x", encoding="utf-8")
    work.mkdir()
    (work / "audio16k.wav").write_bytes(b"left by an earlier run")
    (tmp_path / "m.en.srt").write_text(SRT, encoding="utf-8")
    opts = BatchOptions(frozenset({"speech"}), Lang.VI, mux=False)
    engines = FakeEngines()
    engines.synth = lambda target: None
    plan = plan_video(video, opts, FakeEngines.profile, fake_probe(V))
    out = await run_video(plan, opts, engines, log=lambda m: None)
    assert out["voiceover"].exists() and not list(work.glob("*.wav"))
