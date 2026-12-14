# Contributing

## Development setup

```bash
uv sync --extra batch --extra bench --extra live --extra ocr-onnx   # enough to run the full test suite
uv run pre-commit install                                           # ruff and mypy before every commit
uv run pytest                                                       # unit and integration tests (ffmpeg is bundled)
uv run ruff check src tests && uv run ruff format src tests && uv run mypy
```

## Conventions

- **Layering**: `cli → application → domain ← adapters` (see [docs/architecture.md](docs/architecture.md)).
  New logic belongs in `domain` or `application` and reaches libraries through a port in `domain/ports.py`.
- **Prefer established libraries.** Write custom code only for logic specific to this product, such as
  context handling, sentence merging, source selection and voice-over scheduling.
- Heavy or platform-specific libraries are imported **inside functions** and declared in an extra in
  `pyproject.toml`, so each machine installs only what its profile uses.
- Errors a user can run into (a missing tool or model, an unsupported option) raise a subclass of
  `livetrans.errors.LivetransError`; the CLI prints a short message instead of a traceback.
- Tests do not need models: use the fakes in `livetrans.testing.fakes`. Tests that need external tools are
  marked `integration`.
- Code, comments, documentation and commit messages are written in English.
- Keep commits small and focused. CI must pass on both macOS and Windows.

## UI text and translations

User-facing text is written in English in the code and wrapped in `_()` (or `ngettext()` for plurals) from
`livetrans.i18n`. Insert values with `.format(name=...)`; do not use f-strings inside `_()`. The Vietnamese
catalog is `src/livetrans/i18n/locales/vi/LC_MESSAGES/livetrans.po` (standard gettext). Babel compiles it at
runtime, so there is no build step. After adding or changing UI text:

```bash
uv run pybabel extract -F babel.cfg --no-location --sort-output --project=livetrans --omit-header \
    -o src/livetrans/i18n/locales/livetrans.pot src
uv run pybabel update -i src/livetrans/i18n/locales/livetrans.pot -d src/livetrans/i18n/locales -D livetrans \
    --no-fuzzy-matching --width 110
# then fill in the empty msgstr entries in livetrans.po
```

`test_every_ui_string_has_a_vietnamese_translation_with_the_same_placeholders` reports any untranslated text.
Technical log lines, command help and benchmark reports stay in English and are not translated.

## Packaging

Installers are built with PyInstaller, plus Inno Setup on Windows:

```bash
uv run python packaging/build.py    # run on the target platform
```

The script fetches a pinned llama.cpp release (`LLAMA_CPP_BUILD`), installs the app with the platform's
extras into `build/venv` (the development environment is left untouched), freezes it, and writes
`dist/livetrans-<version>-macos-arm64.dmg` or `dist/livetrans-<version>-windows-x64-setup.exe`. For Windows,
follow [docs/build-windows.md](docs/build-windows.md), which also covers verification.

The **Package** workflow builds both installers on GitHub Actions. It runs only by hand (Actions tab →
Package → Run workflow) and keeps the installers as workflow artifacts. Releases are made by hand: create a
draft release, upload installers that were checked on the target machine, then publish it. Publishing creates
the version tag, which does not start any build. To add the workflow's installers to an existing release,
run it with that release's tag; files already on the release are left unchanged.

Code that starts the app again (live mode runs in a child process) must use
`livetrans.config.runtime.self_command()`, since a packaged build has no `python -m livetrans`.
