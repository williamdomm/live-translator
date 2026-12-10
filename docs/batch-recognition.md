# Batch speech recognition and subtitle timing

How batch mode turns a film's audio into timed subtitles, and how that was measured.

## Method

Running Whisper over a whole film decodes 30-second windows of everything, music and explosions included.
That causes three visible faults: it invents lines over music (which then stay on screen for the whole
window), it skips short or quiet lines next to loud effects, and its segment times snap to its window grid,
so a subtitle can appear seconds early or stay up through a long silence.

Batch mode works in six steps
([`application/batch/transcribe.py`](../src/livetrans/application/batch/transcribe.py),
[`domain/speech_timing.py`](../src/livetrans/domain/speech_timing.py)):

1. **Find the speech first.** Silero VAD scores every 32 ms of audio (about 30 s for a two-hour film on an
   M1). The thresholds are tuned for film dialogue: speech starts at a probability of 0.35 and ends after
   0.3 s below 0.2, and anything longer than 0.1 s is kept, so one-word shouts survive.
2. **Recognize only the speech.** Speech regions are packed into chunks of at most 25 s. Each chunk is
   level-normalized (quiet lines are raised to about -20 dBFS) and recognized on its own, with word
   timestamps. Whisper never hears a minute of music alone, so it has nothing to invent text over.
3. **One language per film, and the recognizer that is best for it.** The language is detected once from the
   first ~30 s of speech, and only the app's four languages count, so a short shout cannot switch one line
   to another language. Chinese and English films are then recognized by Qwen3-ASR 0.6B, with word times
   from Qwen3-ForcedAligner; Japanese and Vietnamese films by Whisper large-v3-turbo (the aligner does not
   cover Vietnamese, and Qwen3-ASR was less accurate on Japanese, below). Only one recognizer is in
   memory at a time. Whisper's Chinese output is kept in Simplified characters.
4. **Words inside speech.** A recognized word is clamped to the speech region it belongs to; a word that
   falls entirely outside detected speech is dropped as invented.
5. **Cue boundaries.** A cue ends at a pause the detector heard, at a pause of
   0.45 s between words, at a sentence end, after 7 s, or at two subtitle lines (42 characters per line, 16
   for Japanese and Chinese).
6. **Final on-screen timing** (applied to the translated text): at least 5/6 s on screen, long enough to read
   at 17 characters per second, at most 0.6 s after the speech ends, at most 7 s, and a two-frame gap before
   the next cue. Cues less than 0.5 s apart are chained so the subtitle does not flicker. Subtitles taken
   from an existing subtitle file keep their original timing.

Batch-mode progress reports the share of speech recognized and the time left. The time left is measured
over recent work and ignores the first unit, which includes model start-up. Measured speeds are kept per
machine and model (`speeds.json` next to the models folder), so the next plan's estimate matches the machine.

## Measurements

[`bench/tools/make_action_test.py`](../bench/tools/make_action_test.py) generates a synthetic action scene
in English, Japanese and Chinese with macOS voices. Each scene has 19 lines: 9 one- or two-word shouts, 3
quiet lines, a fast line, two speakers talking over each other, music and explosions under everything, and
60 s of music with no dialogue. `--louder-db 8` raises the music and effects. Score it with
`livetrans bench subs <folder>`.

Apple M1, Whisper large-v3-turbo (MLX), `--louder-db 8` (December 2026):

| | Lines caught | Start error (median) | Cues with no speech under them |
|---|---|---|---|
| English, before | 18/19 | 0.76 s | 1 |
| English, after | 18/19 | **0.17 s** | **0** |
| Japanese, before | 18/19 | 1.46 s | 0 |
| Japanese, after | 17/19 | **0.15 s** | 0 |
| Chinese, before | 16/19 | 1.09 s | 1 (a 30-second invented line over music) |
| Chinese, after | **18/19** | **0.62 s** | **0** |

Before the change, Whisper also wrote a 30-second "We'll be right back" over the music in English, and it
switched Chinese to Traditional characters halfway through. Synthetic voices are clearer than actors, so
the share of lines caught is optimistic; use the numbers to compare versions.

Speed: word timestamps cost about 80% more recognition time per second of speech than segment timestamps,
but only speech is recognized. Films are typically about half dialogue, so the total stays close to the
previous whole-film pass (real-time factor about 0.15 on the M1).

### Recognizer per language

Same scene, transcript error rate (WER for English, CER for Japanese and Chinese; lower is better) and
the full pipeline's subtitle scores:

| | Whisper large-v3-turbo | Qwen3-ASR 0.6B | Qwen3-ASR 1.7B |
|---|---|---|---|
| English error rate | 10.6% | **5.8%** | 6.7% |
| Japanese error rate | **15.4%** | 21.7% | 17.1% |
| Chinese error rate | 8.3% | 3.4% | **2.8%** |
| English: caught, start error | 18/19, 0.17 s | **19/19, 0.07 s** | 19/19, 0.12 s |
| Chinese: caught, start error | 18/19, 0.62 s | **18/19, 0.05 s** | 18/19, 0.06 s |
| Japanese: caught | **17/19** | 11/19 | 15/19 |
| Recognition time for the 108 s scene (M1 GPU) | 10–15 s | **5–6 s** | 12–14 s |

Qwen3-ASR 0.6B is used for Chinese and English. The 1.7B model is no better on those languages, is 2.6
times larger and slower, and still trails Whisper on Japanese. On a CPU (the M1's), Qwen3-ASR 0.6B
recognized the scene in 18–28 s.

Alternatives measured on the same set and not adopted:

- Segment timestamps instead of word timestamps: faster, but start errors grew to 0.54 s (English) and
  1.1 s (Chinese).
- Cohere Transcribe 2 Nano on each speech region: about 4 times faster, but it caught only 15 of 19 lines in
  Japanese and Chinese, and it gives no word timestamps.

## Known limits

- When two characters speak over each other, Whisper usually writes only the louder one.
- Recognition errors are the main cause of poor Japanese and Chinese translations: with the correct source
  text, both Hy-MT3 models translate the same lines accurately.
