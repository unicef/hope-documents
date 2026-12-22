from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from PIL import Image
from constance import config

from hope_documents.archive.region import BoundingBox
from hope_documents.exceptions import ExtractionError, InvalidImageError
from hope_documents.ocr.engine import Processor


@dataclass
class ExtractionResult:
    value: str
    confidence: float  # 0.0 = not found / no confidence, 1.0 = fully confident


@dataclass
class AttributeSpec:
    name: str
    region: BoundingBox | None = None
    description: str = ""


@runtime_checkable
class AttributeExtractor(Protocol):
    confidence_threshold: float

    def extract_attribute(
        self,
        image: Image.Image,
        attribute_name: str,
        region: BoundingBox | None,
    ) -> ExtractionResult: ...  # pragma: no cover


@runtime_checkable
class AllAttributeExtractor(AttributeExtractor, Protocol):
    def extract_all_attributes(
        self,
        image: Image.Image,
        attributes: list[AttributeSpec],
    ) -> dict[str, ExtractionResult]: ...  # pragma: no cover


class OCRAttributeExtractor:
    """Extracts attribute values using OCR.

    Regions are treated as hints: the crop is tried first, but if it returns
    nothing (misaligned box, low-res crop) the extractor falls back to a
    full-image fuzzy search. Confidence is always returned with every result.
    OCR never silences a value — if it finds text it returns it regardless of
    confidence, letting the chain decide what to accept. Returns
    ExtractionResult(value='', confidence=0.0) only when nothing is found.
    """

    def __init__(self, processor: Processor) -> None:
        self.processor = processor

    @property
    def confidence_threshold(self) -> float:
        return config.OCR_CONFIDENCE_THRESHOLD

    def extract_attribute(
        self,
        image: Image.Image,
        attribute_name: str,
        region: BoundingBox | None,
    ) -> ExtractionResult:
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
                value, confidence = self.processor.reader.extract_with_confidence(cropped, psm=6)
                value = value.strip()
            except (ExtractionError, InvalidImageError, OSError, ValueError):
                value, confidence = "", 0.0
            if value:
                return ExtractionResult(value=value, confidence=confidence)
        text, match = self.processor.find_single(image, attribute_name)
        if not match:
            return ExtractionResult(value="", confidence=0.0)
        label_pos = text.find(match.text)
        if label_pos == -1:
            return ExtractionResult(value="", confidence=0.0)
        after = text[label_pos + len(match.text) :].lstrip(" :\t")
        lines = [ln.strip() for ln in after.split("\n") if ln.strip()]
        value = lines[0] if lines else ""
        if not value:
            return ExtractionResult(value="", confidence=0.0)
        # Confidence heuristic: label-match quality (distance=0 → 0.8 max, distance=5 → 0.0)
        raw = max(0.0, 1.0 - (match.distance / 5))
        confidence = raw * 0.8
        return ExtractionResult(value=value, confidence=confidence)

    def extract_all_attributes(
        self,
        image: Image.Image,
        attributes: list[AttributeSpec],
    ) -> dict[str, ExtractionResult]:
        return {spec.name: self.extract_attribute(image, spec.name, spec.region) for spec in attributes}


class ChainedAttributeExtractor:
    """Runs extractors in order; returns first high-confidence result, or best available fallback."""

    def __init__(self, extractors: list[AllAttributeExtractor]) -> None:
        self.extractors = extractors

    @property
    def confidence_threshold(self) -> float:
        return 0.0

    def extract_attribute(
        self,
        image: Image.Image,
        attribute_name: str,
        region: BoundingBox | None,
    ) -> ExtractionResult:
        # Does not delegate to extract_all_attributes — preserves the LLM superset-cache scan.
        # See docs/src/architecture.md § "Extraction abstraction" for the rationale.
        fallback: ExtractionResult | None = None
        for extractor in self.extractors:
            result = extractor.extract_attribute(image, attribute_name, region)
            if result.value and result.confidence >= extractor.confidence_threshold:
                return result
            if result.value and fallback is None:
                fallback = result
        return fallback or ExtractionResult(value="", confidence=0.0)

    def extract_all_attributes(
        self,
        image: Image.Image,
        attributes: list[AttributeSpec],
    ) -> dict[str, ExtractionResult]:
        accepted: dict[str, ExtractionResult] = {}
        fallback: dict[str, ExtractionResult] = {}
        needs_improvement = list(attributes)

        for extractor in self.extractors:
            if not needs_improvement:
                break
            batch = extractor.extract_all_attributes(image, needs_improvement)
            threshold = extractor.confidence_threshold
            still_needs_improvement = []
            for spec in needs_improvement:
                result = batch.get(spec.name, ExtractionResult(value="", confidence=0.0))
                if result.value and result.confidence >= threshold:
                    accepted[spec.name] = result
                else:
                    if result.value and spec.name not in fallback:
                        fallback[spec.name] = result
                    still_needs_improvement.append(spec)
            needs_improvement = still_needs_improvement

        return {
            spec.name: accepted.get(spec.name, fallback.get(spec.name, ExtractionResult(value="", confidence=0.0)))
            for spec in attributes
        }
