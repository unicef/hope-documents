import json
import logging
import re

from PIL import Image
from constance import config

from hope_documents.archive.region import BoundingBox
from hope_documents.extractors import AttributeSpec
from hope_documents.llm.backends import LLMBackend
from hope_documents.llm.prompt import PromptBuilder

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"```(?:json)?\n?(.*?)```", re.DOTALL)


class LLMAttributeExtractor:
    def __init__(self, backend: LLMBackend) -> None:
        self.backend = backend
        self._cache: dict[tuple[int, tuple[str, ...]], dict[str, str]] = {}

    def extract_all_attributes(
        self,
        image: Image.Image,
        attributes: list[AttributeSpec],
    ) -> dict[str, str]:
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
    ) -> str:
        img_id = id(image)
        for (cached_img_id, attr_names), values in self._cache.items():
            if cached_img_id == img_id and attribute_name in attr_names:
                return values.get(attribute_name, "")
        # Cache miss — only reached via _generic_fallback (no document version matched)
        result = self._do_batch_call(image, [AttributeSpec(name=attribute_name, region=region)])
        self._cache[(img_id, (attribute_name,))] = result
        return result.get(attribute_name, "")

    def _do_batch_call(
        self,
        image: Image.Image,
        attributes: list[AttributeSpec],
    ) -> dict[str, str]:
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
            return dict.fromkeys(attr_names, "")

        stripped = _FENCE_RE.sub(r"\1", raw).strip()

        try:
            parsed = json.loads(stripped)
            if not isinstance(parsed, dict):
                raise ValueError("Expected a JSON object")
        except (json.JSONDecodeError, ValueError):
            logger.warning("LLM returned non-JSON for attributes %s: %r", attr_names, stripped)
            return dict.fromkeys(attr_names, "")

        result: dict[str, str] = {}
        for name in attr_names:
            field_data = parsed.get(name, {})
            if not isinstance(field_data, dict):
                result[name] = ""
                continue
            if field_data.get("confidence", 0) < threshold:
                result[name] = ""
                continue
            value = field_data.get("value")
            result[name] = str(value).strip() if value is not None else ""
        return result
