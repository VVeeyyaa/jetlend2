import logging
from random import randint
from time import sleep
from datetime import datetime

from celery import shared_task

from .models import EmailMessage

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3)
def send_email_task(self, email: str, subject: str, message: str, email_id: int) -> None:
    try:
        _simulate_email_send(email, subject, message)
        EmailMessage.objects.filter(id=email_id).update(
            status="sent",
            sent_at=datetime.now()
        )
    except Exception as exc:
        logger.exception(f"Failed to send email to {email}")
        if self.request.retries >= self.max_retries:
            EmailMessage.objects.filter(id=email_id).update(status="failed")
        raise self.retry(exc=exc, countdown=60)


def _simulate_email_send(email: str, subject: str, message: str) -> None:
    sleep(randint(5, 20))
    logger.info(f"Send EMAIL: to={email}, subject={subject}, message={message}")
