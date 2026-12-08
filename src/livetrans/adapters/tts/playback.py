"""Play synthesized speech on the default output device (PortAudio via sounddevice)."""

from __future__ import annotations

from livetrans.domain.ports import FloatArray


def play_blocking(audio: FloatArray, sample_rate: int) -> None:
    import sounddevice as sd

    sd.play(audio, sample_rate)
    sd.wait()
