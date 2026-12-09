# Windows setup (GeForce 940MX laptop)

The same code runs on Windows and macOS. The differences are in the `win-940mx` profile, selected automatically
on Windows: Hy-MT3-1.8B on the GPU, speech recognition on the CPU (live: Cohere Transcribe 2 Nano, batch:
Whisper turbo), and VieNeu in fp32.

## 1. Tools

```powershell
winget install astral-sh.uv          # Python and package management (ffmpeg is bundled with the app)
```

**llama.cpp (`llama-server.exe`)**: download a Windows release from
[github.com/ggml-org/llama.cpp/releases](https://github.com/ggml-org/llama.cpp/releases), extract it and add the
folder to `PATH`.

- The 940MX is a Maxwell GPU (compute capability 5.0), which CUDA 13 no longer supports. Choose a
  **CUDA 12.x** build, or a **Vulkan** build (slightly slower, needs only the graphics driver).
- NVIDIA drivers for Maxwell are on the legacy branch: install the latest driver that still supports the 940MX.
- Check the 940MX memory type with GPU-Z: GDDR5 variants translate about twice as fast as DDR3 variants.

## 2. Install the app

```powershell
git clone https://github.com/williamdomm/live-translator.git
cd live-translator
uv sync --extra batch --extra live --extra live-windows --extra stt-cpu --extra stt-cohere --extra ocr-onnx --extra tts
```

## 3. Live mode

```powershell
uv run livetrans live --source audio --to text --target vi --download   # system audio
uv run livetrans live --source screen --to text --target vi             # drag to select the subtitle region
```

With voice-over enabled, the app temporarily lowers the volume of other applications (pycaw) and ignores audio
captured while it is speaking, so it does not translate its own voice.

## 4. Batch mode

```powershell
uv run livetrans batch "D:\Movies" --to text --target vi --dry-run      # plan and time estimate
uv run livetrans batch "D:\Movies" --to text,speech --pick --download    # pick videos, allow first-time downloads
```

First-time downloads: Hy-MT3-1.8B Q4 (1.35 GB); Whisper turbo CT2 (1.6 GB, batch mode when a film has no text
subtitles); Cohere Transcribe 2 Nano (0.9 GB, live mode); VieNeu (about 0.6 GB, for voice-over).

## Estimated speed on a 940MX (not yet measured)

| Task | Estimate |
|---|---|
| Translation | 2–4 s per line; a two-hour film (about 1,500 lines) takes 1–1.7 hours |
| Speech recognition (films without subtitles) | roughly the film's duration (Whisper turbo int8 on a dual-core CPU) |
| Voice-over | about half the film's duration |

Long films are best processed overnight. A run stopped with Ctrl+C continues from the last translated line when
the same command is run again.
