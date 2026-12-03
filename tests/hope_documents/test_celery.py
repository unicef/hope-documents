from unittest.mock import patch


@patch("django.conf.settings")
@patch("os.environ.setdefault")
@patch("celery.Celery")
def test_celery_app_setup(mock_celery_class, mock_setdefault, mock_settings):  # Note argument order
    import importlib
    import sys

    mock_settings.CELERY_BROKER_URL = "redis://localhost:6379/0"

    # Import the module afresh even if another test imported it already, and put the real one back afterwards.
    original = sys.modules.pop("hope_documents.config.celery", None)
    try:
        importlib.import_module("hope_documents.config.celery")
    finally:
        if original is not None:
            sys.modules["hope_documents.config.celery"] = original

    mock_setdefault.assert_called_once_with("DJANGO_SETTINGS_MODULE", "hope_documents.config.settings")

    mock_celery_class.assert_called_once_with(
        "hope_documents",
        loglevel="error",
        broker=mock_settings.CELERY_BROKER_URL,
    )

    mock_celery_class.return_value.config_from_object.assert_called_once_with(
        "django.conf:settings", namespace="CELERY", force=True
    )
    mock_celery_class.return_value.autodiscover_tasks.assert_called_once_with()
