# Model benchmarks

Benchmarks run on the machine that runs the app and measure latency, real-time factor (RTF) and accuracy. They
also write translations side by side so naturalness can be reviewed by eye. Each model runs in its own process.

## Setup

```bash
uv sync --extra bench --extra tts --extra stt-mlx       # macOS; on Windows use --extra stt-cpu instead of stt-mlx
# add --extra stt-cohere to include Cohere Transcribe
# add --extra isolator to try the voice isolator (not part of any profile)
brew install llama.cpp                                    # on Windows, download a CUDA or Vulkan build
uv run livetrans models                                   # candidate models and sizes
```

Models are **never downloaded automatically**: pass `--download` to allow it (GGUF files go to the models
folder, other models to the Hugging Face cache).

## Running

```bash
uv run livetrans bench profile mac-m1 --download        # every model in the profile plus comparison candidates
uv run livetrans bench mt hymt3-1.8b-q4,hymt3-7b-q4,qwen3-4b-q4
uv run livetrans bench mt hymt3-7b-q4 --no-context      # measure how much context helps
uv run livetrans bench stt whisper-turbo-mlx,cohere-nano
uv run livetrans bench tts vieneu-v3-turbo --precision int8
uv run livetrans bench report bench_results/<folder>    # rebuild the report
uv run python bench/tools/make_action_test.py /tmp/action --louder-db 8   # macOS: synthetic action scenes
uv run livetrans bench subs /tmp/action                  # batch recognition and subtitle timing on them
```

Results are written to `bench_results/<timestamp>-<platform>/`:

- `summary.md`: a results table per model
- `mt_review.md`: translations side by side, grouped by scene, for reviewing naturalness and forms of address
- `*.jsonl`: one record per line or clip; `*.meta.json`: machine information, load time and memory

## Data

- `data/mt_dialogue.jsonl`: original sample dialogue (English, Japanese and Chinese to Vietnamese; Vietnamese to
  English), including scenes that test forms of address (spouses, grandparent and grandchild, classmates, king
  and subject) and one scene that simulates OCR errors.
- `data/tts_lines_vi.txt`: Vietnamese voice-over lines.
- `data/stt_clips.jsonl`: **add your own** clips from your films (not included in the repository). Cut 2–6 s
  mono 16 kHz clips:

```bash
ffmpeg -ss 00:12:34.5 -t 4 -i movie.mkv -vn -ac 1 -ar 16000 bench/data/clips/en_001.wav
```

  Then copy `stt_clips.example.jsonl` to `stt_clips.jsonl` and fill in the reference transcripts. Aim for 10–20
  clips per language, including scenes with background music to see how much the voice isolator helps
  (`--isolate`).
