# Architecture

```
                 ┌───────────────────── sources ─────────────────────┐
 system audio ─► AudioSource (loopback, excluding the app's own audio) ─► VAD ─► SpeechRecognizer ─┐
 screen ───────► TextSource (subtitle-region OCR | browser extension | subtitle file) ──────────────┤
                                                                                                    ▼
                                                              Pipeline (asyncio, cache, context)
                                                                                                    │ Translator (LLM, streamed tokens)
                                                   ┌────────────────────────────────────────────────┴──────────┐
                                                   ▼                                                           ▼
                                          TextSink: overlay                          SpeechSink: TTS + ducking of the original audio
```

The four live modes are {audio, screen} × {text, speech}. Each block is an adapter behind a *port* defined in
`domain/ports.py`.

## Layers (ports and adapters)

```
gui/            Qt desktop app (default interface): pages, widgets, theme tokens, icons; work in threads,
                results back to the UI thread as Qt signals
tui/            Textual terminal UI (`livetrans ui`)
cli/            Typer: argument parsing and output only, no business logic
presentation/   wording shared by the interfaces (language names, styles, stage names, durations)
application/    use cases, no UI and no OS code:
                  batch: plan, runner (form check, run with events, cancel), recognition, translation in
                  scenes on parallel llama.cpp slots, timing, voice-over, mux, model groups, measured speeds
                  live: session, pipeline, VAD segmenter, OCR source, voice-over, child-process launcher
                  models: what a profile needs, what is on disk, downloads
                  bench: benchmarks
domain/         pure Python, no I/O: types, context and sentence merging, speech timing, ports (Protocols),
                progress and latency tracking
adapters/       every library and OS API: llm, stt, tts, vad, capture, ocr, overlay, media, ducking, platform
config/         settings (LIVETRANS_* environment, saved preferences), model catalog, hardware detection,
                profiles (a base per platform, sized to the machine), runtime (packaged or source)
i18n/           gettext catalogs for the app's own text (English / Vietnamese)
testing/        model-free fakes for tests
```

Dependency rule: `gui/tui/cli → presentation, application → domain ← adapters`. `domain` imports nothing beyond
the standard library and numpy. Platform checks live only in `adapters/`, `config/` and packaging. Heavy and
platform-specific libraries are imported lazily inside functions, so a machine only needs the extras its
profile uses.

## Desktop app (`gui/`)

| Part | Role |
|---|---|
| `app.py` | Main window: sidebar (logo, four pages, shortcuts), setup banner for missing models, page stack; a language change rebuilds the window |
| `pages/batch.py` | Drop zone, queue (name and details elided to fit; per-video stage, percentage and bar), options, run bar with the overall bar and time left, Details log |
| `pages/live.py` | Source choice, options, start/stop of the live child process and its output |
| `pages/models.py` | What the machine needs, what is on disk, background downloads |
| `pages/settings.py` | App language, results folder, what was chosen for this machine |
| `widgets.py` | Page, card, banner, collapsible section, drop zone, elided labels, progress cell, overlay scroll bars |
| `theme.py`, `icons.py` | Colour tokens for light and dark, Fusion style on every platform, serif titles; logo and line icons drawn from SVG in theme colours |

Long work (planning a video, a run, downloads, reading the live process) runs in worker threads and reports
through `application.batch.runner.BatchEvents` or small Qt bridges; Qt delivers the signals on the UI thread.
A video's progress is split by stage (recognition, translation, voice-over); the overall progress weights the
videos by estimated time.

## Context between lines (`domain/context.py`)

| Layer | Purpose | Mac M1 | 940MX |
|---|---|---|---|
| Sentence merging (`SentenceMerger`) | Lines that stop mid-sentence are joined before translation: an ellipsis, a trailing comma, or a word that cannot end a sentence (English connectors; Japanese て/で, けど, から, たら, のに…; Chinese 因为, 但是, 如果, 把, 就, 的话…; Vietnamese thì, là, nhưng, để, rằng…). Short replies (うん, 嗯, "No!", "Vâng") always stay separate. Waits at most 1.2 s; for recognized speech a line ending only in a comma joins across at most 0.4 s, since recognizers also put commas between two people's lines | yes | yes |
| Short-term context | Previous lines of the scene and their translations, sent in blocks (grows to a maximum, then trims to a minimum) so the KV cache is reused | 8–16 lines | 6–12 lines |
| Scene changes | Silence longer than 10 s (or `new_scene()`) clears short-term context and keeps the glossary | yes | yes |
| Forms of address | Records the Vietnamese pronoun pairs used in the scene (per speaker when recognition provides labels) | yes | not included in the prompt (1.8B) |
| Name glossary | User-provided terms plus names extracted by a helper LLM (only pairs that actually occur in the line); the first rendering wins | yes | user glossary only |
| Scene summary | A helper LLM writes one or two sentences every 20 lines, in the background | yes | no |

The prompt is ordered from the most stable to the most variable part: glossary, summary, previous lines, forms
of address, then the line to translate.

Known limitations: a name at the start of an English sentence is not detected as a proper noun, and Chinese has
no inexpensive name detector, so every line with four or more Han characters is sent to the helper LLM.

## Libraries

| Concern | Library |
|---|---|
| Desktop app | PySide6 (Qt Widgets, Qt SVG) |
| CLI, terminal UI, console output, logging | Typer, Textual, Rich |
| Configuration and validation | pydantic, pydantic-settings, platformdirs |
| UI translations | Babel (gettext) |
| LLM client (llama-server) | openai SDK (OpenAI-compatible API), httpx, tenacity |
| Model downloads | huggingface_hub |
| Video probing and processing | PyAV, imageio-ffmpeg (bundled ffmpeg) |
| Subtitles | pysubs2 (SRT/ASS/VTT), charset-normalizer (encoding detection) |
| Scene detection (batch) | PySceneDetect |
| Voice activity detection | pysilero-vad (Silero, no PyTorch) |
| Speech recognition | mlx-whisper (macOS), faster-whisper (Windows), transformers (Qwen3-ASR and its aligner, Cohere Transcribe) |
| System audio capture | SoundCard (WASAPI loopback, Windows), ScreenCaptureKit through PyObjC (macOS) |
| Resampling, audio files | soxr, soundfile |
| Screen capture, subtitle change detection | mss, ImageHash |
| OCR | ocrmac (Apple Vision), RapidOCR (ONNX) |
| Overlay | PySide6 and qasync (asyncio inside the Qt event loop) |
| Playback, lowering other apps' volume | sounddevice, pycaw (Windows) |
| Benchmarks | jiwer (WER/CER), sacrebleu (chrF), psutil |
| Code quality | ruff, mypy, pytest, pre-commit, GitHub Actions (macOS and Windows) |

## Platform constraints

- System audio is captured without recording the app's own voice-over: macOS uses ScreenCaptureKit's
  `excludesCurrentProcessAudio`; on Windows, SoundCard loopback is combined with an `EchoGate` that discards
  audio captured while the voice-over is speaking.
- The overlay must be excluded from screen capture so OCR does not read the translation back:
  `WDA_EXCLUDEFROMCAPTURE` on Windows, `SCContentFilter` on macOS.
- DRM-protected video usually captures as a black frame; a browser extension that reads text subtitles is the
  planned solution.
