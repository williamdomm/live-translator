"""Shot/scene boundaries with PySceneDetect (optional `scenes` extra), used by batch mode to reset the
short-term translation context exactly where the film cuts to another scene."""

from __future__ import annotations

from pathlib import Path


def scene_starts(video: Path, threshold: float = 27.0, min_scene_s: float = 2.0) -> list[float]:
    from scenedetect import ContentDetector, detect

    scenes = detect(str(video), ContentDetector(threshold=threshold), show_progress=False)
    return [
        start.get_seconds()
        for start, end in scenes
        if start.get_seconds() > 0 and (end - start).get_seconds() >= min_scene_s
    ]
