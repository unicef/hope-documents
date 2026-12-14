from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from PIL import Image

from hope_documents.archive.region import BoundingBox
from hope_documents.exceptions import ExtractionError, InvalidImageError
from hope_documents.ocr.engine import Processor


@dataclass
class AttributeSpec:
    name: str
    region: BoundingBox | None = None
    description: str = ""


@runtime_checkable
class AttributeExtractor(Protocol):
    def extract_attribute(
        self,
        image: Image.Image,
        attribute_name: str,
        region: BoundingBox | None,
    ) -> str: ...  # pragma: no cover


@runtime_checkable
class BatchAttributeExtractor(Protocol):
    def extract_all_attributes(
        self,
        image: Image.Image,
        attributes: list[AttributeSpec],
    ) -> dict[str, str]: ...  # pragma: no cover


class OCRAttributeExtractor:
    """Extracts attribute values using OCR.

    Regions are treated as hints: the crop is tried first, but if it returns
    nothing (misaligned box, low-res crop) the extractor falls back to a
    full-image fuzzy search. This fallback pattern is intentional — the same
    interface will be used by future LLM-based extractors.
    """

    def __init__(self, processor: Processor) -> None:
        self.processor = processor

    def extract_attribute(
        self,
        image: Image.Image,
        attribute_name: str,
        region: BoundingBox | None,
    ) -> str:
        if region:
            try:
                cropped = image.crop(
                    (
                        int(region.top_left.x),
                        int(region.top_left.y),
                        int(region.bottom_right.x),
                        int(region.bottom_right.y),
                    )
                )
                value = self.processor.reader.extract(cropped, psm=6).strip()
            except (ExtractionError, InvalidImageError, OSError, ValueError):
                value = ""
            if value:
                return value
        text, match = self.processor.find_single(image, attribute_name)
        if not match:
            return ""
        label_pos = text.find(match.text)
        if label_pos == -1:
            return ""
        after = text[label_pos + len(match.text) :].lstrip(" :\t")
        lines = [ln.strip() for ln in after.split("\n") if ln.strip()]
        return lines[0] if lines else ""


class ChainedAttributeExtractor:
    """Runs a list of AttributeExtractors in order; returns the first non-empty result."""

    def __init__(self, extractors: list[AttributeExtractor]) -> None:
        self.extractors = extractors

    def extract_attribute(
        self,
        image: Image.Image,
        attribute_name: str,
        region: BoundingBox | None,
    ) -> str:
        for extractor in self.extractors:
            value = extractor.extract_attribute(image, attribute_name, region)
            if value:
                return value
        return ""
