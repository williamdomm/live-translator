# Building the Windows installer

This guide is for building and verifying `livetrans-<version>-windows-x64-setup.exe` on a Windows machine. It
is written so that a developer, or a coding agent such as Claude Code, can follow it from start to finish.

**Goal**: a working installer in `dist/`, verified by the checks in [step 4](#4-verify-the-build) and
[step 5](#5-verify-the-installed-app), with any fixes to the packaging code committed.

The macOS build of the same code is already verified (a 677 MB `.dmg`, and a full batch run with the packaged
app). Expect Windows-specific problems, not general ones.

## 1. Prerequisites

| Requirement | How to check / install |
|---|---|
| Windows 10 or 11, 64-bit | `winver` |
| About 15 GB of free disk space | build environment ~4 GB, PyInstaller output ~1.5 GB, cache ~1 GB, models for testing ~4.5 GB |
| Git | `git --version`, or `winget install Git.Git` |
| uv | `uv --version`, or `winget install astral-sh.uv` (open a new terminal afterwards) |
| Inno Setup 6 | `winget install JRSoftware.InnoSetup`; the build looks for `ISCC.exe` on `PATH` or in `C:\Program Files (x86)\Inno Setup 6\` |
| A GPU driver with Vulkan support (for testing) | the bundled `llama-server` is the Vulkan build; NVIDIA, AMD and Intel drivers include Vulkan |

Use a short path for the checkout, such as `C:\src\live-translator`. Deep paths can exceed the Windows path
length limit inside the PyInstaller output.

## 2. Get the code

```powershell
git clone https://github.com/williamdomm/live-translator.git C:\src\live-translator
cd C:\src\live-translator
```

## 3. Build

```powershell
uv run --no-project --python 3.12 python packaging/build.py
```

The script (see [`packaging/build.py`](../packaging/build.py)):

1. downloads the pinned llama.cpp release (`LLAMA_CPP_BUILD`, Vulkan x64 build) and keeps `llama-server.exe`
   with its DLLs in `build/tools/`;
2. installs the app with the Windows extras (`batch live live-windows stt-cpu stt-cohere ocr-onnx tts`) into
   `build/venv/`, separate from any development environment;
3. freezes it with PyInstaller using [`packaging/livetrans.spec`](../packaging/livetrans.spec) into
   `build/pyinstaller/livetrans/`;
4. compiles [`packaging/windows/livetrans.iss`](../packaging/windows/livetrans.iss) with Inno Setup into
   `dist/livetrans-<version>-windows-x64-setup.exe`.

The first run takes 15–30 minutes, mostly downloading and installing PyTorch, and running PyInstaller.

**If PyInstaller fails or the frozen app cannot import a module**, the usual fix is to add the package to
`packages` in `livetrans.spec` (this runs `collect_all` on it, bundling its data files and native libraries).
Warnings about `torch.utils.tensorboard`, `pycparser.lextab` and `scipy.special._cdflib` are expected and
harmless.

## 4. Verify the build

Run the frozen app directly before installing it:

```powershell
$app = "build\pyinstaller\livetrans\livetrans.exe"
& $app --help
& $app config
& $app models
& $app profiles          # must select win-940mx (or the profile set with LIVETRANS_PROFILE)
& "build\pyinstaller\livetrans\livetrans-app.exe"   # the desktop app opens, with no console window
& "build\pyinstaller\livetrans\_internal\tools\llama-server.exe" --version
& "build\pyinstaller\livetrans\_internal\tools\llama-server.exe" --list-devices   # should list the GPU (Vulkan)
```

Check that no model weights were bundled. This should print nothing:

```powershell
Get-ChildItem build\pyinstaller\livetrans -Recurse -Include *.gguf,*.safetensors | Select-Object FullName
```

Then run the real pipeline with the frozen app. This downloads the Windows models on first use (about
4.5 GB: Hy-MT3-1.8B, Whisper turbo CT2, VieNeu; Cohere Nano is only needed for live mode):

```powershell
# a 45-second clip with speech; any video with dialogue works
$ffmpeg = (Get-ChildItem build\pyinstaller\livetrans\_internal\imageio_ffmpeg\binaries\ffmpeg*.exe).FullName
& $ffmpeg -ss 60 -t 45 -i <some video> -c:v libx264 -preset ultrafast -c:a aac $env:TEMP\clip.mp4
& $app batch $env:TEMP\clip.mp4 --to text,speech --target vi --download
```

Expected result: `clip.vi.srt`, `clip.vi.mkv` and a `clip.livetrans\` folder next to the clip, and log lines showing
`llama-server` started from `_internal\tools\`.

Optionally, test live mode with something playing on the speakers. An overlay window with subtitles should
appear; stop with Ctrl+C:

```powershell
& $app live --source audio --to text --target vi --download
```

## 5. Verify the installed app

1. Run `dist\livetrans-<version>-windows-x64-setup.exe`. It installs per user by default, so no administrator
   rights are needed. SmartScreen warns because the installer is not code-signed: choose **More info → Run
   anyway**.
2. Start **livetrans** from the Start menu. The desktop app opens, without a console window
   (`livetrans-app.exe`; `livetrans.exe` stays the command-line program).
3. Open **Models** (`m`): models already downloaded in step 4 show as present. The app shares the model folder
   (`%LOCALAPPDATA%\livetrans\models` and the Hugging Face cache) with the frozen build.
4. Open **Batch** (`b`), add the test clip, and run it.
5. Uninstall from **Settings → Apps** and check that the install folder is removed. Models and settings stay in
   the user's data folders by design.

## 5a. Measure the hardware sizing on this laptop

The app sizes itself to the machine: on a 940MX with 12 GB RAM it translates two scenes at once and
translates each scene while the rest of the film is still being recognized (recognition on the processor,
translation on the graphics card). This has not been measured on a 940MX yet. Use a film or clip of at
least 10 minutes with dialogue in English or Chinese:

```powershell
uv run livetrans profiles | Select-Object -First 3      # what was detected, e.g. "NVIDIA GeForce 940MX, 12 GB RAM, 2.0 GB graphics memory"
uv run livetrans batch D:\clip.mkv --out D:\sized --no-mux                          # sized to the machine
uv run livetrans batch D:\clip.mkv --out D:\preset --no-mux --profile win-940mx     # base profile: one stage at a time, one scene
```

Report the "done in" time of both runs, and watch **Task Manager → Performance** during the first one:
memory in use, and whether the processor and the GPU are both busy. If the first run is slower, or memory
runs out, report that; the fix is in `fit_to` in `src/livetrans/config/profiles.py`.

## 6. Report and commit

Report:

- the installer size, and the size of `build\pyinstaller\livetrans`;
- the result of every check in steps 4, 5 and 5a, including the time of every batch run;
- every change made to make the build work, and why.

Commit fixes to the packaging code (`packaging/`, `src/`, `pyproject.toml`, `uv.lock`) following
[CONTRIBUTING.md](../CONTRIBUTING.md):

- run `uv run ruff check src tests packaging`, `uv run ruff format src tests packaging`, `uv run mypy` and
  `uv run pytest` before committing (`uv sync --extra batch --extra bench --extra live --extra ocr-onnx` first);
- English commit messages, without `Co-Authored-By` trailers;
- never commit `build/` or `dist/` (both are ignored);
- push, tag a release, or upload the installer only when the repository owner asks for it.

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `ISCC.exe` not found | Install Inno Setup 6, or add its folder to `PATH`. A non-elevated `winget` install puts it in `%LOCALAPPDATA%\Programs\Inno Setup 6\`, which the build also checks |
| PyInstaller dies with exit code `3221225477`, or `torch` fails with `WinError 126` on `shm.dll` | The Visual C++ runtime is too old for torch and onnxruntime (they need 14.40 or newer): `winget upgrade Microsoft.VCRedist.2015+.x64` |
| `llama-server.exe` exits immediately or lists no devices | No Vulkan driver: update the GPU driver. To use another llama.cpp build (for example CUDA 12), set `LIVETRANS_LLAMA_SERVER` to its `llama-server.exe` |
| `ModuleNotFoundError` in the frozen app | Add the package to `packages` in `livetrans.spec` and rebuild |
| The antivirus quarantines files in `build\` | Add an exclusion for the checkout folder while building |
| Garbled characters in the console | The app switches the console to UTF-8 at start; use Windows Terminal if the legacy console still misrenders |
| A path is too long | Move the checkout to a shorter path, such as `C:\src\live-translator` |
