"""Hardware profiles: which model each stage uses on which machine. Names refer to catalog.CANDIDATES.

Choices follow published numbers and community reports (Dec 2026), not local runs yet:
- STT: on FLEURS (Cohere's own table) whisper-large-v3-turbo matches or beats Cohere Nano on vi (5.18 vs
  5.54), zh (7.96 vs 8.83) and ja (4.27 vs 4.17).
- MT: Hy-MT3-7B scores 88.7 vs 83.7 for 1.8B on culture & entertainment and 76.2 vs 55.6 on
  multi-constraint instructions; Q4 costs 7B <=0.6 points but 1.8B up to 2.55.
- No voice isolator: Inworld v1 runs ~6x slower than real time on CPU and keeps room reverb.
"""

from __future__ import annotations

import sys
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from livetrans.config.catalog import CANDIDATES
from livetrans.config.hardware import Hardware
from livetrans.errors import UnsupportedError


class Profile(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    stt: str  # live STT
    batch_stt: str  # batch needs timestamps -> Whisper family
    mt: str
    tts: dict[str, str]  # target lang -> model
    tts_precision: str | None = None  # VieNeu "int8" needs a CPU with VNNI
    ocr: str = "rapidocr"  # apple-vision | rapidocr
    context_lines: tuple[int, int] = (8, 16)  # block window: grow to max, then drop to min
    live_mt: str | None = None  # live mode translation model (default: mt); a lighter one keeps up better
    live_draft_mt: str | None = None  # live: fast model for drafts of unfinished sentences (None: live model)
    spec_draft_mt: str | None = None  # speculative decoding draft; must share the main model's tokenizer
    mt_speculation: str | None = None  # draft-free speculation (llama.cpp --spec-type) when no spec draft
    live_partials_s: float | None = None  # live: transcribe + draft-translate while speaking (None = off)
    memory_llm: str | None = None  # general LLM for glossary + scene summaries
    # llama-server memory: the KV cache is reserved for the whole context up front (Hy-MT3-7B: 128 KB per
    # token in f16, so 8192 tokens held 1.07 GB while the longest prompt measured was 517 tokens).
    llm_ctx: int = 4096
    kv_cache_type: str | None = None  # e.g. "q8_0": half the KV memory; needs flash attention
    summary_every: int = 0  # lines between scene summaries (0 = off)
    alternatives: dict[str, list[str]] = {}  # benchmarked against
    # batch recognizer per film language, overriding batch_stt (which also detects the language)
    batch_stt_by_lang: dict[str, str] = {}
    gpu_memory_mb: int | None = None  # a model larger than ~3/4 of this is split between GPU and CPU
    # batch: scenes translated at once (llama-server slots); generation is memory-bandwidth bound, so a
    # few sequences cost little more than one
    mt_slots: int = 1
    # batch: translate the scenes already recognized while recognition goes on (both model groups in
    # memory at once; on Windows recognition runs on the CPU and translation on the graphics card)
    overlap_stages: bool = False
    # rough speeds for batch time estimates
    est_mt_s_per_line: float = 1.0
    est_stt_rtf: float = 0.2
    est_tts_rtf: float = 0.2


PROFILES: dict[str, Profile] = {
    "mac-m1": Profile(
        name="mac-m1",
        # Live STT: Cohere Transcribe 2 Nano (no 30 s window): 190 ms per line on the M1 GPU vs 2.6 s
        # for Whisper turbo, and fewer errors on vi (4.4 vs 8.0 %) / ja (4.3 vs 6.2 %) (bench stt).
        stt="cohere-nano",
        batch_stt="whisper-turbo-mlx",
        # Qwen3-ASR: 2.4x fewer Chinese and ~2x fewer English errors than Whisper turbo on a loud action
        # scene, cue starts within 0.05 s, ~2x faster; worse on Japanese, so Whisper keeps ja / vi.
        batch_stt_by_lang={"zh": "qwen3-asr-0.6b", "en": "qwen3-asr-0.6b"},
        mt="hymt3-7b-q4",  # M1 8 GB: hymt3-1.8b-q4
        # Speculative decoding measured useless here: Hy-MT3-1.8B and -7B have different tokenizers
        # (llama.cpp refuses the pair) and n-gram speculation was slower (docs/latency.md).
        # Live on an M1 (bench live, Tears of Steel, 150 s): Hy-MT3-7B shares the GPU and falls behind
        # (4.4 s p50 / 14.5 s max after a line ends even with Cohere STT); Hy-MT3-1.8B keeps up.
        # With Cohere STT, drafts while speaking pay off: first translation 1.9 s after speech starts
        # (3.5 s without), final 1.4 s after it ends.
        kv_cache_type="q8_0",  # Metal flash attention: measured same output, half the KV memory
        live_partials_s=0.8,
        live_mt="hymt3-1.8b-q4",
        live_draft_mt="hymt3-1.8b-q4",
        tts={"vi": "vieneu-v3-turbo"},
        tts_precision="int8",
        ocr="apple-vision",
        memory_llm="qwen3-4b-q4",  # second llama-server; ~2.5 GB next to Hy-MT3-7B
        summary_every=20,
        alternatives={
            "stt": ["whisper-turbo-mlx", "whisper-small-mlx"],
            "mt": ["hymt3-1.8b-q4", "qwen3-4b-q4"],
        },
        est_mt_s_per_line=3.0,  # measured: Hy-MT3-7B Q4 on an M1, ~2.8 s per line
        est_stt_rtf=0.1,
        est_tts_rtf=0.15,
    ),
    "win-940mx": Profile(
        name="win-940mx",
        stt="cohere-nano",  # CPU: 0.87 s per line on the M1's CPU; expect ~2x that on a 7th-gen i5
        batch_stt="whisper-turbo-ct2",  # offline: accuracy over speed
        batch_stt_by_lang={"zh": "qwen3-asr-0.6b", "en": "qwen3-asr-0.6b"},  # CPU through PyTorch
        mt="hymt3-1.8b-q4",  # llama-server, full offload to the 940MX; short prompt
        gpu_memory_mb=2048,  # 7B ("best" quality) then runs partly on the CPU: slow, overnight
        live_partials_s=None,  # STT runs on the CPU here: enable after measuring on the real laptop
        tts={"vi": "vieneu-v3-turbo"},
        tts_precision=None,  # 7th-gen Intel next to a 940MX has no VNNI -> fp32
        ocr="rapidocr",
        context_lines=(6, 12),  # shorter prompts: prefill is slow on the 940MX
        alternatives={"stt": ["whisper-small-ct2", "whisper-turbo-ct2"]},
        est_mt_s_per_line=3.0,
        est_stt_rtf=1.0,
        est_tts_rtf=0.5,
    ),
}


class Quality(StrEnum):
    FAST = "fast"
    BEST = "best"


QUALITY_MT = {Quality.FAST: "hymt3-1.8b-q4", Quality.BEST: "hymt3-7b-q4"}


def with_quality(profile: Profile, quality: Quality | None) -> Profile:
    """The profile with the batch translation model for a quality level (None: the profile's own)."""
    if quality is None or QUALITY_MT[quality] == profile.mt:
        return profile
    return profile.model_copy(update={"mt": QUALITY_MT[quality]})


def batch_recognizer(profile: Profile, language: str) -> str:
    return profile.batch_stt_by_lang.get(language, profile.batch_stt)


def live_model(profile: Profile) -> str:
    return profile.live_mt or profile.mt


def detect_profile() -> str:
    return "win-940mx" if sys.platform == "win32" else "mac-m1"


def fit_to(profile: Profile, hw: Hardware) -> Profile:
    """The base profile sized to the machine it runs on: the reference machines (M1 16 GB, 940MX 2 GB
    with 12 GB RAM) keep their measured settings; smaller machines step down, larger ones use the larger
    translation model and translate more scenes at once. Unknown values never step up."""
    # the system reports a little less than the installed RAM (Windows reserves some for hardware: a
    # 12 GB 940MX laptop reports 11.9 GB), so compare in whole gigabytes
    ram = float(round(hw.ram_gb)) if hw.ram_gb else 0.0
    # recognition and translation side by side only when they use different hardware (recognition on the
    # processor, translation on a graphics card): on Apple silicon both use the one GPU, and an M1 took
    # 12 % longer that way (recognition alone ran 2x slower)
    update: dict[str, object] = {"overlap_stages": hw.os != "mac" and ram >= 12}
    if hw.os == "mac":  # shared memory: RAM decides everything
        if ram and ram < 12:
            update |= {"mt": "hymt3-1.8b-q4", "memory_llm": None, "mt_slots": 1, "context_lines": (6, 12)}
        else:
            update |= {"mt_slots": 4 if ram >= 48 else 3 if ram >= 24 else 2}
    else:  # a separate graphics card: its memory decides the translation model
        vram = hw.vram_gb or 0.0
        if vram >= 6:
            update |= {"mt": "hymt3-7b-q4", "mt_slots": 3 if vram >= 10 else 2, "context_lines": (8, 16)}
            update |= {"memory_llm": "qwen3-4b-q4" if vram >= 10 else None, "est_mt_s_per_line": 1.5}
        elif vram >= 4:
            update |= {"mt_slots": 3, "context_lines": (8, 16), "est_mt_s_per_line": 1.5}
        else:
            # each slot holds its own context: on the 2 GB 940MX the 1.8B model with two 4096-token
            # contexts ran out of graphics memory (Vulkan ErrorOutOfDeviceMemory), one context fits
            update |= {"mt_slots": 2 if vram >= 3 else 1}
        if vram:
            update["gpu_memory_mb"] = round(vram * 1024)
        # side by side only when translation stays on the graphics card: a model split onto the processor
        # would compete with recognition for it (and for memory)
        mt = CANDIDATES[str(update.get("mt", profile.mt))]
        card_mb = float(update.get("gpu_memory_mb", profile.gpu_memory_mb) or 0)  # type: ignore[arg-type]
        update["overlap_stages"] = bool(update["overlap_stages"]) and mt.size_mb <= 0.75 * card_mb
    return profile.model_copy(update=update)


def get_profile(name: str | None = None) -> Profile:
    """A profile named on the command line is used as written (for benchmarks); otherwise the saved or
    detected one is sized to this machine."""
    from livetrans.config.hardware import detect
    from livetrans.config.settings import get_settings

    if name:
        return _named(name, "--profile")
    if saved := get_settings().profile:
        return fit_to(_named(saved, "LIVETRANS_PROFILE"), detect())
    return fit_to(PROFILES[detect_profile()], detect())


def _named(name: str, where: str) -> Profile:
    if name not in PROFILES:
        raise UnsupportedError(f"{where}: no profile named {name!r}; use one of: {', '.join(PROFILES)}")
    return PROFILES[name]
