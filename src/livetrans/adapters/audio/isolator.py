"""Remove music/effects before STT with Inworld Voice Isolator (`pip install inworld-voice-isolation`)."""

from __future__ import annotations

import time


class InworldIsolator:
    BLOCK = 960  # 20 ms at 48 kHz, as in the model card's streaming example

    def __init__(self, repo: str, lookahead_frames: int = 2) -> None:
        from inworld import voice_isolation

        self._vi = voice_isolation
        self.model = voice_isolation.VoiceIsolator(repo, mode="streaming", lookahead_frames=lookahead_frames)

    def isolate_file(self, src: str, dst: str) -> dict[str, float]:
        """Stream `src` through the realtime model in 20 ms blocks; write the voice to `dst`.

        Returns timing: rtf (compute / audio duration) and worst per-block compute time,
        which must stay under 20 ms for live use.
        """
        import torch

        wav, sr = self._vi.load_audio(src)
        session = self.model.stream()
        out, worst = [], 0.0
        t0 = time.perf_counter()
        for start in range(0, len(wav), self.BLOCK):
            tb = time.perf_counter()
            out.append(session.push(wav[start : start + self.BLOCK]))
            worst = max(worst, time.perf_counter() - tb)
        out.append(session.flush())
        compute = time.perf_counter() - t0
        self._vi.save_audio(dst, torch.cat(out), sr)
        return {
            "audio_s": len(wav) / sr,
            "compute_s": compute,
            "rtf": compute / (len(wav) / sr),
            "worst_block_ms": worst * 1000,
        }
