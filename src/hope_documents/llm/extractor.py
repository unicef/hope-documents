import json
import logging
import re

from PIL import Image
from constance import config

from hope_documents.archive.region import BoundingBox
from hope_documents.extractors import AttributeSpec, ExtractionResult
from hope_documents.llm.backends import LLMBackend
from hope_documents.llm.prompt import PromptBuilder

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"```(?:json)?\n?(.*?)```", re.DOTALL)


class LLMAttributeExtractor:
    def __init__(self, backend: LLMBackend) -> None:
        self.backend = backend
        self._cache: dict[tuple[int, tuple[str, ...]], dict[str, ExtractionResult]] = {}

    @property
    def confidence_threshold(self) -> float:
        return config.LLM_CONFIDENCE_THRESHOLD

    def extract_all_attributes(
        self,
        image: Image.Image,
        attributes: list[AttributeSpec],
    ) -> dict[str, ExtractionResult]:
        cache_key = (id(image), tuple(spec.name for spec in attributes))
        if cache_key in self._cache:
            return self._cache[cache_key]
        result = self._do_batch_call(image, attributes)
        self._cache[cache_key] = result
        return result

    def extract_attribute(
        self,
        image: Image.Image,
        attribute_name: str,
        region: BoundingBox | None,
    ) -> ExtractionResult:
        img_id = id(image)
        for (cached_img_id, attr_names), values in self._cache.items():
            if cached_img_id == img_id and attribute_name in attr_names:
                return values.get(attribute_name, ExtractionResult(value="", confidence=0.0))
        # Cache miss — reached via ChainedAttributeExtractor.extract_attribute (admin test-regions path)
        result = self._do_batch_call(image, [AttributeSpec(name=attribute_name, region=region)])
        self._cache[(img_id, (attribute_name,))] = result
        return result.get(attribute_name, ExtractionResult(value="", confidence=0.0))

    def _do_batch_call(
        self,
        image: Image.Image,
        attributes: list[AttributeSpec],
    ) -> dict[str, ExtractionResult]:
        attr_names = [spec.name for spec in attributes]
        builder = (
            PromptBuilder()
            .with_batch_role()
            .with_scope()
            .with_batch_fields(attributes, image.size)
            .with_batch_rules()
            .with_batch_output_format(attr_names)
        )
        prompt = builder.build()
        threshold = config.LLM_CONFIDENCE_THRESHOLD

        try:
            raw = self.backend.complete(prompt, image)
        except Exception:  # noqa: BLE001
            logger.warning("LLM backend failed for attributes %s", attr_names, exc_info=True)
            return {name: ExtractionResult(value="", confidence=0.0) for name in attr_names}

        stripped = _FENCE_RE.sub(r"\1", raw).strip()

        try:
            parsed = json.loads(stripped)
            if not isinstance(parsed, dict):
                raise ValueError("Expected a JSON object")
        except (json.JSONDecodeError, ValueError):
            logger.warning("LLM returned non-JSON for attributes %s: %r", attr_names, stripped)
            return {name: ExtractionResult(value="", confidence=0.0) for name in attr_names}

        result: dict[str, ExtractionResult] = {}
        for name in attr_names:
            field_data = parsed.get(name, {})
            if not isinstance(field_data, dict):
                result[name] = ExtractionResult(value="", confidence=0.0)
                continue
            field_confidence = field_data.get("confidence", 0)
            if field_confidence < threshold:
                # Keep internal silencing for solo-LLM usage; confidence preserved for chain inspection
                result[name] = ExtractionResult(value="", confidence=field_confidence)
                continue
            value = field_data.get("value")
            result[name] = ExtractionResult(
                value=str(value).strip() if value is not None else "",
                confidence=field_confidence,
            )
        return result
