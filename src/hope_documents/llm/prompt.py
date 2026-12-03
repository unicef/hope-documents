from hope_documents.archive.region import BoundingBox

_IMAGE_MIDPOINT = 0.5


class PromptBuilder:
    def __init__(self) -> None:
        self._sections: list[str] = []

    def with_role(self) -> "PromptBuilder":
        self._sections.append("You are extracting a single field value from an identity document image.")
        return self

    def with_field_hint(self, attribute_name: str) -> "PromptBuilder":
        self._sections.append(f"Extract the value of the field: {attribute_name}")
        return self

    def with_rules(self) -> "PromptBuilder":
        self._sections.append(
            "Return null and confidence=0 if the field is not visible or unreadable. "
            "Do not guess or hallucinate values."
        )
        return self

    def with_output_format(self) -> "PromptBuilder":
        self._sections.append(
            "Respond ONLY with valid JSON in this exact format, no other text:\n"
            '{"value": "<extracted text>", "confidence": <0.00 to 1.00>}'
        )
        return self

    def with_region_hint(self, region: BoundingBox, image_size: tuple[int, int]) -> "PromptBuilder":
        if region.width == 0 and region.height == 0:
            return self
        cx = (region.top_left.x + region.bottom_right.x) / 2
        cy = (region.top_left.y + region.bottom_right.y) / 2
        vert = "upper" if cy / image_size[1] < _IMAGE_MIDPOINT else "lower"
        horiz = "left" if cx / image_size[0] < _IMAGE_MIDPOINT else "right"
        self._sections.append(f"The field is typically in the {vert}-{horiz} area of the document.")
        return self

    def with_batch_role(self) -> "PromptBuilder":
        self._sections.append("You are extracting field values from an identity document image.")
        return self

    def with_batch_fields(
        self,
        attributes: list[tuple[str, "BoundingBox | None"]],
        image_size: tuple[int, int],
    ) -> "PromptBuilder":
        parts = []
        for name, region in attributes:
            if region is not None and not (region.width == 0 and region.height == 0):
                cx = (region.top_left.x + region.bottom_right.x) / 2
                cy = (region.top_left.y + region.bottom_right.y) / 2
                vert = "upper" if cy / image_size[1] < _IMAGE_MIDPOINT else "lower"
                horiz = "left" if cx / image_size[0] < _IMAGE_MIDPOINT else "right"
                parts.append(f"{name} ({vert}-{horiz})")
            else:
                parts.append(name)
        self._sections.append("Extract the following fields: " + ", ".join(parts))
        return self

    def with_batch_rules(self) -> "PromptBuilder":
        self._sections.append(
            "For each field: return null if the field is not visible or unreadable. Do not guess or hallucinate values."
        )
        return self

    def with_batch_output_format(self, attribute_names: list[str]) -> "PromptBuilder":
        field_tmpl = '  "{name}": {{"value": "<text or null>", "confidence": <0.00 to 1.00>}}'
        fields = ",\n".join(field_tmpl.format(name=name) for name in attribute_names)
        self._sections.append("Respond ONLY with valid JSON in this exact format, no other text:\n{\n" + fields + "\n}")
        return self

    def build(self) -> str:
        if not self._sections:
            raise ValueError("No sections have been added to the prompt.")
        return "\n\n".join(self._sections)
