from unittest.mock import MagicMock, patch

import pytest
from PIL import Image as PILImage
from django.core.exceptions import ImproperlyConfigured
from factories.analysis import AnalysisJobFactory
from factories.documents import DocumentAttributeFactory

from hope_documents.archive.region import BoundingBox
from hope_documents.extractors import ChainedAttributeExtractor, ExtractionResult, OCRAttributeExtractor
from hope_documents.llm.extractor import LLMAttributeExtractor
from hope_documents.tasks import _build_extractor, _match_documents, process_analysis_job


def _small_image() -> PILImage.Image:
    return PILImage.new("RGB", (200, 100), color="white")


@pytest.mark.django_db
def test_match_documents_accepts_preprocessed_image():
    """_match_documents uses the image it receives; pre-processing is the caller's responsibility."""
    da = DocumentAttributeFactory.create()

    extractor = MagicMock()
    captured_images = []

    def fake_extract_all(image, specs):
        captured_images.append(image)
        return {spec.name: ExtractionResult("value", 1.0) for spec in specs}

    extractor.extract_all_attributes.side_effect = fake_extract_all

    pre_processed = _small_image()
    with patch("hope_documents.tasks.detect_and_normalise") as mock_preprocess:
        _match_documents(extractor, pre_processed, [da.document], "default")

    mock_preprocess.assert_not_called()
    assert captured_images[0] is pre_processed


@pytest.mark.django_db
def test_match_documents_scales_region_by_reference_dims():
    """When Document has reference dims, region coords are scaled by processed/reference ratio."""
    bb = BoundingBox.from_rect(10, 20, 100, 50)
    da = DocumentAttributeFactory.create(region=bb)
    da.document.reference_width = 100
    da.document.reference_height = 100
    da.document.save(update_fields=["reference_width", "reference_height"])

    captured_specs = []
    extractor = MagicMock()

    def fake_extract_all(image, specs):
        captured_specs.extend(specs)
        return {spec.name: ExtractionResult("value", 1.0) for spec in specs}

    extractor.extract_all_attributes.side_effect = fake_extract_all

    # processed image is 200x300 — scale factors: 200/100=2.0, 300/100=3.0
    processed = PILImage.new("RGB", (200, 300), color="white")

    _match_documents(extractor, processed, [da.document], "default")

    assert len(captured_specs) == 1
    region = captured_specs[0].region
    assert region is not None
    assert region.top_left.x == pytest.approx(20.0)  # 10 * 2.0
    assert region.top_left.y == pytest.approx(60.0)  # 20 * 3.0


@pytest.mark.django_db
def test_match_documents_no_reference_dims_uses_original_region():
    """When Document has no reference dims, the region is used as-is (scale factor 1.0)."""
    bb = BoundingBox.from_rect(10, 20, 100, 50)
    da = DocumentAttributeFactory.create(region=bb)
    # reference_width/height are None by default

    captured_specs = []
    extractor = MagicMock()

    def fake_extract_all(image, specs):
        captured_specs.extend(specs)
        return {spec.name: ExtractionResult("value", 1.0) for spec in specs}

    extractor.extract_all_attributes.side_effect = fake_extract_all

    processed = PILImage.new("RGB", (400, 300), color="white")
    _match_documents(extractor, processed, [da.document], "default")

    assert len(captured_specs) == 1
    # No scaling — region should equal original
    assert captured_specs[0].region == bb


@pytest.mark.django_db
def test_process_analysis_job_preprocesses_before_fallback():
    """detect_and_normalise is called even when no documents are configured (fallback path)."""
    job = AnalysisJobFactory.create()
    # No Document configured for this job's type/country → documents=[] → fallback path

    processed = PILImage.new("RGB", (200, 100), color="white")
    mock_extractor = MagicMock()
    mock_extractor.extract_all_attributes.return_value = {}

    with (
        patch("hope_documents.tasks.detect_and_normalise", return_value=processed) as mock_preprocess,
        patch("hope_documents.tasks.OCRAttributeExtractor", return_value=mock_extractor),
    ):
        process_analysis_job(str(job.pk))

    mock_preprocess.assert_called_once()


def test_build_extractor_ocr_only(settings):
    settings.EXTRACTOR_CHAIN = ["ocr"]
    settings.LLM_BACKEND = None
    result = _build_extractor(MagicMock())
    assert isinstance(result, OCRAttributeExtractor)


def test_build_extractor_chain(settings):
    settings.EXTRACTOR_CHAIN = ["ocr", "llm"]
    settings.LLM_BACKEND = {
        "provider": "hope_documents.llm.backends.OllamaBackend",
        "host": "http://localhost:11434",
        "model": "llama3.2-vision",
    }
    result = _build_extractor(MagicMock())
    assert isinstance(result, ChainedAttributeExtractor)


def test_build_extractor_llm_only(settings):
    settings.EXTRACTOR_CHAIN = ["llm"]
    settings.LLM_BACKEND = {
        "provider": "hope_documents.llm.backends.OllamaBackend",
        "host": "http://localhost:11434",
        "model": "llama3.2-vision",
    }
    result = _build_extractor(MagicMock())
    assert isinstance(result, LLMAttributeExtractor)


def test_build_extractor_llm_no_backend_raises(settings):
    settings.EXTRACTOR_CHAIN = ["llm"]
    settings.LLM_BACKEND = None
    with pytest.raises(ImproperlyConfigured):
        _build_extractor(MagicMock())


def test_build_extractor_empty_chain_raises(settings):
    settings.EXTRACTOR_CHAIN = [""]
    settings.LLM_BACKEND = None
    with pytest.raises(ImproperlyConfigured):
        _build_extractor(MagicMock())


# ---------------------------------------------------------------------------
# _match_documents: single batch call, no per-attribute extract_attribute
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_match_documents_calls_extract_all_attributes_not_extract_attribute():
    """_match_documents calls extract_all_attributes once and never calls extract_attribute."""
    da = DocumentAttributeFactory.create()

    extractor = MagicMock(spec=LLMAttributeExtractor)
    extractor.extract_all_attributes.return_value = {da.attribute.name: ExtractionResult("value", 1.0)}

    img = _small_image()
    _match_documents(extractor, img, [da.document], "default")

    extractor.extract_all_attributes.assert_called_once()
    extractor.extract_attribute.assert_not_called()


@pytest.mark.django_db
def test_match_documents_passes_attribute_spec_with_description():
    """_match_documents builds AttributeSpec with description from the Attribute model."""
    da = DocumentAttributeFactory.create(attribute__description="Family name or surname")

    extractor = MagicMock(spec=LLMAttributeExtractor)
    extractor.extract_all_attributes.return_value = {}

    _match_documents(extractor, _small_image(), [da.document], "default")

    specs = extractor.extract_all_attributes.call_args[0][1]
    assert len(specs) == 1
    assert specs[0].name == da.attribute.name
    assert specs[0].description == "Family name or surname"
