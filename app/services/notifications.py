"""
Order confirmation notifications.

FastAPI BackgroundTasks are appropriate for fire-and-forget work tied to a
single request: they run after the response is sent, need no extra infra, and
keep slow I/O off the critical path. Reach for Celery, RQ, or a cloud task
queue when you need durable queues, automatic retries with backoff, horizontal
scaling of workers, or survival across process crashes — BackgroundTasks live
only in memory and are lost if the worker dies after commit but before the task
runs.
"""


async def send_order_confirmation_notification(
    order_id: int,
    buyer_email: str,
) -> None:
    # TODO: integrate SendGrid (email) and/or Twilio (SMS) for real delivery.
    _ = (order_id, buyer_email)
