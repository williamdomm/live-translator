# Latency

All measurements on an Apple M1 with 16 GB of RAM.

## Translation (8 December 2026)

llama.cpp build 12977 (Metal), Hy-MT3-7B Q4_K_M, 48 sample dialogue lines (`bench/data/mt_dialogue.jsonl`):

| Configuration | First token p50 / p90 | Full line p50 / p90 |
|---|---|---|
| Default llama-server (4 slots), instructions at the end of the prompt | 1.59 / 1.63 s | 3.36 / 4.61 s |
| 1 slot with `--cache-reuse`, fixed instructions moved to the start of the prompt | **0.83 / 1.09 s** | **2.76 / 4.35 s** |

- Generation runs at about 10 tokens/s, close to the M1's memory-bandwidth limit for 4.4 GB of weights; prompt
  processing runs at about 110 tokens/s. Thanks to KV cache reuse, only about 80 prompt tokens per line are
  recomputed.
- Whisper large-v3-turbo (MLX) transcribes a 20-second English clip almost word for word.
- VieNeu-TTS v3 Turbo int8 (CPU): real-time factor 0.2–0.3, first audio after 0.1–0.35 s; the first model load
  takes about 90 s.
- Batch end to end (subtitles → translation → voice-over → mkv): about 3.2 s per line with the 7B model.

## Speech recognition for live mode (9 December 2026)

`livetrans bench stt --detect` on 67 segments (macOS synthetic voices for en/vi/ja/zh, plus 8 real-speech FLEURS
segments from the Cohere repository), with automatic language detection as in live mode. Error rate is WER for
en and vi, CER for ja and zh.

| Model | ms per segment (p50) | en | vi | ja | zh* | real speech |
|---|---|---|---|---|---|---|
| Whisper large-v3-turbo (MLX) | 2,581 | 2.8% | 8.0% | 6.2% | 20.0% | 10.3% |
| Whisper small (MLX) | 581 | 3.9% | 14.7% | 8.6% | 126.7% | 21.7% |
| **Cohere Transcribe 2 Nano (Mac GPU)** | **190** | 2.8% | **4.4%** | **4.3%** | 24.6% | **8.4%** |
| Cohere Transcribe 2 Nano (CPU, proxy for Windows) | 869 | 2.8% | 4.4% | 4.3% | 24.6% | 8.4% |

\* The macOS Chinese voice is poor, so both models make similar errors; on real speech Cohere matches Whisper.
The real-speech segments come from Cohere's repository and may favor Cohere.

Live translation of a film (first 150 s of *Tears of Steel*), final translation after the line ends,
p50 / max:

| Recognition + translation | Without drafts | With drafts (every 0.8 s) |
|---|---|---|
| Whisper turbo + Hy-MT3-1.8B | 4.3 / 7.4 s | 5.7 / 15.2 s |
| **Cohere Nano + Hy-MT3-1.8B** | 1.8 / 5.6 s | **1.4 / 6.9 s**; first draft 1.9 s after the line *starts* |
| Cohere Nano + Hy-MT3-7B | 4.4 / 14.5 s | — |

Live defaults: Cohere Nano (GPU on macOS, CPU on Windows) with Hy-MT3-1.8B; drafts are enabled on macOS.

## Live mode with Whisper (9 December 2026)

`livetrans bench live` plays the first 150 s of *Tears of Steel* in real time through the live pipeline
(Silero VAD → Whisper turbo MLX → translation → overlay), timing each line from when its audio is played.

| Configuration | Final translation after the line ends, p50 / max |
|---|---|
| Hy-MT3-7B (with 1.8B drafts) | 32.5 / 66 s; falls behind because Whisper and the 7B model share one GPU |
| Hy-MT3-1.8B with drafts while speaking | 5.7 / 15.2 s |
| Hy-MT3-1.8B without drafts | 4.3 / 7.4 s |

Findings:

- Whisper turbo always processes a 30-second window: **about 1.4 s per line even for 1–2 s lines**. Running it
  alongside the translation model slows both (translation 0.75 → 5.2 s, Whisper 1.4 → 2.6 s). This led to
  Cohere Transcribe for live mode.
- Hy-MT3-1.8B: first token 0.19 s, full line 0.59 s (7B: 0.78 / 2.64 s), but noticeably weaker translations
  (generic forms of address, occasional meaning errors), so batch mode keeps the 7B model where it fits.
- Speculative decoding is not available: the 1.8B and 7B models use different tokenizers, which llama.cpp
  rejects, and n-gram speculation was slower (2.69 / 2.92 s vs 2.64 s).
- With Whisper, drafts while speaking did not help short film dialogue (median 1.3 s): the line had finished
  before a draft was ready.
- Translating all pending lines in a single request (catch-up) reduced p50 from 12.9 s to 7.1 s with the 7B
  model.

## Techniques for low latency

1. **Streamed tokens** go straight to the overlay (`Pipeline.stream_partial_mt`), so the first words appear
   within a few hundred milliseconds.
2. **Prompt caching**: the system prompt and previous lines stay in the KV cache, so each new line only needs
   a few dozen prompt tokens to be processed.
3. **Parallel hardware use**: on Windows, speech recognition runs on the CPU and translation on the GPU, so line
   N+1 is recognized while line N is translated.
4. **Content cache**: OCR reading the same line repeatedly does not trigger a second translation
   (`Pipeline._cache`).
5. **Warm models**: models stay loaded for the whole session and are not reloaded between lines.
