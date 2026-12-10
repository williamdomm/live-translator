"""Generate a synthetic action-scene test for batch speech recognition and subtitle timing (macOS only).

    uv run python bench/tools/make_action_test.py OUT_DIR [--louder-db 8]

For each of en, ja and zh it writes `action_<lang>.wav` (16 kHz mono) and `action_<lang>.json` (the ground
truth: text and the exact start / end of each spoken line). The scene stresses what film dialogue does to
speech recognition: one- or two-word shouts ("Run!", "Kill him!"), quiet lines, fast lines, two speakers
talking over each other, music and explosions under everything, and a minute of music with no dialogue
(a subtitle must not stay on screen through it). Voices are macOS `say` voices, so absolute accuracy is
optimistic compared with real actors; use it to compare versions, not to quote quality.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 16_000
VOICES = {
    "en": ("Samantha", "Reed (English (US))"),
    "ja": ("Kyoko", "Reed (Japanese (Japan))"),
    "zh": ("Tingting", "Reed (Chinese (China mainland))"),
}
# (speaker, kind, gap before the line in seconds; negative = starts before the previous line ends)
SCRIPT: list[tuple[int, str, float]] = [
    (0, "normal", 2.0), (1, "short", 0.6), (0, "short", 0.5), (1, "fast", 0.8), (0, "quiet", 1.2),
    (1, "short", 0.4), (0, "normal", 1.0), (1, "short", -0.5), (0, "short", 0.7), (1, "normal", 1.5),
    (0, "short", 0.5), (1, "quiet", 1.0), (0, "short", 0.4), (1, "normal", 1.5), (0, "normal", 60.0),
    (1, "short", 1.0), (0, "quiet", 0.8), (1, "normal", 1.2), (0, "short", 0.6),
]  # fmt: skip
LINES = {
    "en": [
        "We have to get out of here before they find us.", "Run!", "Get down!",
        "They're coming from the north side, take the stairs, I'll cover you, go go go!",
        "I don't think we're going to make it.", "No!",
        "Where is the key? I told you to keep it with you!", "I don't have it!", "Kill him!",
        "Listen to me. Whatever happens, don't let go of my hand.", "Now!",
        "Quiet, someone's outside the door.", "Go!", "We did it. We actually did it.",
        "Three days later, nobody remembered what happened that night.", "Wait.", "Behind you.",
        "Stay close to me, and keep your head down.", "Hurry up!",
    ],
    "ja": [
        "見つかる前に、ここから逃げなきゃ。", "逃げろ！", "伏せろ！",
        "北側から来るぞ、階段を使え、援護する、行け行け行け！", "たぶん、もう間に合わない。", "やめろ！",
        "鍵はどこだ？持ってろって言っただろう！", "持ってないよ！", "殺せ！",
        "よく聞いて。何があっても、私の手を離さないで。", "今だ！", "静かに、ドアの外に誰かいる。", "行け！",
        "やった。本当にやったんだ。", "三日後、あの夜のことを覚えている者は誰もいなかった。", "待って。",
        "後ろだ。", "私から離れないで、頭を低くして。", "急げ！",
    ],
    "zh": [
        "我们得在他们找到我们之前离开这里。", "快跑！", "趴下！",
        "他们从北边过来了，走楼梯，我掩护你，快走快走快走！", "我觉得我们来不及了。", "不要！",
        "钥匙在哪儿？我不是叫你随身带着吗！", "我没有拿！", "杀了他！",
        "听我说。不管发生什么，都别松开我的手。", "就是现在！", "安静，门外有人。", "走！",
        "我们成功了。我们真的做到了。", "三天后，没有人记得那天晚上发生了什么。", "等等。", "在你后面。",
        "跟紧我，把头低下。", "快点！",
    ],
}  # fmt: skip
SPEECH_DB = {"normal": -18.0, "short": -16.0, "fast": -18.0, "quiet": -29.0}
RATE = {"fast": 260}


def speak(text: str, voice: str, rate: int | None) -> np.ndarray:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "line.wav"
        cmd = ["say", "-v", voice, "-o", str(out), "--data-format=LEF32@16000"]
        subprocess.run([*cmd, *(["-r", str(rate)] if rate else []), text], check=True)
        audio, _ = sf.read(out, dtype="float32")
    active = np.flatnonzero(np.abs(audio) > 0.01)  # trim the voice's own leading / trailing silence
    return audio[active[0] : active[-1] + 1]


def at_db(audio: np.ndarray, db: float) -> np.ndarray:
    rms = float(np.sqrt(np.mean(audio**2))) or 1.0
    return audio * (10 ** (db / 20) / rms)


def background(seconds: float, rng: np.random.Generator, louder_db: float) -> np.ndarray:
    """Music-like bed: brown noise, a kick drum, a minor chord pad and occasional explosions."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    brown = np.cumsum(rng.standard_normal(n))
    brown -= np.convolve(brown, np.ones(SR) / SR, mode="same")  # remove drift
    bed = at_db(brown, -34)
    pad = sum(np.sin(2 * np.pi * f * t) for f in (110.0, 130.8, 164.8))
    bed += at_db(pad * (0.6 + 0.4 * np.sin(2 * np.pi * 0.1 * t)), -32)
    kick = np.sin(2 * np.pi * 55 * np.arange(int(0.15 * SR)) / SR) * np.exp(-np.arange(int(0.15 * SR)) / 800)
    for start in range(0, n - len(kick), int(0.5 * SR)):
        bed[start : start + len(kick)] += 0.08 * kick
    for _ in range(int(seconds / 8)):
        start = int(rng.uniform(0, seconds - 2) * SR)
        burst = rng.standard_normal(int(1.5 * SR)) * np.exp(-np.arange(int(1.5 * SR)) / (0.3 * SR))
        bed[start : start + len(burst)] += at_db(burst, -22)
    return (bed * 10 ** (louder_db / 20)).astype(np.float32)


def build(lang: str, out_dir: Path, louder_db: float = 0.0) -> None:
    rng = np.random.default_rng(7)
    clips, truth, cursor = [], [], 0.0
    for i, ((speaker, kind, gap), text) in enumerate(zip(SCRIPT, LINES[lang], strict=True)):
        audio = at_db(speak(text, VOICES[lang][speaker], RATE.get(kind)), SPEECH_DB[kind])
        start = max(0.0, cursor + gap)
        clips.append((start, audio))
        end = start + len(audio) / SR
        truth.append(
            {"id": i + 1, "start": round(start, 3), "end": round(end, 3), "text": text, "kind": kind}
        )
        cursor = end if gap >= 0 else max(cursor, end)
    total = max(s + len(a) / SR for s, a in clips) + 3.0
    mix = background(total, rng, louder_db)
    for start, audio in clips:
        i = int(start * SR)
        mix[i : i + len(audio)] += audio
    mix /= max(1.0, float(np.abs(mix).max()) / 0.98)
    sf.write(out_dir / f"action_{lang}.wav", mix, SR, subtype="PCM_16")
    (out_dir / f"action_{lang}.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1), "utf-8")
    print(f"{lang}: {len(truth)} lines, {total:.0f} s")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("out", type=Path)
    parser.add_argument("--louder-db", type=float, default=0.0, help="raise music and effects (harder test)")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for lang in VOICES:
        build(lang, args.out, args.louder_db)
