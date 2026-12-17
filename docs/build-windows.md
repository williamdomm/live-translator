# Windows: set up, check, measure and build

This guide takes a Windows machine from a fresh clone to a verified installer
(`livetrans-<version>-windows-x64-setup.exe`). It is written so that a developer, or a coding agent such as
Claude Code running on the Windows machine, can follow it from start to finish and report back.

**Goal of a session**

1. The test suite passes on Windows.
2. The desktop app runs from source and looks and behaves right on Windows (checklist in step 5).
3. A batch run and a live run work on this machine (step 6).
4. The hardware sizing is measured on this laptop (step 7).
5. The installer builds, installs, and runs without a console window (steps 8–9).
6. Fixes are committed, and a report is written (step 10); the installer goes on the release only when the
   owner asks (step 11).

Work through the steps in order. When a step fails, fix the cause (see [Troubleshooting](#troubleshooting)),
note what you changed and why, and continue.

## 0. Context

- **What livetrans is**: a local film translator (Vietnamese, English, Japanese, Chinese). Batch mode turns
  whole videos into `.srt` subtitles and an optional Vietnamese voice-over; live mode translates whatever is
  playing. Everything runs on the machine: llama.cpp for translation, Whisper / Qwen3-ASR for speech, VieNeu
  for the voice. See the [README](../README.md) for the architecture.
- **Reference Windows machine**: GeForce 940MX with 2 GB of graphics memory, 12 GB RAM, 7th-generation Intel
  Core i5. Translation runs on the graphics card (Vulkan build of llama.cpp), speech recognition on the
  processor.
- **Already verified on macOS** (Apple M1): tests, the desktop app, batch and live runs, the packaged `.dmg`.
- **New and not yet run on Windows**, so check these with care:
  - the Qt desktop app (default interface): look, fonts, icons, drag and drop, file dialogs, scaling;
  - the windowed executable `livetrans-app.exe` (no console) beside the console `livetrans.exe`;
  - hardware detection (`nvidia-smi`, else `Win32_VideoController`) and the sizing built on it;
  - recognition running beside translation on the 940MX (two scenes at once does not fit its 2 GB: measured
    Vulkan `ErrorOutOfDeviceMemory`, so cards under 3 GB translate one scene at a time);
  - the app icon in the installer, Start menu, taskbar and window.
- **Rules for this repository**: English in code, comments, docs and commit messages; no `Co-Authored-By` or
  other AI attribution lines in commits; never push tags, publish releases or upload installers unless the
  repository owner asks for that exact action.

## 1. Prerequisites

| Requirement | Check | Install |
|---|---|---|
| Windows 10 or 11, 64-bit | `winver` | — |
| ~25 GB free disk | `Get-PSDrive C` | build ~6 GB, models ~8 GB, test videos and results |
| Git | `git --version` | `winget install Git.Git` |
| uv (installs Python 3.12) | `uv --version` | `winget install astral-sh.uv`, then open a new terminal |
| Visual C++ runtime 14.40 or newer | `Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' \| Select Version` | `winget install Microsoft.VCRedist.2015+.x64` (or `winget upgrade …`) |
| GPU driver with Vulkan | `nvidia-smi` lists the card; `vulkaninfo --summary` if installed | NVIDIA / AMD / Intel driver from the vendor |
| Inno Setup 6 (step 8 only) | `Get-Command ISCC.exe`, or `C:\Program Files (x86)\Inno Setup 6\ISCC.exe` exists | `winget install JRSoftware.InnoSetup` |

Use a short path for the checkout, such as `C:\src\live-translator`: deep paths can exceed the Windows path
limit inside the PyInstaller output. Use PowerShell (Windows Terminal) for every command below.

Set this once per terminal; Hugging Face's Xet transfer stalls on slow connections:

```powershell
$env:HF_HUB_DISABLE_XET = "1"
```

## 2. Get the code

```powershell
git clone https://github.com/williamdomm/live-translator.git C:\src\live-translator
cd C:\src\live-translator
git log --oneline -1
```

If the folder already exists: `git pull --ff-only`.

## 3. Development environment and tests

```powershell
uv sync --extra batch --extra live --extra live-windows --extra stt-cpu --extra stt-cohere --extra ocr-onnx --extra tts --extra bench
uv run ruff check src tests packaging
uv run mypy src
uv run pytest -q
```

Expected: ruff and mypy report no issues; pytest passes (113 tests on macOS at the time of writing; a few may
be skipped on Windows). The desktop app tests run offscreen (`tests/unit/test_gui.py`), so no window opens.

Then check what the app detects on this machine:

```powershell
uv run livetrans profiles | Select-Object -First 30
```

The first line should read like `This machine: NVIDIA GeForce 940MX, 12 GB RAM, 2.0 GB graphics memory`. In
the profile below it, check: `"name": "win-940mx"`, `"mt": "hymt3-1.8b-q4"`, `"mt_slots": 1`,
`"overlap_stages": true`, `"gpu_memory_mb": 2048`. If the card or its memory is missing, see
[Troubleshooting](#troubleshooting) (hardware detection).

## 4. Models

The app downloads models only after asking. For this machine it needs about 8 GB:

| Model | Used for | Size |
|---|---|---|
| hymt3-1.8b-q4 | translation (graphics card) | 1.4 GB |
| whisper-turbo-ct2 | speech recognition: Japanese, Vietnamese, language detection (CPU, int8) | 1.6 GB |
| qwen3-asr-0.6b + qwen3-aligner-0.6b | speech recognition: Chinese, English (CPU) | 1.5 + 1.8 GB |
| cohere-nano | live speech recognition | 0.9 GB |
| vieneu-v3-turbo | Vietnamese voice-over | 0.6 GB |

Download them through the app in step 5 (Models page → **Download all**), which also tests that page.
Alternatively, from the terminal: `uv run livetrans models` lists them, and any batch or live command with
`--download` fetches what it needs.

## 5. The desktop app from source

```powershell
uv run livetrans
```

(`livetrans` without a command opens the desktop app; `livetrans ui` opens the terminal UI.) Go through this
checklist and note every item that is wrong, with a screenshot when it is visual:

**Window and look**

- [ ] The window opens with the logo (a clay square with a speech bubble) in the title bar and the taskbar.
- [ ] Sidebar: logo + "livetrans" at the top; four items with line icons; the selected one is a white card
      with a clay icon; the detected machine at the bottom.
- [ ] Page titles use a serif font (Georgia or Cambria on Windows); body text is the system font; nothing is
      cut off or overlapping.
- [ ] Checkboxes show a box, and a white check on clay when ticked; radio buttons show a ring that fills with
      clay; drop-downs show a small chevron. (These glyphs are PNG files the app writes to
      `%TEMP%\livetrans-ui\`.)
- [ ] Display scaling 100 %, 125 % and 150 % (Settings → System → Display): text and icons stay sharp and
      nothing overlaps.
- [ ] Dark mode (Settings → Personalization → Colors → Dark): the app opens dark (warm charcoal, light text).
      Restart the app after switching.

**Translate videos**

- [ ] Drag a video file from Explorer onto the drop zone: it is listed and, within a few seconds, shows
      length · source · estimated time.
- [ ] Drag a folder: every video in it is listed; other files are ignored.
- [ ] "Add videos…" and "Add a folder…" open the standard Windows dialogs.
- [ ] Delete (key) removes the selected video; right-click shows the menu; "Clear list" empties the list.
- [ ] Choosing English as the target disables Voice-over with a tooltip.
- [ ] "In a folder I choose" → Choose… opens a folder dialog; the choice is remembered after a restart.
- [ ] Ctrl+1, Ctrl+2, Ctrl+3 and Ctrl+, switch pages; Ctrl+O adds videos; Ctrl+Return starts and stops.
- [ ] Files dropped anywhere on the page (not only on the drop zone) are added.
- [ ] A video with a very long file name (rename a copy to 120+ characters): the Videos card keeps its
      width; the name ends in "…"; hovering it shows the full name and its folder.
- [ ] Add 8 or more videos, then open Details: the scroll bars float over the right edge (thin, no gutter);
      the list, the cards and the page keep their width when a scroll bar appears. Mouse wheel, dragging the
      bar and Page Up / Page Down scroll as usual.

**Models**

- [ ] The summary shows the detected machine, free disk, and what is still to download.
- [ ] **Download all** downloads the required models one after another while the app stays usable; each row
      turns into "✓ On this computer"; the banner above the pages disappears when nothing required is
      missing.

**Settings**

- [ ] App language → Tiếng Việt rebuilds the window in Vietnamese at once (and back to English).
- [ ] "This computer" shows the card, the translation model, 1 scene at a time, and "side by side".
- [ ] "Open models folder" and "Open logs folder" open Explorer.

## 6. Batch and live runs

Prepare two test clips of 3–5 minutes with dialogue: one English or Chinese (Qwen3-ASR path) and one
Japanese (Whisper path). The bundled ffmpeg can cut them:

```powershell
$ffmpeg = (uv run python -c "import imageio_ffmpeg as m; print(m.get_ffmpeg_exe())")
& $ffmpeg -ss 600 -t 240 -i "D:\Films\some film.mkv" -c:v libx264 -preset ultrafast -c:a aac D:\test\en.mp4
```

**Batch, in the desktop app**: drop both clips on Translate videos and press Start. Check:

- [ ] Each video's row moves Waiting → Recognizing speech · N% → Translating · N% → Done, with its own bar.
- [ ] The run bar shows "1 of 2 · en.mp4 · N% in total · about … left" and moves smoothly.
- [ ] "Open results" opens the folder; `en.vi.srt` is there and reads well (two lines at most per subtitle,
      timing follows the speech).
- [ ] Details shows the log without errors.
- [ ] Stop in the middle of the second clip, then Start again: it continues where it stopped.

**Live, in the desktop app**: play a video with sound in a browser, choose "The sound", Start.

- [ ] Subtitles appear over the screen within a few seconds of speech; Stop ends it; no console window
      appears.
- [ ] Repeat with Voice-over ticked (Vietnamese): other apps' volume drops while the voice speaks.

## 7. Measure the hardware sizing

The sized profile translates each scene while the rest of the film is still being recognized (on a 2 GB
card one scene at a time: two contexts do not fit). Its speed has not been measured on a 940MX. Use one film or clip of at least 10 minutes in
English or Chinese, and close other heavy apps:

```powershell
uv run livetrans batch D:\test\long.mkv --out D:\test\sized --no-mux --force
uv run livetrans batch D:\test\long.mkv --out D:\test\preset --no-mux --force --profile win-940mx
```

The first run uses the sizing (stages side by side); the second the base profile as written
(one scene, one stage at a time). During the first run, keep **Task Manager → Performance** open and note:
peak memory in use, whether the processor and the GPU are busy at the same time, and whether the machine
swaps (disk activity on C: with memory near full).

Report both "done in" times. Decide from the numbers:

- sized run faster and memory below ~11 GB → keep it;
- sized run slower, or memory full → in `fit_to` (`src/livetrans/config/profiles.py`) turn off
  `overlap_stages` for cards under 4 GB; run the tests; repeat the measurement.

## 8. Build the installer

```powershell
uv run --no-project --python 3.12 python packaging/build.py
```

The script ([`packaging/build.py`](../packaging/build.py)):

1. downloads the pinned llama.cpp release (Vulkan x64) and keeps `llama-server.exe` with its DLLs;
2. installs the app with the Windows extras into `build\venv\` (separate from the development environment);
3. freezes it with PyInstaller ([`packaging/livetrans.spec`](../packaging/livetrans.spec)) into
   `build\pyinstaller\livetrans\`, with two executables: `livetrans-app.exe` (windowed) and `livetrans.exe`
   (console), both with the app icon (`packaging\windows\livetrans.ico`);
4. compiles [`packaging/windows/livetrans.iss`](../packaging/windows/livetrans.iss) with Inno Setup into
   `dist\livetrans-<version>-windows-x64-setup.exe`.

The first run takes 15–30 minutes. Warnings about `torch.utils.tensorboard`, `pycparser.lextab` and
`scipy.special._cdflib` are expected. If the frozen app cannot import a module, add the package to
`packages` in `livetrans.spec` and rebuild.

Then check the frozen build before installing it:

```powershell
$dir = "build\pyinstaller\livetrans"
& "$dir\livetrans.exe" --help
& "$dir\livetrans.exe" profiles | Select-Object -First 1
& "$dir\_internal\tools\llama-server.exe" --version
& "$dir\_internal\tools\llama-server.exe" --list-devices       # must list the GPU (Vulkan)
Get-ChildItem $dir -Recurse -Include *.gguf,*.safetensors       # must print nothing: no weights bundled
Start-Process "$dir\livetrans-app.exe"                          # the desktop app, with no console window
```

## 9. Check the installed app

1. Run `dist\livetrans-<version>-windows-x64-setup.exe`. It installs per user (no administrator rights).
   SmartScreen warns because the installer is not code-signed: **More info → Run anyway**.
   - [ ] The installer window shows the livetrans icon.
2. Start **livetrans** from the Start menu.
   - [ ] The desktop app opens with no console window; the Start menu entry, taskbar button and window show
         the logo.
   - [ ] Models already downloaded in step 5 show as present (the installed app shares
         `%LOCALAPPDATA%\livetrans` and the Hugging Face cache).
3. Translate one clip from the installed app (step 6, batch). Then a short live run.
   - [ ] Live mode starts no console window (the app runs `livetrans.exe live …` hidden).
4. Uninstall from **Settings → Apps**.
   - [ ] The install folder is removed; models and settings stay (by design).

## 10. Report and commit

Write the report as a Markdown message with these sections:

```markdown
## Windows session report — <date>, commit <hash>

Machine: <CPU>, <RAM>, <GPU and its memory>, Windows <version>, driver <version>

### Tests
pytest: <passed / failed / skipped>; ruff; mypy

### Desktop app checklist (step 5)
<every unchecked item, what happened, screenshot names>

### Runs (step 6)
| Clip | Language | Length | Done in | Notes |

### Sizing measurement (step 7)
| Run | Done in | Peak memory | CPU and GPU busy together? | Swapping? |
Decision taken (and code changed, if any)

### Installer (steps 8–9)
Installer size; size of build\pyinstaller\livetrans; every check result

### Changes made
<file: what and why>
```

Commit fixes following [CONTRIBUTING.md](../CONTRIBUTING.md):

- before committing: `uv run ruff check src tests packaging`, `uv run ruff format src tests packaging`,
  `uv run mypy src`, `uv run pytest -q`;
- after changing user-visible text, update the translation catalogs (CONTRIBUTING.md, "UI text and
  translations");
- English commit messages, without `Co-Authored-By` or other AI attribution lines;
- never commit `build\` or `dist\` (both ignored);
- push commits to `main` when the owner asked for it; never tag, publish a release or upload the installer
  without the owner's explicit request.

## 11. Attach the installer to the release (only when the owner asks)

Release [v0.2.0](https://github.com/williamdomm/live-translator/releases/tag/v0.2.0) is published with the
macOS `.dmg`; the Windows installer is added to the same release once steps 8–9 pass. Releases are made by
hand: a tag does not start any build, and nothing on a release is replaced automatically.

With the GitHub CLI (`winget install GitHub.cli`, then `gh auth login`):

```powershell
$setup = Get-ChildItem dist\livetrans-*-windows-x64-setup.exe | Select-Object -First 1
Get-FileHash $setup.FullName -Algorithm SHA256          # add this to the release notes
gh release upload v0.2.0 $setup.FullName --repo williamdomm/live-translator
```

`gh release upload` refuses a file name the release already has; do not add `--clobber` unless the owner asks
to replace it. Then edit the release notes: move "Windows" from "Not attached yet" to the list of files, with
the size and SHA-256.

Without a local build, the **Package** workflow can build the installer on GitHub (Actions → Package → Run
workflow, `release_tag` = `v0.2.0`), but that build has not been checked on the laptop; prefer the one from
steps 8–9.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `uv sync` fails building a package | Old Visual C++ runtime (step 1), or an unsupported Python: `uv python list` must show 3.12 |
| `torch` fails with `WinError 126` on `shm.dll`, or PyInstaller exits with `3221225477` | Visual C++ runtime too old: `winget upgrade Microsoft.VCRedist.2015+.x64` |
| `livetrans profiles` shows no graphics card or no memory | `nvidia-smi` not found (the NVIDIA driver installs it in `C:\Windows\System32`); otherwise the PowerShell `Win32_VideoController` query is used, which caps memory at 4 GB. Code: `src/livetrans/config/hardware.py` |
| The app picks the 7B model on the 940MX | Detection reported 6 GB or more of graphics memory: check the first line of `livetrans profiles`; fix detection rather than the profile |
| `llama-server.exe` exits at once or lists no devices | No Vulkan driver: update the GPU driver. To try a CUDA 12 build instead, set `LIVETRANS_LLAMA_SERVER` to its `llama-server.exe` (CUDA 13 builds do not support Maxwell cards such as the 940MX) |
| Translation is very slow and the GPU is idle | llama-server fell back to the CPU: read `%LOCALAPPDATA%\livetrans\logs\llama-hymt3-1.8b-q4.log` for the Vulkan device line and the number of offloaded layers |
| `llama-server exited with code 1`; its log shows `ErrorOutOfDeviceMemory` | The translation model and its contexts do not fit the graphics card: `mt_slots` (one context per slot) is too high for the card in `fit_to`; close other apps that use the GPU |
| Memory full during a batch run | The sized profile holds recognition and translation together: measure as in step 7 and adjust `fit_to` |
| Checkboxes, radio buttons or drop-down arrows are invisible | The PNG glyphs could not be written: check `%TEMP%\livetrans-ui\` holds `check-*.png` and `chevron-*.png` |
| Blurry text or icons at 125 % / 150 % | Report it with a screenshot (Qt high-DPI scaling); do not change Windows compatibility settings |
| The windowed app closes at once with no message | Run `build\pyinstaller\livetrans\livetrans.exe gui` from a terminal to see the error, and read `%LOCALAPPDATA%\livetrans\logs\livetrans.log` |
| A console window flashes when live mode starts | The child process must be `livetrans.exe` started with `CREATE_NO_WINDOW` (`config/runtime.py`: `self_command`, `no_window_flags`) |
| Downloads stall at a few percent | `$env:HF_HUB_DISABLE_XET = "1"` in the terminal before starting the app or the command |
| `ISCC.exe` not found | Install Inno Setup 6, or add its folder to `PATH`; a per-user install is in `%LOCALAPPDATA%\Programs\Inno Setup 6\`, which the build also checks |
| `ModuleNotFoundError` in the frozen app | Add the package to `packages` in `livetrans.spec`, rebuild |
| The antivirus quarantines files in `build\` | Add an exclusion for the checkout folder while building |
| A path is too long | Move the checkout to a short path such as `C:\src\live-translator` |
| Garbled characters in the console | The app switches the console to UTF-8; use Windows Terminal if the legacy console still misrenders |
