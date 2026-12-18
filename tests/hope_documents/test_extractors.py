from unittest.mock import MagicMock

import pytest
from PIL import Image as PILImage

from hope_documents.extractors import (
    AllAttributeExtractor,
    AttributeExtractor,
    AttributeSpec,
    ChainedAttributeExtractor,
    ExtractionResult,
    OCRAttributeExtractor,
)


def _image() -> PILImage.Image:
    return PILImage.new("RGB", (10, 10))


def _extractor(value: str = "", confidence: float = 1.0) -> MagicMock:
    m = MagicMock()
    m.extract_attribute.return_value = ExtractionResult(value=value, confidence=confidence)
    m.extract_all_attributes.return_value = {}
    m.confidence_threshold = 0.5
    return m


def test_chain_returns_first_high_confidence():
    a, b = _extractor("ALICE", 1.0), _extractor("BOB", 1.0)
    chain = ChainedAttributeExtractor([a, b])
    result = chain.extract_attribute(_image(), "first_name", None)
    assert result.value == "ALICE"
    b.extract_attribute.assert_not_called()


def test_chain_falls_back_on_empty():
    a, b = _extractor("", 0.0), _extractor("FALLBACK", 1.0)
    chain = ChainedAttributeExtractor([a, b])
    result = chain.extract_attribute(_image(), "first_name", None)
    assert result.value == "FALLBACK"


def test_chain_returns_empty_when_all_fail():
    chain = ChainedAttributeExtractor([_extractor("", 0.0), _extractor("", 0.0)])
    result = chain.extract_attribute(_image(), "first_name", None)
    assert result.value == ""


def test_attribute_spec_defaults():
    spec = AttributeSpec(name="first_name")
    assert spec.region is None
    assert spec.description == ""


def test_attribute_spec_name_required():
    AttributeSpec(name="x")  # must not raise
    with pytest.raises(TypeError):
        AttributeSpec()  # type: ignore[call-arg]


def test_chain_satisfies_protocol():
    chain = ChainedAttributeExtractor([_extractor("x")])
    assert isinstance(chain, AttributeExtractor)


# --- ExtractionResult ---


def test_extraction_result_has_value_and_confidence():
    r = ExtractionResult(value="SMITH", confidence=0.9)
    assert r.value == "SMITH"
    assert r.confidence == 0.9


def test_extraction_result_empty_sentinel():
    r = ExtractionResult(value="", confidence=0.0)
    assert not r.value


# --- OCRAttributeExtractor ---


def _mock_processor(region_text: str, region_conf: float, label_text: str = "", label_match=None):
    proc = MagicMock()
    proc.reader.extract_with_confidence.return_value = (region_text, region_conf)
    proc.find_single.return_value = (label_text, label_match)
    return proc


def test_ocr_extractor_region_crop_returns_extraction_result():
    proc = _mock_processor(region_text="SMITH", region_conf=0.9)
    extractor = OCRAttributeExtractor(proc)
    from hope_documents.archive.region import BoundingBox

    region = BoundingBox.from_rect(0, 0, 5, 5)
    result = extractor.extract_attribute(_image(), "last_name", region)
    assert result.value == "SMITH"
    assert abs(result.confidence - 0.9) < 0.001


def test_ocr_extractor_no_region_uses_label_match():
    from hope_documents.ocr.diff.common import Match

    match = Match(text="last name", distance=0)
    proc = _mock_processor(region_text="", region_conf=0.0, label_text="last name SMITH", label_match=match)
    extractor = OCRAttributeExtractor(proc)
    result = extractor.extract_attribute(_image(), "last_name", None)
    assert result.value == "SMITH"
    assert result.confidence > 0.0  # heuristic score based on distance=0


def test_ocr_extractor_never_gates_own_output():
    """OCR returns low-confidence values without silencing them."""
    proc = _mock_processor(region_text="garbled", region_conf=0.1)
    extractor = OCRAttributeExtractor(proc)
    from hope_documents.archive.region import BoundingBox

    region = BoundingBox.from_rect(0, 0, 5, 5)
    result = extractor.extract_attribute(_image(), "field", region)
    assert result.value == "garbled"  # kept regardless of low confidence
    assert result.confidence < 0.5


def test_ocr_extractor_extract_all_attributes_loops_per_spec():
    proc = _mock_processor(region_text="ALICE", region_conf=0.8)
    extractor = OCRAttributeExtractor(proc)
    from hope_documents.archive.region import BoundingBox

    region = BoundingBox.from_rect(0, 0, 5, 5)
    specs = [AttributeSpec(name="first_name", region=region), AttributeSpec(name="last_name", region=region)]
    results = extractor.extract_all_attributes(_image(), specs)
    assert set(results.keys()) == {"first_name", "last_name"}
    assert all(r.value == "ALICE" for r in results.values())


def test_ocr_extractor_satisfies_all_attribute_extractor():
    proc = MagicMock()
    extractor = OCRAttributeExtractor(proc)
    assert isinstance(extractor, AllAttributeExtractor)


def test_all_attribute_extractor_satisfies_attribute_extractor():
    """AllAttributeExtractor extends AttributeExtractor — anything satisfying all-attrs also satisfies single-attr."""
    proc = MagicMock()
    extractor = OCRAttributeExtractor(proc)
    assert isinstance(extractor, AllAttributeExtractor)
    assert isinstance(extractor, AttributeExtractor)


# --- ChainedAttributeExtractor cascade ---


def test_chain_low_conf_falls_back_to_next_extractor():
    a = _extractor("SHAKY", 0.2)  # below threshold 0.5
    b = _extractor("GOOD", 0.9)
    chain = ChainedAttributeExtractor([a, b])
    result = chain.extract_attribute(_image(), "field", None)
    assert result.value == "GOOD"


def test_chain_low_conf_first_kept_when_second_fails():
    a = _extractor("SHAKY", 0.2)
    b = _extractor("", 0.0)
    chain = ChainedAttributeExtractor([a, b])
    result = chain.extract_attribute(_image(), "field", None)
    assert result.value == "SHAKY"  # best-available fallback


def test_chain_extract_all_attributes_accepts_high_conf():
    a = _extractor("ALICE", 1.0)
    b = _extractor("OTHER", 1.0)
    spec = AttributeSpec(name="first_name")
    a.extract_all_attributes.return_value = {"first_name": ExtractionResult("ALICE", 1.0)}
    b.extract_all_attributes.return_value = {"first_name": ExtractionResult("OTHER", 1.0)}
    chain = ChainedAttributeExtractor([a, b])
    results = chain.extract_all_attributes(_image(), [spec])
    assert results["first_name"].value == "ALICE"
    b.extract_all_attributes.assert_not_called()


def test_chain_extract_all_attributes_low_conf_falls_back():
    a = _extractor("SHAKY", 0.2)
    b = _extractor("GOOD", 0.9)
    spec = AttributeSpec(name="field")
    a.extract_all_attributes.return_value = {"field": ExtractionResult("SHAKY", 0.2)}
    b.extract_all_attributes.return_value = {"field": ExtractionResult("GOOD", 0.9)}
    chain = ChainedAttributeExtractor([a, b])
    results = chain.extract_all_attributes(_image(), [spec])
    assert results["field"].value == "GOOD"


def test_chain_extract_all_attributes_keeps_fallback_when_second_also_fails():
    a = _extractor("SHAKY", 0.2)
    b = _extractor("", 0.0)
    spec = AttributeSpec(name="field")
    a.extract_all_attributes.return_value = {"field": ExtractionResult("SHAKY", 0.2)}
    b.extract_all_attributes.return_value = {"field": ExtractionResult("", 0.0)}
    chain = ChainedAttributeExtractor([a, b])
    results = chain.extract_all_attributes(_image(), [spec])
    assert results["field"].value == "SHAKY"  # best-available fallback


def test_chain_extract_all_attributes_both_fail_returns_empty():
    a = _extractor("", 0.0)
    b = _extractor("", 0.0)
    spec = AttributeSpec(name="field")
    a.extract_all_attributes.return_value = {"field": ExtractionResult("", 0.0)}
    b.extract_all_attributes.return_value = {"field": ExtractionResult("", 0.0)}
    chain = ChainedAttributeExtractor([a, b])
    results = chain.extract_all_attributes(_image(), [spec])
    assert results["field"].value == ""


def test_chain_extract_all_attributes_second_extractor_only_receives_unaccepted_attrs():
    """An attr accepted by extractor 1 must NOT appear in extractor 2's call."""
    spec_a = AttributeSpec(name="accepted")
    spec_b = AttributeSpec(name="needs_llm")
    a = _extractor()
    b = _extractor()
    a.extract_all_attributes.return_value = {
        "accepted": ExtractionResult("HIGH", 1.0),
        "needs_llm": ExtractionResult("", 0.0),
    }
    b.extract_all_attributes.return_value = {"needs_llm": ExtractionResult("LLM_VALUE", 0.9)}
    chain = ChainedAttributeExtractor([a, b])
    results = chain.extract_all_attributes(_image(), [spec_a, spec_b])
    assert results["accepted"].value == "HIGH"
    assert results["needs_llm"].value == "LLM_VALUE"
    # Extractor 2 must only have been called with the unaccepted spec
    b_call_specs = b.extract_all_attributes.call_args[0][1]
    assert len(b_call_specs) == 1
    assert b_call_specs[0].name == "needs_llm"
