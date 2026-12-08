"""Modes and hardware profiles. Model names refer to models.CANDIDATES."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Source(str, Enum):
    AUDIO = "audio"        # system loopback (works with headphones)
    SUBTITLE = "subtitle"  # screen OCR / browser extension / subtitle file


class Output(str, Enum):
    TEXT = "text"      # overlay subtitles
    SPEECH = "speech"  # voice-over


@dataclass(frozen=True)
class Profile:
    name: str
    capture: str
    ocr: str
    isolator: str | None
    stt: str
    mt: str
    tts: dict[str, str]                 # target lang -> model/voice
    tts_precision: str | None = None    # VieNeu: "int8" needs a CPU with VNNI
    context_lines: tuple[int, int] = (8, 16)  # block window: grow to max, then drop to min
    memory_llm: str | None = None       # general LLM for glossary extraction + scene summaries
    summary_every: int = 0              # lines between scene summaries (0 = off)
    batch_stt: str | None = None        # batch mode needs timestamps: Whisper family (default: stt)
    # rough speeds for batch time estimates (seconds of compute per line / per second of audio)
    est_mt_s_per_line: float = 1.0
    est_stt_rtf: float = 0.2
    est_tts_rtf: float = 0.2
    alternatives: dict[str, list[str]] = field(default_factory=dict)  # benchmarked against


# Choices follow published numbers and community reports (Dec 2026), not local runs yet:
# - STT: on FLEURS (Cohere's own table) whisper-large-v3-turbo matches or beats Cohere Nano on
#   vi (5.18 vs 5.54), zh (7.96 vs 8.83) and ja (4.27 vs 4.17), so the Mac keeps Whisper turbo;
#   Nano is half the size, which matters on the 940MX.
# - MT: Hy-MT3-7B scores 88.7 vs 83.7 for 1.8B on culture & entertainment and 76.2 vs 55.6 on
#   multi-constraint instructions; Q4 costs 7B <=0.6 points but 1.8B up to 2.55.
# - No voice isolator: Inworld v1 runs ~6x slower than real time on CPU and keeps room reverb.
PROFILES: dict[str, Profile] = {
    "mac-m1": Profile(
        name="mac-m1",
        capture="coreaudio-process-tap",  # fallback: screencapturekit
        ocr="apple-vision",
        isolator=None,
        stt="whisper-turbo-mlx",
        mt="hymt3-7b-q4",                 # M1 8 GB: hymt3-1.8b-q4
        tts={"vi": "vieneu-v3-turbo", "en": "kokoro", "ja": "kokoro", "zh": "kokoro"},
        tts_precision="int8",
        memory_llm="qwen3-4b-q4",         # second llama-server; ~2.5 GB next to Hy-MT3-7B
        summary_every=20,
        batch_stt="whisper-turbo-mlx",
        est_mt_s_per_line=0.9, est_stt_rtf=0.1, est_tts_rtf=0.15,
        alternatives={"stt": ["cohere-nano"], "mt": ["hymt3-1.8b-q4", "qwen3-4b-q4"]},
    ),
    "win-940mx": Profile(
        name="win-940mx",
        capture="wasapi-process-loopback",
        ocr="rapidocr-onnx",              # or windows.media.ocr
        isolator=None,
        stt="cohere-nano-gguf",           # CPU, GGUF Q4 (284 MB)
        mt="hymt3-1.8b-q4",               # llama-server, full offload to the 940MX; short prompt
        tts={"vi": "vieneu-v3-turbo", "en": "kokoro", "ja": "kokoro", "zh": "kokoro"},
        tts_precision=None,               # 7th-gen Intel next to a 940MX has no VNNI -> fp32
        context_lines=(6, 12),            # shorter prompts: prefill is slow on the 940MX
        memory_llm=None,                  # no room for a second model; glossary = user-given only
        batch_stt="whisper-turbo-ct2",    # offline: accuracy over speed (vi 5.18 vs small); RTF ~1 on 2 cores
        est_mt_s_per_line=3.0, est_stt_rtf=1.0, est_tts_rtf=0.5,
        alternatives={"stt": ["whisper-small-ct2"]},
    ),
}


def detect_profile() -> str:
    import sys

    return "win-940mx" if sys.platform == "win32" else "mac-m1"
