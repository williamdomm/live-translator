"""OCR for on-screen subtitles: Apple Vision (via ocrmac) on macOS, RapidOCR (PaddleOCR models on
ONNX Runtime) elsewhere. Both return the lines top to bottom joined with spaces."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt

from livetrans.domain.types import Lang
from livetrans.errors import UnsupportedError

_VISION_LANG = {Lang.EN: "en-US", Lang.VI: "vi-VT", Lang.JA: "ja-JP", Lang.ZH: "zh-Hans"}


class AppleVisionOcr:
    def __init__(self, lang: Lang | None = None) -> None:
        from ocrmac import ocrmac

        self._ocrmac = ocrmac
        self._prefs = [_VISION_LANG[lang]] if lang else None

    def read(self, image_rgb: npt.NDArray[np.uint8]) -> str:
        from PIL import Image

        results = self._ocrmac.OCR(
            Image.fromarray(image_rgb), recognition_level="accurate", language_preference=self._prefs
        ).recognize()
        # Vision boxes are (x, y, w, h) normalised with the origin at the bottom-left
        rows = sorted(results, key=lambda r: -r[2][1])
        return " ".join(text.strip() for text, conf, _ in rows if conf >= 0.3 and text.strip())


class RapidOcr:
    def __init__(self) -> None:
        from rapidocr import RapidOCR

        self._engine = RapidOCR()

    def read(self, image_rgb: npt.NDArray[np.uint8]) -> str:
        out: Any = self._engine(image_rgb[:, :, ::-1])  # RapidOCR expects BGR like OpenCV
        if out is None or out.txts is None:
            return ""
        rows = sorted(
            zip(out.boxes, out.txts, out.scores, strict=True), key=lambda r: float(np.min(r[0][:, 1]))
        )
        return " ".join(t.strip() for _, t, s in rows if s >= 0.5 and t.strip())


def create(name: str, lang: Lang | None = None) -> Any:
    if name == "apple-vision":
        return AppleVisionOcr(lang)
    if name == "rapidocr":
        return RapidOcr()
    raise UnsupportedError(f"unknown OCR engine {name!r}")
