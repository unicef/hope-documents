import logging
import os
from typing import Any

import celery
from celery.signals import celeryd_after_setup
from django.conf import settings

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hope_documents.config.settings")

logger = logging.getLogger(__name__)

app = celery.Celery(
    "hope_documents",
    loglevel="error",
    broker=settings.CELERY_BROKER_URL,
)
app.config_from_object("django.conf:settings", namespace="CELERY", force=True)
app.autodiscover_tasks()


@celeryd_after_setup.connect  # type: ignore[untyped-decorator]
def check_default_queue_consumed(sender: str, instance: Any, **kwargs: Any) -> None:
    """Log an error when the worker does not consume the queue this service sends tasks to.

    Runs after -Q is applied. Without this, a mismatched -Q leaves tasks waiting in Redis with no error anywhere.
    """
    default_queue = instance.app.conf.task_default_queue
    consumed = sorted(instance.app.amqp.queues.consume_from)
    if default_queue not in consumed:
        logger.error(
            "Celery worker %s does not consume the default task queue %r (consumes: %s). "
            "Tasks sent by hope-documents will never run. Start the worker without -Q, or include %r.",
            sender,
            default_queue,
            ", ".join(consumed),
            default_queue,
        )
