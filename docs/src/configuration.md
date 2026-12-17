# Configuration

This page explains how to configure the document extraction catalog — the set of models that tell the OCR engine which fields exist for each document type, country, and version.

---

## Objects at a glance

| Object | Purpose |
|---|---|
| **Country** | Identifies the issuing country |
| **DocumentType** | Identifies the kind of document (passport, driving licence, …) |
| **Attribute** | A named extractable field (e.g. `first_name`, `date_of_birth`) |
| **Document** | A specific version of a document type for a country |
| **DocumentAttribute** | Links an Attribute to a Document; stores the extraction region and validation expression |

---

## Countries and Document Types

Countries and Document Types are reference objects — create or import them once and reuse them across Documents.

**Country** carries two sets of codes:

- `code2`, `code3`, `number` — the legacy identifiers already used by Document Rules.
- `full_name`, `iso_code2`, `iso_code3`, `un_code` — supplementary ISO 3166-1 fields, all optional.

**DocumentType** has a short `code` (e.g. `DL`, `PAS`), a human-readable `name`, and an optional `description`.

---

## Attribute catalog

The Attribute catalog lists every field that *can* be extracted from any document in the system.

| Field | Notes |
|---|---|
| `name` | Unique identifier used by the extraction engine to reference the field |
| `description` | Human-readable explanation |
| `system` | If `True`, the attribute is built-in and cannot be renamed or deleted |

Three system attributes are seeded automatically: **`first_name`**, **`last_name`**, **`document_number`**. Their descriptions can be edited but their names are fixed.

Custom attributes can be created, renamed, and deleted freely from the admin.

---

## Documents and versioning

A **Document** captures the combination of a DocumentType, a Country, and a `version` label. The version is free text and groups a full set of DocumentAttributes together — think of it as the "edition" of a document template.

### Choosing a version value

There is no enforced format. Common conventions:

- **Year the form became valid** — e.g. `"2024"` for an Italian passport redesigned in 2024.
- **Iteration label** — e.g. `"v2"` or `"rev3"` for internally-versioned templates.

> **Example:** The Italian passport was redesigned in 2024. You would create:
>
> - Document: type=`PAS`, country=`IT`, version=`"2024"`
> - DocumentAttribute: document=above, attribute=`last_name`
> - DocumentAttribute: document=above, attribute=`first_name`
> - DocumentAttribute: document=above, attribute=`document_number`, with a validation expression `[A-Z]{2}[0-9]{7}`

---

## DocumentAttributes

A **DocumentAttribute** links one Attribute to a Document and carries two optional configuration fields: `region` and `validation_expression`.

### Region (bounding box)

The `region` field defines the pixel crop on the document image from which the attribute value should be extracted. When a region is set the extraction engine crops the image to that area before running OCR, which significantly improves accuracy for known layouts.

The region is stored internally as a four-corner bounding box. When entering coordinates manually in the admin form the expected format is:

```json
{"x": 10, "y": 20, "width": 100, "height": 50}
```

#### Defining regions with the canvas UI

The **Define Regions** button on the Document change page opens an interactive canvas tool:

1. Upload a reference image of the document.
2. Click a row in the attribute table to select it.
3. Drag on the canvas to draw that attribute's bounding box.
4. Repeat for each attribute.
5. Click **Save regions** — coordinates are saved and the canvas remains visible.

The canvas uses display-scaled coordinates that are automatically converted to original image pixel space on save. Leaving all four coordinate fields blank for an attribute clears its region.

**Reference image pre-processing:** when you upload a reference image, it is sent to the server for automatic pre-processing before appearing on the canvas. The server detects the document boundary (using contour detection), applies a perspective correction to remove background, and deskews any slight tilt. The resulting image fills the canvas, and all region coordinates you draw are relative to this pre-processed image. The reference image dimensions are stored on the Document automatically.

At extraction time, submitted photos go through the same pre-processing. Region coordinates are then scaled proportionally from the reference image size to the processed photo size before being applied, so regions drawn on the reference remain accurate even when photos are taken at different distances.

> **Tip:** For best results, use a clean, well-lit scan or photo of the document as the reference image. The pre-processing handles background removal and tilt correction, so it does not need to be a perfect straight-on scan.
>
> **Note:** The reference image itself is not stored server-side. You will need to re-upload it to redraw regions in a later session.

### Validation expression

The `validation_expression` field accepts a regular expression. At analysis time, each extracted value is tested against it. The outcome depends on the `validation_mode` set on the analysis request — see [Validation modes](api.md#validation-modes) in the API docs.

Leave blank to accept any extracted value.

> **Example:** For `document_number` on an Italian passport, a suitable expression is `[A-Z]{2}[0-9]{7}` — two uppercase letters followed by seven digits.

---

## Admin step-by-step

1. **Create a Country** — Admin → ID Documents → Countries → Add.
2. **Create a DocumentType** — Admin → ID Documents → Document Types → Add.
3. **Add any custom Attributes** — Admin → ID Documents → Attributes → Add. (System attributes are already present.)
4. **Create a Document** — Admin → ID Documents → Documents → Add. Select the type and country, enter a version label.
5. **Add DocumentAttributes** inline on the Document form — select an Attribute, optionally enter a `validation_expression`.
6. **Define extraction regions** — on the Document change page click **Define Regions**, upload a reference image, and draw bounding boxes for each attribute.

---

## LLM extraction (optional)

By default only the OCR extractor runs. Setting `HOPE_EXTRACTOR_CHAIN=ocr,llm` enables a chained pipeline where the LLM step is tried for any attribute the OCR step could not extract.

### Environment variables

| Variable | Required | Description |
|---|---|---|
| `HOPE_EXTRACTOR_CHAIN` | No | Comma-separated list of extractors to chain. Default: `ocr`. Use `ocr,llm` to enable the LLM fallback. |
| `HOPE_LLM_BACKEND` | Yes (if `llm` in chain) | JSON object specifying the backend class and its options (see below). |

### Backends

`HOPE_LLM_BACKEND` is a JSON object with a `provider` key (the dotted path to the backend class) plus any backend-specific options:

**`OllamaBackend`** — connects to a local [Ollama](https://ollama.com) instance. Recommended models for document OCR: `qwen2.5vl:3b` (fast, good accuracy on CPU), `qwen3-vl:8b` (best quality, needs GPU).

| Option | Default | Description |
|---|---|---|
| `provider` | — | `hope_documents.llm.backends.OllamaBackend` |
| `host` | `http://localhost:11434` | Ollama server URL |
| `model` | `llama3.2-vision` | Model name as registered in Ollama |
| `max_tokens` | `512` | Maximum tokens the model may generate per call |

**`OpenAICompatibleBackend`** — calls any endpoint that implements the OpenAI chat completions API (Azure OpenAI, vLLM, LM Studio, etc.).

| Option | Default | Description |
|---|---|---|
| `provider` | — | `hope_documents.llm.backends.OpenAICompatibleBackend` |
| `base_url` | — | Base URL of the API, e.g. `https://your-instance.openai.azure.com/` |
| `model` | — | Model name as accepted by the endpoint, e.g. `gpt-4o` |
| `api_key` | `ollama` | API key; leave as default for unauthenticated local servers |
| `max_tokens` | `512` | Maximum tokens the model may generate per call |

### Example `.env`

Ollama (local):
```
HOPE_EXTRACTOR_CHAIN=ocr,llm
HOPE_LLM_BACKEND={"provider": "hope_documents.llm.backends.OllamaBackend", "host": "http://localhost:11434", "model": "qwen2.5vl:3b"}
```

OpenAI-compatible endpoint:
```
HOPE_EXTRACTOR_CHAIN=ocr,llm
HOPE_LLM_BACKEND={"provider": "hope_documents.llm.backends.OpenAICompatibleBackend", "base_url": "https://your-endpoint", "model": "gpt-4o", "api_key": "your-key"}
```
