# Hope Documents

[![Test](https://github.com/unicef/hope-documents/actions/workflows/test.yml/badge.svg)](https://github.com/unicef/hope-documents/actions/workflows/test.yml)
[![Lint](https://github.com/unicef/hope-documents/actions/workflows/lint.yml/badge.svg)](https://github.com/unicef/hope-documents/actions/workflows/lint.yml)
[![codecov](https://codecov.io/github/unicef/hope-documents/graph/badge.svg?token=NPQU3MC9PL)](https://codecov.io/github/unicef/hope-documents)
[![Documentation](https://github.com/unicef/hope-documents/actions/workflows/docs.yml/badge.svg)](https://unicef.github.io/hope-documents/)
[![Pypi](https://badge.fury.io/py/hope-documents.svg)](https://badge.fury.io/py/hope-documents)

Hope Documents is a Django-based application for automated identity document scanning and structured field extraction.

The system processes uploaded document images, extracts named field values (e.g. `first_name`, `document_number`) using configurable per-field extraction regions, and returns structured JSON — synchronously or via an async Celery pipeline with an optional webhook callback.

## Features

-   **OCR Processing**: Extracts structured field values from document images using Tesseract and OpenCV.
-   **LLM fallback extraction**: An optional LLM step (Ollama or OpenAI-compatible) handles fields the OCR step could not extract.
-   **Configurable document catalog**: Admin UI for defining document types, countries, field regions, and validation rules.
-   **REST API**: Submit images for analysis and retrieve per-field results as JSON.
-   **Command-Line Interface**: `doc` command for development, batch processing, and OCR debugging.
-   **Django Integration**: Seamlessly integrates with Django projects.

## Installation

To install Hope Documents, you can use pip:

```bash
pip install hope-documents
```

## Usage

Hope Documents provides a `doc` command for development and debugging:

```bash
doc extract tests/images/ita/ci1.png
```

See the [CLI documentation](https://unicef.github.io/hope-documents/cli/) for the full reference.

## Development

Install dependencies with `uv`:

```bash
uv sync
```

### Running Tests

```bash
uv run pytest
```

### Linting

```bash
uv run ruff check src/
uv run ruff format --check src/
```

### Documentation

```bash
uv run --group docs mkdocs build
```

The documentation will be generated in the `~build/docs` directory.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
