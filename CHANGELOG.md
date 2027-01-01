# Changelog

All notable changes to livetrans. Versions follow [Semantic Versioning](https://semver.org/); the format is
based on [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Added

- Films with several audio tracks: the original dialogue is used instead of a dub in the target language or a
  commentary; `--source` picks the track in that language.
- Language tags with a region (`ja-JP`, `en-US`) and subtitle files named in another case are recognized.

### Changed

- A film that already has subtitles in the target language is no longer sent through speech recognition, and
  the models for it are not asked for.
- Uncompressed audio (up to 1 GB for a film) is deleted from the work folder once it has been used.

### Fixed

- MP4 films with subtitles or a timecode track failed at the last step, writing the output video.
- Subtitles were early by the delay of an audio track that starts late.
- Forced subtitles (foreign-language lines only) were taken for the film's whole dialogue.
- A reused subtitle file was rewritten, losing its styling and line breaks.
- The voice-over of an earlier translation was reused after the translation had changed.
- An interrupted run could leave a broken video or voice-over that looked finished.
- An interrupted model download was shown as complete.
- Live mode hung without a message when translation failed, and lost the last line when its source ended.
- Time estimates just under an hour read "60 min".

## [0.2.1] — 2026-12-31

Fixes live translation of system audio on macOS, which crashed in 0.2.0. Updating is recommended.

### Added

- `livetrans --version`, and the version with a link to the releases in the desktop app's Settings.
- Desktop app: drop files anywhere on Translate videos; `Ctrl/⌘+O` adds videos; `Ctrl/⌘+Return` starts and
  stops; quality, bilingual subtitles, scene detection and "show the original line" are remembered; the
  Details log has a Copy link; the window title shows the current page.
- Episodes are listed in natural order (Episode 2 before Episode 10).
- Issue templates; the Package workflow writes a SHA-256 file next to each installer.
- The open window follows a switch between light and dark mode.
- The command line answers an unknown language or profile, or a glossary file it cannot use, with what to change.

### Fixed

- macOS: live translation from system audio crashed at start (0.2.0 included), because a library it needs was
  not declared and so not installed or packaged.
- The translation model no longer stays in memory after quitting during a run or stopping live mode.
- Preferences and unfinished translations are written in one step, so a crash or power cut cannot damage them; a
  file that is damaged anyway is redone (translations) or set aside (preferences) instead of failing every time.
- A results folder that cannot be written to is reported before any work starts.
- A run that could not start is reported as failed, not as "Done: 0 videos".
- The queue survives a language change, and the change waits for downloads and live mode.
- The results folder chosen in Settings applies at once; the queue's right-click menu acts on the row under the
  pointer; download errors stay visible, and every download checks the free disk space.
- `._` companion files on external drives are not listed as videos.
- A file renamed or deleted while being dragged into the app no longer stops it.

## [0.2.0] — 2026-12-14

First published build (pre-release): a macOS disk image; the Windows installer follows after it is checked on
the reference laptop.

### Added

- **Desktop app** (Qt), now the default interface: drag and drop, each video checked as soon as it is added,
  per-video progress with an overall bar weighted by estimated time, one Start/Stop button, models offered once
  at Start, light and dark mode, English and Vietnamese, logo and line icons.
- **Profiles sized to the machine**: memory and graphics memory decide the translation model, how many scenes
  are translated at once, and whether recognition and translation run side by side (Windows).
- **Scenes translated in parallel** on separate llama.cpp slots, each with its own context.
- **Qwen3-ASR** for Chinese and English films (fewer errors and tighter timing than Whisper turbo).
- **Speech-first batch recognition**: voice activity detection before recognition; subtitles timed for
  reading, never lingering into silence.
- Installers: a macOS `.dmg` and a Windows installer (Inno Setup), models downloaded from inside the app.

### Changed

- Lines split mid-sentence are joined in every source language; a reply that cuts in gets its own subtitle.
- Translated subtitles always fit two balanced lines.
- Long video names end in "…" instead of widening the list; scroll bars float over the content.
- The macOS installer is lzma-compressed and leaves out unused Qt parts (678 → 458 MB).
- The Package workflow runs only by hand and never replaces files on a release.

### Fixed

- Windows: child programs (ffmpeg, llama-server) no longer open console windows under the desktop app.
- Windows: one translation slot on graphics cards under 3 GB (two ran out of memory on a 2 GB card).
- Packaged app: scene detection and Qwen3-ASR's data files are included.

## [0.1.0]

- Live mode (system audio or on-screen subtitles → overlay and voice-over) and batch mode (subtitles or audio →
  `.srt`, voice-over, `.mkv`), terminal UI, translation styles, benchmarks.

[Unreleased]: https://github.com/williamdomm/live-translator/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/williamdomm/live-translator/releases/tag/v0.2.1
[0.2.0]: https://github.com/williamdomm/live-translator/releases/tag/v0.2.0
