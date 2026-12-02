from types import SimpleNamespace
from unittest.mock import patch

import celery
import pytest

from hope_documents.config.celery import check_default_queue_consumed


@pytest.fixture
def app():
    # A fresh app so selecting queues does not change the shared one.
    app = celery.Celery("hope_documents_test", set_as_current=False)
    app.config_from_object("django.conf:settings", namespace="CELERY", force=True)
    return app


def test_tasks_are_sent_to_celery_queue(app):
    # Releases up to 0.1.0 used the same queue, routed the same way, so their queued tasks still run.
    route = app.amqp.router.route({}, "hope_documents.stream.tasks.process_ocr_batch")

    queue = route["queue"]
    assert (queue.name, queue.exchange.name, queue.routing_key) == ("celery", "celery", "celery")


def test_worker_without_q_consumes_celery_queue(app):
    assert set(app.amqp.queues.consume_from) == {"celery"}


def test_no_error_when_default_queue_consumed(app):
    with patch("hope_documents.config.celery.logger") as logger:
        check_default_queue_consumed(sender="worker@test", instance=SimpleNamespace(app=app))

    logger.error.assert_not_called()


def test_error_when_q_skips_default_queue(app):
    app.amqp.queues.select(["default"])  # what `worker -Q default` does

    with patch("hope_documents.config.celery.logger") as logger:
        check_default_queue_consumed(sender="worker@test", instance=SimpleNamespace(app=app))

    logger.error.assert_called_once()
    template, *args = logger.error.call_args.args
    message = template % tuple(args)
    assert "does not consume the default task queue 'celery'" in message
    assert "consumes: default" in message
