import itertools
from pathlib import Path
from subprocess import TimeoutExpired
from unittest import mock
from unittest.mock import Mock

import pytest
from PIL import Image
from pytesseract import TesseractError

from hope_documents.exceptions import ExtractionError
from hope_documents.ocr.loaders import (
    BWLoader,
    CV2Loader,
    EnhancedLoader,
    ImprovedLoader,
    Loader,
    PILLoader,
    SmartLoader,
)
from hope_documents.ocr.reader import Reader, TSConfig

images_dir = Path(__file__).parent.parent / "images"

valid_images = [p for p in images_dir.rglob("_valid/*") if not p.is_dir() and not p.name.startswith("_")]
invalid_images = [p for p in images_dir.rglob("_invalid/*") if not p.is_dir() and p.name.startswith("_")]
loaders = [BWLoader, CV2Loader, PILLoader, SmartLoader, EnhancedLoader, ImprovedLoader]

args = list(itertools.product(valid_images, loaders))


def make_id(entry: tuple[type[Loader], Path]) -> str:
    return f"{entry[0].relative_to(images_dir)} - {entry[1].__name__}"


@pytest.fixture(params=args, ids=[make_id(p) for p in args])
def image(request) -> Image.Image:
    loader = request.param[1]()
    return loader.load(request.param[0])


@pytest.fixture
def reader(request):
    return Reader(getattr(request, "param", TSConfig()))


@pytest.mark.parametrize("reader", [TSConfig(oem=3, psm=11)], indirect=True)
def test_reader_valid(reader: Reader, image):
    text = reader.extract(image)
    assert text


def test_reader_error(reader: Reader):
    with mock.patch("pytesseract.image_to_string") as m:
        m.side_effect = TesseractError("", "")
        with pytest.raises(ExtractionError):
            reader.extract(Mock())


def test_tsconfig_build_uses_override_psm():
    cfg = TSConfig(psm=11)
    result = cfg.build(psm=6)
    assert "--psm 6" in result
    assert "--psm 11" not in result


def test_tsconfig_build_default_uses_instance_psm():
    cfg = TSConfig(psm=11)
    assert "--psm 11" in cfg.build()


def test_reader_extract_passes_psm_override():
    reader = Reader(TSConfig(psm=11))
    with mock.patch("pytesseract.image_to_string", return_value="text") as m:
        reader.extract(Mock(), psm=6)
    config_arg = m.call_args.kwargs["config"]
    assert "--psm 6" in config_arg
    assert "--psm 11" not in config_arg


# --- extract_with_confidence ---


def _make_data(texts, confs):
    """Build a pytesseract DICT-output dict."""
    return {"text": texts, "conf": confs}


def test_extract_with_confidence_returns_text_and_mean_confidence():
    reader = Reader(TSConfig())
    data = _make_data(["JOHN", "SMITH"], [80, 60])
    with mock.patch("pytesseract.image_to_data", return_value=data):
        text, conf = reader.extract_with_confidence(Mock())
    assert text == "JOHN SMITH"
    assert abs(conf - 0.70) < 0.001


def test_extract_with_confidence_ignores_rejected_and_blank_words():
    reader = Reader(TSConfig())
    # conf=-1 means rejected; blank text is noise
    data = _make_data(["GOOD", "  ", "ALSO"], [-1, 90, 95])
    with mock.patch("pytesseract.image_to_data", return_value=data):
        text, conf = reader.extract_with_confidence(Mock())
    # -1 row and blank row stripped; only ALSO (95) survives
    assert text == "ALSO"
    assert abs(conf - 0.95) < 0.001


def test_extract_with_confidence_all_rejected_returns_empty_zero():
    reader = Reader(TSConfig())
    data = _make_data(["  ", ""], [-1, -1])
    with mock.patch("pytesseract.image_to_data", return_value=data):
        text, conf = reader.extract_with_confidence(Mock())
    assert text == ""
    assert conf == 0.0


@pytest.mark.parametrize(
    "exc",
    [TesseractError("", ""), RuntimeError("fail"), TimeoutExpired(cmd="tesseract", timeout=10)],
)
def test_extract_with_confidence_propagates_errors(exc):
    reader = Reader(TSConfig())
    with mock.patch("pytesseract.image_to_data", side_effect=exc):
        with pytest.raises(ExtractionError):
            reader.extract_with_confidence(Mock())


def test_extract_with_confidence_handles_float_confs():
    reader = Reader(TSConfig())
    data = _make_data(["JOHN"], [80.5])
    with mock.patch("pytesseract.image_to_data", return_value=data):
        text, conf = reader.extract_with_confidence(Mock())
    assert text == "JOHN"
    assert abs(conf - 0.805) < 0.001
