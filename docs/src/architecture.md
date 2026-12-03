# Architecture

This section describes the architecture of the HOPE Documents project.

## Overview

HOPE Documents is a Django application designed for document processing and OCR. It is structured into several key components:

-   **`hope_documents.archive`**: A Django app that seems to be responsible for storing and managing documents. It includes Django models, admin configurations, and migrations.

-   **`hope_documents.ocr`**: This is the core component for OCR processing. It contains:
    -   `engine.py`: The main OCR engine, likely using Tesseract and OpenCV.
    -   `__cli__.py`: Implements the command-line interface for batch processing.
    -   `loaders.py`: Likely responsible for loading documents from different sources.
    -   `reader.py`: Reads the content of the documents.

-   **`hope_documents.utils`**: A collection of utility modules for common tasks such as image manipulation, language detection, logging, and performance timing.

## Technologies

-   **Backend Framework**: Django
-   **OCR Engine**: Tesseract, with image processing capabilities provided by OpenCV.
-   **Command-Line Interface**: Click

---

## Celery queues

All hope-documents Celery tasks go to one queue named `celery`. The name is fixed in code (`CELERY_TASK_DEFAULT_QUEUE` in `config/fragments/celery.py`), not read from an environment variable, so every pod (stream listener, web, worker) always agrees on it. It is Celery's built-in default name, which earlier builds already used implicitly.

**Start the worker without `-Q`**: the image's `worker` command already does, and the worker then reads `celery`. If a `-Q` leaves `celery` out, the worker logs an error at startup (`does not consume the default task queue`), because tasks would wait in Redis forever.
