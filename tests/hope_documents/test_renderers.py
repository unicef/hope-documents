from hope_documents.renderers import UnicodeJSONRenderer


def test_unicode_json_renderer_preserves_cyrillic():
    renderer = UnicodeJSONRenderer()
    result = renderer.render({"name": "МИХАЙЛОВА"})
    assert "МИХАЙЛОВА" in result.decode()


def test_unicode_json_renderer_does_not_unicode_escape():
    renderer = UnicodeJSONRenderer()
    result = renderer.render({"name": "МИХАЙЛОВА"})
    assert "\\u" not in result.decode()
