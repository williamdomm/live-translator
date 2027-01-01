# livetrans

[![CI](https://github.com/williamdomm/live-translator/actions/workflows/ci.yml/badge.svg)](https://github.com/williamdomm/live-translator/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)
![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Windows-lightgrey)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-green)](LICENSE)
[![Release](https://img.shields.io/github/v/release/williamdomm/live-translator?include_prereleases)](https://github.com/williamdomm/live-translator/releases)

**Offline movie translation for macOS and Windows.** livetrans translates films between Vietnamese, English,
Japanese and Chinese, either live while a video plays or for whole video files, and produces subtitles and
Vietnamese voice-over. Every model runs on your own machine: no cloud services, accounts or API keys.

![livetrans translating a queue of videos](docs/images/app-batch.png)

## Features

- **Two ways to work**
  - **Live**: translates what is playing in any app or browser and shows the result as a subtitle overlay
    on top of the video, as a voice-over, or both. The input is either the system audio or the subtitles
    already on screen (OCR).
  - **Batch**: translates video files or whole folders into `.srt` subtitles and a voice-over track, and
    writes a copy of the video with the new tracks added.
- **Best available source**: batch mode prefers existing text subtitles (a sidecar `.srt` or an embedded
  track) and falls back to speech recognition only when none exist. In films with several audio tracks it
  listens to the original dialogue rather than a dub or a commentary.
- **Speech-first recognition with precise timing**: speech is detected before recognition, so short
  shouts and quiet lines are kept and no text is invented over music. Subtitles appear with the speech, stay
  long enough to read, and leave shortly after it ends. See
  [docs/batch-recognition.md](docs/batch-recognition.md).
- **Context-aware translation**: lines split across subtitles are merged, the surrounding lines of the scene
  are sent with each request, and names and forms of address stay consistent across the film.
- **Translation styles**: `natural`, `uncensored` (keeps profanity and emotional intensity) or `clean`
  (family-friendly). See [docs/style.md](docs/style.md).
- **Resumable**: every step is cached, so an interrupted run continues where it stopped.
- **Desktop app, terminal UI and CLI**: a desktop app for macOS and Windows (English or Vietnamese, light and
  dark) with drag and drop and per-video progress, a Textual terminal interface, and a scriptable command
  line, all built on the same application services.
- **Sized to the machine**: the app reads the machine's memory and graphics memory and picks the models and
  how much work runs at once, from a Windows laptop with a 2 GB GeForce 940MX up to large Apple silicon or
  NVIDIA machines.

| Mode | Input | Output |
|---|---|---|
| Live | System audio, or on-screen subtitles (OCR) | Subtitle overlay and/or voice-over |
| Batch | Video files or folders | `.srt`, voice-over track, `.mkv` with the new tracks |

## How it works

### System overview

```
 ┌─────────────────────────── interfaces ───────────────────────────┐
 │  desktop app (Qt)      terminal UI (Textual)      CLI (Typer)    │   collect choices, draw events
 └───────────────┬──────────────────┬───────────────────┬───────────┘
                 ▼                  ▼                   ▼
 ┌─────────────────────────── application ──────────────────────────┐
 │  batch runner · plan · recognize · translate · voice-over · mux  │   use cases, no UI and no OS code
 │  live session · models · llama-server lifecycle · benchmarks     │
 └───────────────┬───────────────────────────────────┬──────────────┘
                 ▼                                   ▼
 ┌──────────── domain ─────────────┐   ┌──────────── adapters ─────────────────────────────────┐
 │ context, sentence merging,      │   │ llama.cpp · Whisper · Qwen3-ASR · Cohere · VieNeu ·   │
 │ speech timing, progress, ports  │◄──│ Silero · ffmpeg · OCR · audio capture · overlay · OS  │
 └─────────────────────────────────┘   └───────────────────────────────────────────────────────┘
                 config: settings · model catalog · hardware detection · profiles sized to the machine
```

- **Ports and adapters.** The domain is pure Python behind typed ports; every library and OS API lives in an
  adapter, imported only when used, so each machine installs only the extras its profile needs.
- **One codebase, two platforms.** Platform differences stay in adapters, configuration and packaging; the
  desktop app uses the same style on macOS and Windows.
- **Interfaces are thin.** The desktop app, terminal UI and CLI only collect choices and show events. Checking
  options, planning, running, stopping and model downloads live in the application layer, so every interface
  behaves the same and is tested through the same services.

### Batch pipeline

```
video ─► best source: subtitle file ─► embedded text subtitles ─► audio
                                                                   │
            voice activity detection (Silero) finds every line of speech, even one-word shouts
                                                                   │
            speech packed into ≤ 25 s chunks, level-normalized, recognized with word timestamps
                                                                   │
            cues cut at pauses, sentence ends, 7 s and two subtitle lines
                                                                   ▼
   split sentences merged ─► split into scenes at long silences ─► scenes translated in parallel
                                                                   │   (llama.cpp slots, scene context)
                                                                   ▼
                                          timed for reading ─► .srt (two balanced lines)
                                                                   │
                                                                   └─► Vietnamese voice-over ─► .mkv
```

- **Speech first, then recognition.** The recognizer only hears detected speech, so it never invents
  lines over music, hears each short line on its own, and its word timestamps are kept inside the speech
  they belong to. The film's language is decided once from its first half-minute of speech.
- **Subtitles timed for reading.** A cue appears with the speech, stays at least 5/6 s and long enough to
  read at 17 characters per second, leaves at most 0.6 s after the speech ends, never exceeds 7 s, and
  keeps a two-frame gap to the next cue.
- **Translation with memory.** Lines split across subtitles are merged first. Each request carries the
  scene's earlier lines with their translations, the film's names glossary, forms of address already used
  and, on larger machines, a running scene summary and the next lines. The prompt is ordered from the
  most stable to the most variable part, so llama.cpp reuses its cache and only the new line is processed.
- **Scenes translated in parallel.** A film is split into scenes at long silences; each scene keeps its
  own context, so several are translated at once on separate llama.cpp slots. Text generation is limited by
  memory bandwidth, so a second scene costs little more than the first.
- **Stages side by side where the hardware allows.** When speech recognition runs on the processor and
  translation on a graphics card (Windows), each scene is translated as soon as it is recognized. On Apple
  silicon both share one GPU, so the stages run one after the other and only one heavy model is loaded at
  a time.
- **Resumable.** Every stage writes its result next to the output, so a stopped run continues where it
  stopped, including halfway through a translation.

### Live pipeline

```
system audio ─► voice activity detection ─► speech recognition ──┐
                                                                  ├─► sentence merger ─► streaming translation
on-screen subtitles ─► change detection ─► OCR ──────────────────┘          │
                                                                  ┌──────────┴──────────┐
                                                                  ▼                     ▼
                                                       overlay on the video     voice-over (others ducked)
```

The app's own audio is excluded from capture, and the overlay is excluded from screen capture, so neither
is translated again. On faster machines, a draft translation appears while the line is still being
spoken and is replaced by the final one.

### Desktop app

```
 window ─ sidebar (Translate videos · Live translation · Models · Settings) ─ pages
   │
   ├─ worker threads: plan each video as it is added · run the queue · download models · read live output
   │        └─ events (message, progress, video started / finished) ─► Qt signals ─► UI thread
   │
   └─ live mode runs as a child process (it owns the overlay's event loop), started without a console
```

- **Responsive while working.** Planning, runs and downloads happen in background threads; results come back
  as Qt signals, so the window never freezes.
- **Progress that means something.** Each video's bar splits its work by stage (recognition, translation,
  voice-over); the overall bar weights videos by their estimated time and gives one time-left estimate.
- **Hardware profiles.** A base profile per platform, tuned on a reference machine, is sized to the machine
  it runs on (memory, graphics memory); speeds measured on each machine refine later time estimates.
- **Measured, not assumed.** Latency, memory and subtitle accuracy have repeatable benchmarks
  (`livetrans bench`), and the numbers are in [docs/](docs).

## Models

Models are selected per hardware profile. The base profile follows the operating system and is then sized to
the machine; `--profile` or `LIVETRANS_PROFILE` selects a base profile exactly as written (for benchmarks).
The table shows the two reference machines.

| Stage | `mac-m1` (Apple M1, 16 GB) | `win-940mx` (GeForce 940MX, 2 GB VRAM) |
|---|---|---|
| Speech recognition, live | Cohere Transcribe 2 Nano (GPU) | Cohere Transcribe 2 Nano (CPU) |
| Speech recognition, batch: Chinese, English | Qwen3-ASR 0.6B + Qwen3-ForcedAligner (GPU) | Qwen3-ASR 0.6B + Qwen3-ForcedAligner (CPU) |
| Speech recognition, batch: Japanese, Vietnamese | Whisper large-v3-turbo (MLX) | Whisper large-v3-turbo (CTranslate2, int8) |
| Translation, batch | Hy-MT3-7B Q4 (llama.cpp) | Hy-MT3-1.8B Q4 (llama.cpp) |
| Translation, live | Hy-MT3-1.8B Q4 (llama.cpp) | Hy-MT3-1.8B Q4 (llama.cpp) |
| Vietnamese voice-over | VieNeu-TTS v3 Turbo (int8) | VieNeu-TTS v3 Turbo (fp32) |
| OCR | Apple Vision | RapidOCR (ONNX) |

How the base profile is sized to other machines:

| Machine | Batch translation | Scenes at once | Recognition and translation |
|---|---|---|---|
| Mac, under 12 GB | Hy-MT3-1.8B, no glossary model | 1 | one after the other |
| Mac, 16 GB / 24 GB / 48 GB and more | Hy-MT3-7B | 2 / 3 / 4 | one after the other (shared GPU) |
| Windows, graphics memory under 3 GB (GeForce 940MX) | Hy-MT3-1.8B | 1 | side by side with 12 GB RAM or more |
| Windows, 3–4 GB | Hy-MT3-1.8B | 2 | side by side with 12 GB RAM or more |
| Windows, 4–6 GB | Hy-MT3-1.8B, longer context | 3 | side by side with 12 GB RAM or more |
| Windows, 6 GB / 10 GB and more | Hy-MT3-7B (+ glossary model from 10 GB) | 2 / 3 | side by side once the model fits on the card (about 7 GB) |

Run `livetrans models` for sizes, licenses and alternative candidates, and `livetrans profiles` for what was
detected on this machine and the full configuration of each profile. Model weights are distributed under
their own licenses.

## Installation

### Installers

Download the installer for your platform from the
[Releases](https://github.com/williamdomm/live-translator/releases) page. The current build is
[0.2.1](https://github.com/williamdomm/live-translator/releases/tag/v0.2.1) (pre-release, macOS); changes are
listed in [CHANGELOG.md](CHANGELOG.md).

| Platform | File | Requirements |
|---|---|---|
| macOS | `livetrans-<version>-macos-arm64.dmg` (about 460 MB) | Apple Silicon, macOS 13 or later |
| Windows | `livetrans-<version>-windows-x64-setup.exe` | Windows 10/11, 64-bit; a GPU with Vulkan support is recommended |

The installers include everything the app needs, including llama.cpp and ffmpeg. Model weights are not
included: on first launch the app shows how much it needs and downloads the models for your machine with
one click (**Download all**). It checks free disk space first.

The installers are not yet code-signed, so the operating system asks for confirmation on first launch:

- **macOS**: drag livetrans to Applications, then right-click it and choose **Open**. Live mode also needs the
  Screen & System Audio Recording permission (System Settings → Privacy & Security); the app links there.
- **Windows**: if SmartScreen appears, choose **More info → Run anyway**.

Each release lists the SHA-256 of its files; to check a download: `shasum -a 256 <file>` on macOS,
`Get-FileHash <file>` in PowerShell.

### From source

Requirements:

- [uv](https://docs.astral.sh/uv/), which also installs Python 3.12
- `llama-server` from [llama.cpp](https://github.com/ggml-org/llama.cpp) on `PATH`
  - macOS: `brew install llama.cpp`
  - Windows: see [docs/windows.md](docs/windows.md) for choosing a CUDA 12 or Vulkan build
- ffmpeg is bundled through `imageio-ffmpeg`; no separate install is needed.

```bash
git clone https://github.com/williamdomm/live-translator.git
cd live-translator
```

macOS:

```bash
uv sync --extra batch --extra live --extra live-macos --extra stt-mlx --extra stt-cohere --extra ocr-macos --extra tts
```

Windows:

```powershell
uv sync --extra batch --extra live --extra live-windows --extra stt-cpu --extra stt-cohere --extra ocr-onnx --extra tts
```

Model weights are downloaded on first use when downloads are allowed (`--download` on the command line, or
the Models screen in the UI). GGUF files are stored in the OS data folder (override with
`LIVETRANS_MODELS_DIR`); other models use the Hugging Face cache. On macOS, live mode requires the Screen
Recording permission for the terminal application.

## Usage

### Desktop app

Open the installed app, or run `uv run livetrans` from a source checkout. On first launch a banner shows the
models this computer still needs and their size; **Download all** fetches them once.

**Translate videos** — drop films or folders, or use **Add videos…** / **Add a folder…**.

- Each video is checked as soon as it is added: length, source (subtitles or audio) and estimated time, so the
  list shows what will happen before anything runs. Long file names end in "…"; hover to see the full name
  and folder.
- The few options that matter are always visible (translate into, subtitles and/or voice-over, where to save);
  the rest are under **More options** (original language, style, quality, bilingual subtitles, `.mkv` copy,
  scene detection, start over).
- **Start** runs the queue. Every video shows its stage and percentage with its own bar; the bar below shows
  the whole run, weighted by each video's estimated time, with the time left. **Stop** keeps finished work, and
  **Start** continues where it stopped. **Open results** appears when the run is done.
- Models that are missing for this run are offered once, with names, sizes and free disk space, when you
  press Start.

**Live translation** — choose the sound or on-screen subtitles, the language and the output (subtitles over
the video, voice-over, or both), then **Start**. On macOS the page links to the permission it needs.

**Models** — what this computer needs, what is already here, and one button for the rest; downloads run in
the background. **Settings** — app language (applied at once), where results go, and what livetrans chose for
this computer (translation model, scenes at once).

| Light | Dark |
|---|---|
| ![Translate videos, light](docs/images/app-batch.png) | ![Translate videos, dark](docs/images/app-batch-dark.png) |
| ![Live translation](docs/images/app-live.png) | ![Models](docs/images/app-models.png) |

| Shortcut (`⌘` on macOS) | Action |
|---|---|
| `Ctrl+1` / `Ctrl+2` / `Ctrl+3` / `Ctrl+,` | Translate videos / Live translation / Models / Settings |
| `Ctrl+O` | Add videos (Translate videos page) |
| `Ctrl+Return` | Start, or Stop while running (Translate videos and Live pages) |
| `Delete` or `Backspace` | Remove the selected videos from the list |
| Double-click a finished video | Open its results folder |

Files can be dropped anywhere on the Translate videos page. Choices are remembered between sessions, except
"Start over", and the Details log has a **Copy** link for bug reports.

The app follows the system's light or dark mode. Its look is
described by a small set of colour tokens, a serif for titles, and line icons drawn for the app.

### Terminal UI

`livetrans ui` opens the same features in the terminal, for keyboard use or a remote machine.

![Batch screen](docs/images/tui-batch.svg)

### Command line

```bash
# Live: translate system audio into Vietnamese subtitles
uv run livetrans live --source audio --to text --target vi --download

# Live: read on-screen subtitles (drag to select the region) and speak a Vietnamese voice-over
uv run livetrans live --source screen --to speech --target vi

# Batch: show the plan and time estimate without running
uv run livetrans batch ~/Movies --to text,speech --target vi --dry-run

# Batch: pick videos interactively, then run
uv run livetrans batch ~/Movies --to text,speech --target vi --pick --download
```

From a source checkout, prefix commands with `uv run`; with the installed app, run the `livetrans` executable
directly. Run `livetrans <command> --help` for all options. In batch mode, `--quality best` uses the larger
translation model on machines whose default is the smaller one. On a 2 GB GPU it runs partly on the CPU and is
several times slower. Voice-over is currently available for Vietnamese only;
subtitles are available in all four languages.

### Batch output

By default, results are written next to each video:

| File | Contents |
|---|---|
| `movie.vi.srt` | Translated subtitles |
| `movie.vi.mkv` | A copy of the video with the translated subtitle and voice-over tracks added. The video stream is copied without re-encoding, and the original audio and subtitle tracks are kept. On by default on the command line (disable with `--no-mux`); in the desktop app under **More options**. |
| `movie.livetrans/` | Intermediate results (transcript, translation, voice-over audio) used to resume interrupted runs. Safe to delete once a run has completed. |

To write results elsewhere, choose **Save results → In a folder I choose** in the app, pass `--out <folder>`, or save a default with
`livetrans config --batch-out <folder>` (`--batch-out ""` restores the default). Use `--force` to redo every
step.

### Configuration

Saved preferences (UI language, translation style, batch output folder) are managed from the UI or with
`livetrans config`. Settings can also be provided as environment variables or in a `.env` file:

| Variable | Purpose |
|---|---|
| `LIVETRANS_PROFILE` | Hardware profile (`mac-m1`, `win-940mx`) |
| `LIVETRANS_MODELS_DIR` | Folder for GGUF model files |
| `LIVETRANS_LLAMA_SERVER` | Path to the `llama-server` executable |
| `LIVETRANS_UI_LANGUAGE` | `en` (default) or `vi` |
| `LIVETRANS_STYLE` | `natural` (default), `uncensored` or `clean` |
| `LIVETRANS_BATCH_OUT_DIR` | Default batch output folder |
| `LIVETRANS_LOG_LEVEL` | Logging level, `INFO` by default |

Precedence: environment variables, then `.env`, then saved preferences, then built-in defaults.

## Performance

Measured on an Apple M1 with 16 GB of RAM (December 2026):

| Measurement | Result |
|---|---|
| Live, speech to translated subtitle (Cohere Nano + Hy-MT3-1.8B) | 1.4 s median after the line ends |
| Live speech recognition, per segment | 190 ms (Cohere Nano) vs 2.58 s (Whisper turbo) |
| Batch translation with Hy-MT3-7B | first token 0.83 s, full line 2.76 s (median) |
| Batch end to end, subtitles to voice-over and `.mkv` | about 3.2 s per line |
| Peak memory, batch / live | 3.28 GB / 2.98 GB |

Details are in [docs/latency.md](docs/latency.md) and [docs/memory.md](docs/memory.md). The Windows profile
has not yet been measured on its target hardware; [docs/windows.md](docs/windows.md) lists estimates.

## Documentation

| Document | Contents |
|---|---|
| [Architecture](docs/architecture.md) | Layers, the desktop app, ports and adapters, context handling, libraries used |
| [Latency](docs/latency.md) | Measurements and the techniques used to keep latency low |
| [Memory](docs/memory.md) | Memory measurements and optimizations |
| [Batch recognition and timing](docs/batch-recognition.md) | How subtitles are timed, with measurements |
| [Translation styles](docs/style.md) | How styles work, with sample output |
| [Windows setup](docs/windows.md) | llama.cpp builds, drivers and expected speed on a 940MX |
| [Building the Windows installer](docs/build-windows.md) | Step-by-step build and verification on Windows |
| [Benchmarks](bench/README.md) | Comparing candidate models on your own machine |
| [Contributing](CONTRIBUTING.md) | Development setup, conventions and UI translations |

## Roadmap

- [x] Batch mode on macOS and Windows: subtitles or audio to `.srt`, voice-over and `.mkv`, with resume
- [x] Live mode: system audio (WASAPI on Windows, ScreenCaptureKit on macOS) or screen OCR, to overlay and voice-over
- [x] Context handling: sentence merging, scene resets, forms of address, name glossary, scene summaries
- [x] Desktop app (macOS and Windows) and terminal UI, in English and Vietnamese
- [x] Profiles sized to the machine; scenes translated in parallel
- [x] Translation styles
- [x] Benchmarks, and CI on macOS and Windows (ruff, mypy, pytest)
- [ ] Measurements on the GeForce 940MX
- [ ] Live mode validated with real screen capture across common players
- [ ] Voice-over in English, Japanese and Chinese
- [ ] Browser extension for DRM-protected streams, which capture as a black screen

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup, architecture
rules and the workflow for UI translations.

## License

livetrans is licensed under the [Apache License 2.0](LICENSE). Model weights are downloaded separately and are
distributed under their own licenses; run `livetrans models` to list them.
