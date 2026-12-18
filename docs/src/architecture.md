# Architecture

## Overview

HOPE Documents is a single Django package (`hope_documents`) with four logical layers:

- **Archive** (`hope_documents.archive`) — document catalog, admin UI, and document pre-processing. Defines which fields exist for each document type, country, and version.
- **Processing** (`hope_documents`) — REST API, async analysis pipeline, and the `AnalysisJob` model.
- **OCR** (`hope_documents.ocr`) — Tesseract + OpenCV image processing engine; used by both the archive admin and the processing layer.
- **Stream** (`hope_documents.stream`) — batch OCR pipeline that reads documents from HOPE Azure storage and publishes results via a message broker.

### Key components

| Component | Location | Purpose |
|---|---|---|
| OCR engine | `hope_documents/ocr/engine.py` | Tesseract + OpenCV image processing |
| Document catalog | `hope_documents/archive/models.py` | Config layer: countries, document types, attributes, regions |
| Extraction protocol | `hope_documents/extractors.py` | `AttributeExtractor` Protocol + `OCRAttributeExtractor` + `LLMAttributeExtractor` + `ChainedAttributeExtractor` |
| Document pre-processing | `hope_documents/utils/preprocessing.py` | Detect document boundary, deskew, crop background |
| Analysis task | `hope_documents/tasks.py` | Celery task that runs extraction and persists results |
| REST API | `hope_documents/api/` | DRF views + serializers for `POST /api/analyze/` |
| Admin | `hope_documents/archive/admin.py` | Catalog management + Define Regions canvas UI + Test Regions overlay |
| Grants | `hope_documents/grants.py` | `Grant` enum used by `TokenRequiredView` to gate API endpoints |

---

## Domain model

### Configuration layer (`hope_documents.archive`)

Defines *which fields exist* for each document type, country, and version:

```
Country ──────────────────┐
                          ▼
DocumentType ────────► Document ──► DocumentAttribute ──► Attribute
                       (version)     (region, validation_expression)
```

- `Country` and `DocumentType` are reference objects shared across documents.
- `Document` groups a `DocumentType`, `Country`, and free-text `version`. A version labels one complete layout — e.g. all attributes valid for Italian passports issued from 2024 onwards.
- `Attribute` is a catalog of extractable field names. Three system attributes (`first_name`, `last_name`, `document_number`) are seeded automatically and cannot be renamed.
- `DocumentAttribute` links one `Attribute` to a `Document` and stores:
  - `region` — a `BoundingBox` (pixel coordinates) on the document image used to crop before OCR.
  - `validation_expression` — an optional regex the extracted value must satisfy.

### Processing layer

`AnalysisJob` records every extraction request:

| Field | Notes |
|---|---|
| `id` | UUID primary key |
| `status` | `pending` → `running` → `completed` / `failed` |
| `document_type` / `country` | FK to catalog |
| `image` | Uploaded document image |
| `validation_mode` | Controls how validation_expression failures are handled |
| `callback_url` | Optional POST target on completion |
| `matched_version` / `version_matched` | Which Document version was selected |
| `result` | JSON array of `{attribute_name, extracted_value}` |

`DocumentRule` (existing) stores per-country regex patterns used by the legacy OCR engine. It is independent of the configuration layer above.

---

## Extraction pipeline

```
POST /api/analyze/
       │
       ▼
AnalyzeView
  ├─ validate input (document_type, country, image)
  ├─ create AnalysisJob (status=pending)
  └─ save image to media/analysis_jobs/
       │
       ├─ ?sync=true ──► process_analysis_job() in-process
       └─ default ──────► process_analysis_job.delay() via Celery
                                   │
                                   ▼
                         detect_and_normalise(image)
                           ├─ contour detection → perspective warp to document quad
                           ├─ deskew
                           └─ fallback: return original if no document found
                                   │
                                   ▼
                         resolve Document version
                           for each candidate Document version:
                             extractor.extract_all_attributes(image, attr_specs)
                             ├─ one batched call per extractor in the chain
                             ├─ accepted: confidence >= extractor.confidence_threshold
                             ├─ fallback: non-empty but below threshold (kept if next extractor also fails)
                             └─ score = count of accepted + validated attributes
                           best-scoring version wins; if score=0 → generic fallback
                                   │
                                   ▼
                         OCRAttributeExtractor (if in chain)
                           for each attribute:
                             ├─ region defined → scale coords → crop → pytesseract.image_to_data
                             │                                          (confidence = mean word conf)
                             └─ no region (or crop empty) → find_single fuzzy label search
                                                             (confidence = heuristic from match distance)
                           always returns a value — never gates on confidence (chain decides)
                                   │
                                   ▼
                         LLMAttributeExtractor (if in chain, only for unaccepted attrs)
                           one backend call per document version evaluated
                           full image + only the missing/low-conf field names sent
                           LLM_CONFIDENCE_THRESHOLD applied internally
                                   │
                                   ▼
                         validate against validation_expression
                         apply validation_mode logic
                                   │
                                   ▼
                         persist result on AnalysisJob
                         fire callback_url if set
```

---

## Document pre-processing

`detect_and_normalise` in `hope_documents/utils/preprocessing.py` runs on every submitted image before extraction begins:

1. **Contour detection** — finds the largest quadrilateral contour that covers > 15% of the image (the document boundary).
2. **Perspective warp** — if a quad is found, `cv2.warpPerspective` rectifies it to a straight-on view at the document's natural pixel size, removing background.
3. **Deskew** — corrects slight rotational tilt using the `deskew` package (Hough-line skew estimation + `scipy.ndimage.rotate`). Skews < 0.5° are skipped.
4. **Fallback** — if no clear document quad is detected, only deskew is applied. If deskew finds no rotation, the original image is returned unchanged.

### Coordinate normalisation

Region coordinates are stored in absolute pixels relative to the **reference image** used in Define Regions. The reference image dimensions (`Document.reference_width`, `Document.reference_height`) are stored when the user saves regions. At extraction time, the pre-processed image may have different dimensions, so coordinates are scaled:

```
sx = processed_width  / document.reference_width
sy = processed_height / document.reference_height
region_coords *= (sx, sy)
```

If `reference_width`/`reference_height` are not set (e.g. the document was configured before this feature), scale factors default to 1.0 and coordinates are used as-is.

---

## Extraction abstraction

The active extraction chain is controlled by the `HOPE_EXTRACTOR_CHAIN` environment variable (see [Configuration — LLM](#llm-extraction-optional)):

| `HOPE_EXTRACTOR_CHAIN` | Behaviour |
|---|---|
| `ocr` | OCR only; all values returned regardless of confidence; validation decides |
| `llm` | Single LLM call per document; `LLM_CONFIDENCE_THRESHOLD` gates output |
| `ocr,llm` | OCR first; LLM called only for empty or low-confidence OCR results; OCR value kept as fallback if LLM also fails |
| `llm,ocr` | LLM first; OCR fills gaps; OCR result kept regardless of confidence |

All extractors live in `hope_documents/extractors.py` and operate on a shared result type:

```python
@dataclass
class ExtractionResult:
    value: str
    confidence: float  # 0.0 = not found, 1.0 = fully confident
```

Two runtime-checkable protocols:

```python
class AttributeExtractor(Protocol):
    confidence_threshold: float
    def extract_attribute(self, image, attribute_name, region) -> ExtractionResult: ...

class BatchAttributeExtractor(Protocol):
    confidence_threshold: float
    def extract_all_attributes(self, image, attributes) -> dict[str, ExtractionResult]: ...
```

All three concrete extractors satisfy both protocols. The pipeline always calls `extract_all_attributes` (one batch call per extractor per document version), never the per-attribute `extract_attribute` path.

### Concrete extractors

**`OCRAttributeExtractor`** — crops each field region and runs Tesseract via `pytesseract.image_to_data`. Confidence is the mean per-word confidence score from Tesseract. If a region crop returns empty, falls back to a full-image fuzzy label search with a heuristic confidence based on match distance. Never applies its own threshold — returns all results and lets the chain decide.

**`LLMAttributeExtractor`** — sends the full document image to an Ollama or OpenAI-compatible backend in a single structured prompt listing only the attributes it needs to extract. Applies `LLM_CONFIDENCE_THRESHOLD` internally (returns empty string for below-threshold results) so it behaves correctly when used solo. Caches results per image+attribute-set so repeated calls for the same image are free.

**`ChainedAttributeExtractor`** — runs extractors in order using a best-available cascade:

1. Calls `extract_all_attributes` on extractor 1 with all attributes.
2. Attributes scoring ≥ `extractor.confidence_threshold` are **accepted** and removed from further consideration.
3. Non-empty but below-threshold results are kept as a **fallback**.
4. Only the remaining attributes are passed to extractor 2.
5. Final result: accepted value > fallback value > empty.

This means the LLM is only called when OCR has gaps or low-confidence results, and low-confidence OCR values are preserved as a safety net if the LLM also fails.

The `extract_attribute` single-attribute path exists for the admin Test Regions tool. It does **not** delegate to `extract_all_attributes` — this preserves the LLM's superset-cache scan (a 1-attr call would create a different cache key and bypass a prior full-batch result). As a consequence, any LLM in the chain would be called once per attribute rather than batched; this path should only be used with OCR-only chains or admin tooling.

---

## Technologies

| Layer | Technology |
|---|---|
| Web framework | Django + Django REST Framework |
| OCR | Tesseract (via pytesseract), OpenCV |
| LLM backends | Ollama (local), any OpenAI-compatible API |
| Async tasks | Celery |
| Admin UI | Unfold + django-admin-extra-buttons |
| API schema | drf-spectacular (Swagger / ReDoc) |
| API auth | hope-api-auth (`TokenRequiredView` + `Grant` enum) |
| CLI | Click (via mkdocs-click autogen) |
