import pytest

from hope_documents.archive.region import BoundingBox
from hope_documents.llm.prompt import PromptBuilder


def test_build_contains_all_sections():
    bb = BoundingBox.from_rect(10, 10, 20, 20)
    prompt = (
        PromptBuilder()
        .with_role()
        .with_field_hint("first_name")
        .with_rules()
        .with_output_format()
        .with_region_hint(bb, (200, 200))
        .build()
    )
    assert "extracting a single field" in prompt
    assert "first_name" in prompt
    assert "confidence=0" in prompt
    assert '"confidence"' in prompt
    assert "area of the document" in prompt


def test_build_raises_if_no_sections():
    with pytest.raises(ValueError, match="No sections"):
        PromptBuilder().build()


def test_region_hint_upper_left():
    bb = BoundingBox.from_rect(10, 10, 20, 20)  # centre ~(20,20), image 200x200 → upper-left
    prompt = PromptBuilder().with_role().with_region_hint(bb, (200, 200)).build()
    assert "upper" in prompt
    assert "left" in prompt


def test_region_hint_lower_right():
    bb = BoundingBox.from_rect(150, 150, 30, 30)  # centre ~(165,165), image 200x200 → lower-right
    prompt = PromptBuilder().with_role().with_region_hint(bb, (200, 200)).build()
    assert "lower" in prompt
    assert "right" in prompt


def test_region_hint_zero_area_skipped():
    bb = BoundingBox.from_rect(50, 50, 0, 0)  # zero area
    prompt = PromptBuilder().with_role().with_region_hint(bb, (200, 200)).build()
    assert "area of the document" not in prompt


# ---------------------------------------------------------------------------
# Batch prompt methods
# ---------------------------------------------------------------------------


def test_batch_role():
    prompt = PromptBuilder().with_batch_role().build()
    assert "extracting field values" in prompt


def test_batch_fields_no_regions():
    attrs = [("first_name", None), ("last_name", None)]
    prompt = PromptBuilder().with_batch_role().with_batch_fields(attrs, (200, 200)).build()
    assert "first_name" in prompt
    assert "last_name" in prompt
    # No region hints should appear for None regions
    assert "upper" not in prompt
    assert "lower" not in prompt


def test_batch_fields_with_region_hint():
    bb = BoundingBox.from_rect(10, 10, 20, 20)  # upper-left
    attrs = [("first_name", bb)]
    prompt = PromptBuilder().with_batch_role().with_batch_fields(attrs, (200, 200)).build()
    assert "first_name" in prompt
    assert "upper-left" in prompt


def test_batch_fields_zero_area_region_no_hint():
    bb = BoundingBox.from_rect(50, 50, 0, 0)  # zero area
    attrs = [("doc_num", bb)]
    prompt = PromptBuilder().with_batch_role().with_batch_fields(attrs, (200, 200)).build()
    assert "doc_num" in prompt
    assert "upper" not in prompt
    assert "lower" not in prompt


def test_batch_rules():
    prompt = PromptBuilder().with_batch_role().with_batch_rules().build()
    assert "not visible or unreadable" in prompt
    assert "hallucinate" in prompt


def test_batch_output_format_contains_all_fields():
    attrs = ["first_name", "last_name", "document_number"]
    prompt = PromptBuilder().with_batch_role().with_batch_output_format(attrs).build()
    for name in attrs:
        assert f'"{name}"' in prompt
    assert "confidence" in prompt
    assert "value" in prompt


def test_batch_full_chain():
    bb = BoundingBox.from_rect(10, 10, 20, 20)
    attrs = [("first_name", bb), ("last_name", None)]
    prompt = (
        PromptBuilder()
        .with_batch_role()
        .with_batch_fields(attrs, (200, 200))
        .with_batch_rules()
        .with_batch_output_format([name for name, _ in attrs])
        .build()
    )
    assert "first_name" in prompt
    assert "last_name" in prompt
    assert "confidence" in prompt
    assert "hallucinate" in prompt
