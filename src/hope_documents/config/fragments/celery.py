from .. import env

CELERY_BROKER_URL = env("CELERY_BROKER_URL")
CELERY_TASK_ALWAYS_EAGER = env("CELERY_TASK_ALWAYS_EAGER")
# Fixed, not read from env: every pod (stream listener, web, worker) must use the same queue, or tasks wait in Redis
# with nobody to run them. "celery" is Celery's built-in name, which earlier builds already used implicitly, so tasks
# queued by an older pod are still run after an upgrade. Start the worker without -Q.
CELERY_TASK_DEFAULT_QUEUE = "celery"
