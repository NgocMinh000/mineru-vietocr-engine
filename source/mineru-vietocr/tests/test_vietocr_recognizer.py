from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pytest
from PIL import Image

from mineru.model.ocr.vietocr_recognizer import VietOCRRecognizer, _to_pil_rgb
from mineru.utils.ocr_language import validate_public_ocr_lang


class FakePredictor:
    def __init__(self, outputs: Sequence[tuple[str, float | None]]) -> None:
        self.outputs = iter(outputs)
        self.batch_sizes: list[int] = []

    def predict_batch(
        self, images: Sequence[Image.Image], return_prob: bool = False
    ) -> tuple[list[str], list[float | None]]:
        assert return_prob is True
        assert all(isinstance(image, Image.Image) and image.mode == "RGB" for image in images)
        self.batch_sizes.append(len(images))
        batch = [next(self.outputs) for _ in images]
        return [item[0] for item in batch], [item[1] for item in batch]

    def predict(
        self, image: Image.Image, return_prob: bool = False
    ) -> tuple[str, float | None]:
        assert return_prob is True
        assert isinstance(image, Image.Image) and image.mode == "RGB"
        return next(self.outputs)


def test_recognizer_preserves_order_batches_and_normalizes_scores() -> None:
    predictor = FakePredictor([("Tiếng Việt", 0.9), ("ĐẾN", 1.2), ("x", float("nan"))])
    recognizer = VietOCRRecognizer(predictor=predictor, batch_size=2)
    images = [np.zeros((16, 32, 3), dtype=np.uint8) for _ in range(3)]

    results, elapsed = recognizer(images)

    assert predictor.batch_sizes == [2, 1]
    assert results == [("Tiếng Việt", 0.9), ("ĐẾN", 1.0), ("x", 0.0)]
    assert elapsed >= 0


def test_image_conversion_handles_bgr_grayscale_and_invalid_shape() -> None:
    bgr = np.array([[[1, 2, 3]]], dtype=np.uint8)
    assert _to_pil_rgb(bgr).getpixel((0, 0)) == (3, 2, 1)
    assert _to_pil_rgb(np.zeros((2, 2), dtype=np.uint8)).mode == "RGB"
    with pytest.raises(ValueError, match="2 or 3 dimensions"):
        _to_pil_rgb(np.zeros((2,), dtype=np.uint8))


def test_vietnamese_is_a_public_ocr_language() -> None:
    assert validate_public_ocr_lang("vi") == "vi"


def test_beamsearch_uses_single_image_predictor_contract() -> None:
    predictor = FakePredictor([("Việt", None)])
    recognizer = VietOCRRecognizer(
        predictor=predictor,
        batch_size=4,
        beamsearch=True,
    )

    results, _ = recognizer([np.zeros((8, 16, 3), dtype=np.uint8)])

    assert results == [("Việt", 0.0)]
