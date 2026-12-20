"""Outbound email over SMTP (SEC-10 email verification). Configured by env: SMTP_HOST,
SMTP_PORT, SMTP_USER, SMTP_PASSWORD, EMAIL_FROM. With SMTP_HOST empty nothing is sent
(logged), so dev and tests need no mail server.

Blocking: call from a FastAPI BackgroundTask, never inline in a request."""
import smtplib
import ssl
from email.message import EmailMessage

import structlog

from app.config import settings

logger = structlog.get_logger()


def smtp_configured() -> bool:
    return bool(settings.SMTP_HOST and settings.EMAIL_FROM)


def send_email(to: str, subject: str, body: str) -> bool:
    """Send a plain-text email. Returns False (never raises) when unconfigured or on failure."""
    if not smtp_configured():
        logger.warning("email_not_configured", subject=subject)
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.EMAIL_FROM, to, subject
    msg.set_content(body)
    try:
        ctx = ssl.create_default_context()
        if settings.SMTP_PORT == 465:
            server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15, context=ctx)
        else:
            server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15)
        with server:  # closes the socket even when STARTTLS or login fails
            if settings.SMTP_PORT != 465:
                server.starttls(context=ctx)
            if settings.SMTP_USER:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info("email_sent", subject=subject)
        return True
    except Exception as e:
        # Not str(e): SMTPRecipientsRefused and friends embed the recipient address.
        logger.error("email_send_failed", subject=subject, error=type(e).__name__,
                     smtp_code=getattr(e, "smtp_code", None))
        return False
