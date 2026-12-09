# Memory

Measured as physical footprint (the Memory column in Activity Monitor) of the app and all child processes,
sampled every 0.25 s on an Apple M1 with 16 GB of RAM (9 December 2026).

| Run | Before | After |
|---|---|---|
| Batch, 2 videos × 3 minutes (speech recognition → 7B translation → voice-over), peak | 4.96 GB | **3.28 GB** |
| Live, 150 s (Cohere Nano + Hy-MT3-1.8B), peak | 3.42 GB | **2.98 GB** |
| Translation server, 7B (batch) | 1.2–1.5 GB | 0.41–0.50 GB |
| Translation server, 1.8B (live) | 0.72 GB | 0.29 GB |
| Batch speech recognition, 37-minute file (Whisper turbo), peak | 4.42 GB | **3.15 GB**, flat for the whole file |

Speed is unchanged (live: final translation 1.29 s after the line vs 1.27 s before; batch: about 2.5 s per line).

## Optimizations

1. **Right-sized context window for the translation model.** llama-server reserves the KV cache for the whole
   context window up front. The 7B model needs 128 KB per token, so an 8,192-token window took 1.07 GB while the
   longest measured prompt is 517 tokens. The window is now 4,096 tokens (`llm_ctx` in the profile), and 2,048
   for the live draft model.
2. **q8_0 KV cache on macOS** (`kv_cache_type`): half the size; requires Metal flash attention. Windows (940MX)
   keeps the default because flash attention on Maxwell GPUs has not been verified. Step 1 alone halves the VRAM
   used by the 1.8B model's cache (0.54 → 0.27 GB), which matters on a 2 GB card.
3. **Batch holds one group of heavy models at a time**: speech recognition, translation or voice-over. Requesting
   one group releases the others. Previously the voice-over model ran alongside the translation server and then
   stayed loaded through the next video, next to Whisper. Restarting the translation server costs about 5 s per
   video; the weights remain in the operating system's file cache.
4. **The voice-over track is streamed to disk line by line** instead of being assembled in RAM. At 48 kHz, a
   two-hour film is 1.4 GB of float32 audio (twice that while concatenating). Only lines that exceed the level
   threshold are attenuated.
5. **Batch speech recognition reads the file in pieces of about 10 minutes** (`adapters/stt/pieces.py`).
   Previously Whisper loaded the whole file and computed the mel spectrogram for the entire film (about 0.8 GB
   for two hours). Each cut is placed in the middle of the longest pause in the last minute of the piece.
   Cutting at the quietest half second sometimes landed just before a line, and Whisper misheard the first word
   ("Tom, there she is" became "Done. There she is"). The language detected in the first piece is kept for the
   rest. On macOS the MLX buffer cache must be cleared after each piece; otherwise it grows by about 0.5 GB per
   piece (3.0 → 4.4 GB). On a 37-minute file, the peak dropped from 4.42 to 3.15 GB and stays flat, so longer
   films benefit more. Transcripts around the cuts match a whole-file run.
6. **Credit lines that Whisper invents** ("Transcribed by…", "Subtitles by…", "Thanks for watching"), which
   typically appear over music or silence, are filtered out.

## Known remaining issues

- After the voice-over model is released, about 0.5 GB stays allocated by loaded libraries (onnxruntime and its
  dependencies) and cannot be returned while the app is running. Returning memory to the OS with
  `malloc_zone_pressure_relief` had no effect.
- Live mode loads everything once per session, since it must respond immediately; stopping live mode releases
  all of it.
