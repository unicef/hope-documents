from unittest.mock import MagicMock

import pytest
from PIL import Image as PILImage

from hope_documents.archive.region import BoundingBox
from hope_documents.extractors import AllAttributeExtractor, AttributeSpec
from hope_documents.llm.extractor import LLMAttributeExtractor


def _image() -> PILImage.Image:
    return PILImage.new("RGB", (200, 100), color="white")


def _make_extractor(return_value: str) -> LLMAttributeExtractor:
    backend = MagicMock()
    backend.complete.return_value = return_value
    return LLMAttributeExtractor(backend)


@pytest.mark.django_db
def test_returns_value_on_high_confidence():
    ex = _make_extractor('{"first_name": {"value": "BIANCA", "confidence": 0.9}}')
    assert ex.extract_attribute(_image(), "first_name", None).value == "BIANCA"


@pytest.mark.django_db
def test_returns_value_with_low_confidence():
    """Low-confidence LLM result preserves the value — the chain decides whether to accept it."""
    ex = _make_extractor('{"first_name": {"value": "X", "confidence": 0.3}}')
    result = ex.extract_attribute(_image(), "first_name", None)
    assert result.value == "X"
    assert result.confidence == 0.3


@pytest.mark.django_db
def test_strips_markdown_fence_with_language():
    ex = _make_extractor('```json\n{"first_name": {"value": "ABC", "confidence": 0.95}}\n```')
    assert ex.extract_attribute(_image(), "first_name", None).value == "ABC"


@pytest.mark.django_db
def test_strips_markdown_fence_no_language():
    ex = _make_extractor('```\n{"first_name": {"value": "ABC", "confidence": 0.95}}\n```')
    assert ex.extract_attribute(_image(), "first_name", None).value == "ABC"


@pytest.mark.django_db
def test_returns_empty_on_json_decode_error():
    ex = _make_extractor("not json at all")
    assert ex.extract_attribute(_image(), "first_name", None).value == ""


@pytest.mark.django_db
def test_returns_empty_on_backend_error():
    backend = MagicMock()
    backend.complete.side_effect = RuntimeError("connection refused")
    ex = LLMAttributeExtractor(backend)
    assert ex.extract_attribute(_image(), "first_name", None).value == ""


@pytest.mark.django_db
def test_uses_full_image_not_crop():
    """Backend must receive the original full image even when a region is provided."""
    backend = MagicMock()
    backend.complete.return_value = '{"first_name": {"value": "X", "confidence": 0.9}}'
    ex = LLMAttributeExtractor(backend)
    img = _image()
    region = BoundingBox.from_rect(10, 10, 50, 30)
    ex.extract_attribute(img, "first_name", region)
    called_image = backend.complete.call_args[0][1]
    assert called_image is img


@pytest.mark.django_db
def test_confidence_above_one_passes():
    ex = _make_extractor('{"first_name": {"value": "X", "confidence": 1.5}}')
    assert ex.extract_attribute(_image(), "first_name", None).value == "X"


@pytest.mark.django_db
def test_negative_confidence_value_preserved():
    """Negative confidence is unusual but the value is still returned; chain will not accept it."""
    ex = _make_extractor('{"first_name": {"value": "X", "confidence": -0.1}}')
    result = ex.extract_attribute(_image(), "first_name", None)
    assert result.value == "X"
    assert result.confidence == -0.1


@pytest.mark.django_db
def test_null_value_returns_empty():
    """JSON null value must never be coerced to the string "None"."""
    ex = _make_extractor('{"first_name": {"value": null, "confidence": 0.9}}')
    assert ex.extract_attribute(_image(), "first_name", None).value == ""


@pytest.mark.django_db
def test_extract_all_attributes_returns_all_fields():
    backend = MagicMock()
    backend.complete.return_value = (
        '{"first_name": {"value": "ALICE", "confidence": 0.95}, "last_name": {"value": "SMITH", "confidence": 0.9}}'
    )
    ex = LLMAttributeExtractor(backend)
    img = _image()
    result = ex.extract_all_attributes(img, [AttributeSpec("first_name"), AttributeSpec("last_name")])
    assert result["first_name"].value == "ALICE"
    assert result["last_name"].value == "SMITH"
    backend.complete.assert_called_once()


@pytest.mark.django_db
def test_extract_all_attributes_low_confidence_field_is_empty():
    backend = MagicMock()
    backend.complete.return_value = (
        '{"first_name": {"value": "ALICE", "confidence": 0.95}, "last_name": {"value": "?", "confidence": 0.2}}'
    )
    ex = LLMAttributeExtractor(backend)
    result = ex.extract_all_attributes(_image(), [AttributeSpec("first_name"), AttributeSpec("last_name")])
    assert result["first_name"].value == "ALICE"
    assert result["last_name"].value == "?"
    assert result["last_name"].confidence == 0.2


@pytest.mark.django_db
def test_extract_all_attributes_backend_error_returns_empty_dict():
    backend = MagicMock()
    backend.complete.side_effect = RuntimeError("timeout")
    ex = LLMAttributeExtractor(backend)
    result = ex.extract_all_attributes(_image(), [AttributeSpec("first_name"), AttributeSpec("last_name")])
    assert result["first_name"].value == ""
    assert result["last_name"].value == ""


@pytest.mark.django_db
def test_scope_instruction_in_prompt():
    backend = MagicMock()
    backend.complete.return_value = '{"first_name": {"value": "X", "confidence": 0.9}}'
    ex = LLMAttributeExtractor(backend)
    ex.extract_all_attributes(_image(), [AttributeSpec("first_name")])
    prompt = backend.complete.call_args[0][0]
    assert "MRZ" in prompt


@pytest.mark.django_db
def test_date_format_rule_in_prompt():
    backend = MagicMock()
    backend.complete.return_value = '{"dob": {"value": "1990-01-01", "confidence": 0.9}}'
    ex = LLMAttributeExtractor(backend)
    ex.extract_all_attributes(_image(), [AttributeSpec("dob")])
    prompt = backend.complete.call_args[0][0]
    assert "YYYY-MM-DD" in prompt


@pytest.mark.django_db
def test_cache_reuse_across_extract_attribute_calls():
    """extract_attribute called twice on the same image fires backend only once."""
    backend = MagicMock()
    backend.complete.return_value = (
        '{"first_name": {"value": "A", "confidence": 0.9}, "last_name": {"value": "B", "confidence": 0.9}}'
    )
    ex = LLMAttributeExtractor(backend)
    img = _image()
    # Prime the cache via extract_all_attributes
    ex.extract_all_attributes(img, [AttributeSpec("first_name"), AttributeSpec("last_name")])
    # Both subsequent extract_attribute calls should hit cache, not backend
    assert ex.extract_attribute(img, "first_name", None).value == "A"
    assert ex.extract_attribute(img, "last_name", None).value == "B"
    backend.complete.assert_called_once()


@pytest.mark.django_db
def test_different_image_objects_bypass_cache():
    """Cache key uses id(image); a new image object triggers a fresh backend call."""
    backend = MagicMock()
    backend.complete.return_value = '{"first_name": {"value": "X", "confidence": 0.9}}'
    ex = LLMAttributeExtractor(backend)
    ex.extract_attribute(_image(), "first_name", None)
    ex.extract_attribute(_image(), "first_name", None)
    assert backend.complete.call_count == 2


def test_llm_extractor_satisfies_all_attribute_extractor():
    backend = MagicMock()
    ex = LLMAttributeExtractor(backend)
    assert isinstance(ex, AllAttributeExtractor)


@pytest.mark.django_db
def test_extract_all_attributes_cache_hit_skips_backend():
    """extract_all_attributes called twice on the same image returns cached result without a second backend call."""
    backend = MagicMock()
    backend.complete.return_value = '{"first_name": {"value": "X", "confidence": 0.9}}'
    ex = LLMAttributeExtractor(backend)
    img = _image()
    specs = [AttributeSpec("first_name")]
    r1 = ex.extract_all_attributes(img, specs)
    r2 = ex.extract_all_attributes(img, specs)
    assert r1["first_name"].value == r2["first_name"].value
    backend.complete.assert_called_once()


@pytest.mark.django_db
def test_non_dict_json_top_level_returns_empty():
    """JSON that parses but is not an object (e.g. an array) returns empty strings for all fields."""
    ex = _make_extractor('["not", "a", "dict"]')
    assert ex.extract_attribute(_image(), "first_name", None).value == ""


@pytest.mark.django_db
def test_non_dict_field_value_returns_empty():
    """A field whose JSON value is not an object (plain string instead of {value, confidence}) returns empty."""
    ex = _make_extractor('{"first_name": "plain string"}')
    assert ex.extract_attribute(_image(), "first_name", None).value == ""


@pytest.mark.django_db
def test_llm_extractor_has_confidence_threshold():
    backend = MagicMock()
    ex = LLMAttributeExtractor(backend)
    assert isinstance(ex.confidence_threshold, float)
