from celery import Celery

from .settings import settings

s = settings()
celery = Celery("quality", broker=s.redis_url, include=["quality_platform.worker"])
celery.conf.update(
    task_serializer="json", accept_content=["json"], result_serializer="json",
    task_ignore_result=True, task_acks_late=True, task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1, broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": s.engine_timeout + s.report_timeout + 300},
    beat_schedule={"recover-jobs": {"task": "quality.recover", "schedule": 60.0}},
)


def enqueue(job_id):
    celery.send_task("quality.run", args=[job_id], task_id=job_id)
