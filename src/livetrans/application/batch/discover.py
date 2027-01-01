"""Find videos in files/folders and let the user pick some ("1,3-5", "all")."""

from __future__ import annotations

import re
from pathlib import Path

VIDEO_EXT = {".mkv", ".mp4", ".m4v", ".mov", ".avi", ".webm", ".wmv", ".flv", ".ts", ".m2ts", ".mpg", ".mpeg"}
SUB_EXT = (".srt", ".ass", ".ssa", ".vtt")


def natural_key(text: str) -> tuple[tuple[int, int | str], ...]:
    """Sort key that orders numbers by value and ignores case: "Episode 2" before "Episode 10"."""
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part.casefold()) for part in re.split(r"(\d+)", text)
    )


def find_videos(inputs: list[Path], recursive: bool = True, *, strict: bool = True) -> list[Path]:
    """Videos in the given files and folders, sorted naturally, without livetrans' own outputs. A path that
    does not exist stops the command line (`strict`); the desktop app passes `strict=False` and skips it (a
    file renamed or deleted while being dragged in)."""
    found: list[Path] = []
    for p in inputs:
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            found += [f for f in it if f.is_file() and f.suffix.lower() in VIDEO_EXT]
        elif p.is_file() and p.suffix.lower() in VIDEO_EXT:
            found.append(p)
        elif not p.exists() and strict:
            raise SystemExit(f"Not found: {p}")
    # macOS writes "._film.mkv" companions on USB drives and network shares: metadata, not videos
    found = [f for f in found if not f.name.startswith("._") and not is_livetrans_output(f)]
    seen, out = set(), []
    for f in sorted(found, key=lambda x: (natural_key(str(x.parent)), natural_key(x.name))):
        key = f.resolve()
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


_OUTPUT_LANGS = ("vi", "en", "ja", "zh")


def is_livetrans_output(f: Path) -> bool:
    """`movie.vi.mkv` written by batch mode (its work folder `movie.livetrans/` sits next to it)."""
    stem = Path(f.stem)
    return (
        f.suffix.lower() == ".mkv"
        and stem.suffix.lstrip(".") in _OUTPUT_LANGS
        and (f.parent / f"{stem.stem}.livetrans").is_dir()
    )


def parse_selection(spec: str, n: int) -> list[int]:
    """'all' | '1,3-5' (1-based) -> sorted 0-based indices."""
    spec = spec.strip().lower()
    if spec in ("all", "*", ""):
        return list(range(n))
    picked: set[int] = set()
    for part in re.split(r"[,\s]+", spec):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m:
            raise ValueError(f"cannot read '{part}' (use e.g. 1,3-5 or all)")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if not (1 <= a <= b <= n):
            raise ValueError(f"'{part}' is outside 1-{n}")
        picked.update(range(a - 1, b))
    return sorted(picked)


def sidecar_subtitles(video: Path) -> list[tuple[Path, str | None]]:
    """Subtitle files next to the video: movie.srt, movie.en.srt, movie.vie.srt ... -> (path, lang tag)."""
    out: list[tuple[Path, str | None]] = []
    for f in video.parent.iterdir():
        if not f.is_file() or f.suffix.lower() not in SUB_EXT:
            continue
        name, film = f.stem.casefold(), video.stem.casefold()  # Film.EN.srt belongs to film.mkv
        if name == film:
            out.append((f, None))
        elif name.startswith(film + "."):
            out.append((f, f.stem[len(video.stem) + 1 :].split(".")[-1]))
    return sorted(out)
