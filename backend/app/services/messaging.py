"""Outbound message providers for reminders.

`get_provider()` returns the "log" provider unless MESSAGING_PROVIDER=live, so a
fresh install (or a test run) can never text a real client by accident.
"""

import base64
import hashlib
import hmac
import json
import logging
import re
import smtplib
import urllib.error
import urllib.parse
import urllib.request
import uuid
from email.message import EmailMessage
from typing import Protocol

from app.config import get_settings
from app.models.reminder import Reminder, ReminderChannel

logger = logging.getLogger(__name__)


class PermanentSendError(Exception):
    """Retrying cannot help (bad number, missing credentials...)."""


class MessageProvider(Protocol):
    def send(self, reminder: Reminder) -> str | None:
        """Hand the message to the provider. Returns the provider's message id, if any."""


def to_e164(raw: str) -> str:
    """Best-effort international format for SMS/WhatsApp. Raises PermanentSendError if hopeless."""
    raw = raw.strip()
    digits = re.sub(r"\D", "", raw)
    if not digits:
        raise PermanentSendError("Phone number is empty")
    if raw.startswith("+"):
        return f"+{digits}"
    if raw.startswith("00"):
        return f"+{digits[2:]}"
    code = get_settings().DEFAULT_COUNTRY_CALLING_CODE
    if not code:
        raise PermanentSendError(
            f"Phone {raw!r} has no country code and DEFAULT_COUNTRY_CALLING_CODE is not set"
        )
    code = code.lstrip("+")
    if digits.startswith(code):
        return f"+{digits}"
    return f"+{code}{digits.lstrip('0')}"


class LogProvider:
    """Writes the message to the log and pretends it was sent. Nothing leaves the server."""

    def send(self, reminder: Reminder) -> str | None:
        logger.info(
            "[reminder:%s] to=%s subject=%r body=%r",
            reminder.channel.value, reminder.recipient, reminder.subject, reminder.body,
        )
        return f"log-{uuid.uuid4()}"


class LiveProvider:
    def send(self, reminder: Reminder) -> str | None:
        if reminder.channel == ReminderChannel.EMAIL:
            return self._send_email(reminder)
        return self._send_twilio(reminder)

    def _send_email(self, reminder: Reminder) -> str | None:
        cfg = get_settings()
        if not (cfg.SMTP_HOST and cfg.SMTP_FROM):
            raise PermanentSendError("Email is not configured (SMTP_HOST / SMTP_FROM)")
        message = EmailMessage()
        message["From"] = cfg.SMTP_FROM
        message["To"] = reminder.recipient
        message["Subject"] = reminder.subject or "Reminder"
        message.set_content(reminder.body)
        with smtplib.SMTP(cfg.SMTP_HOST, cfg.SMTP_PORT, timeout=20) as smtp:
            smtp.starttls()
            if cfg.SMTP_USER and cfg.SMTP_PASSWORD:
                smtp.login(cfg.SMTP_USER, cfg.SMTP_PASSWORD)
            smtp.send_message(message)
        # SMTP gives no delivery receipt, so email stays "sent".
        return message.get("Message-ID")

    def _send_twilio(self, reminder: Reminder) -> str | None:
        cfg = get_settings()
        if not (cfg.TWILIO_ACCOUNT_SID and cfg.TWILIO_AUTH_TOKEN):
            raise PermanentSendError("SMS/WhatsApp is not configured (TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN)")
        is_whatsapp = reminder.channel == ReminderChannel.WHATSAPP
        sender = cfg.TWILIO_WHATSAPP_FROM if is_whatsapp else cfg.TWILIO_SMS_FROM
        if not sender:
            raise PermanentSendError(f"No sender number configured for {reminder.channel.value}")
        to = to_e164(reminder.recipient)
        form = {
            "To": f"whatsapp:{to}" if is_whatsapp else to,
            "From": sender if not is_whatsapp or sender.startswith("whatsapp:") else f"whatsapp:{sender}",
            "Body": reminder.body,
        }
        if cfg.PUBLIC_BASE_URL:
            form["StatusCallback"] = f"{cfg.PUBLIC_BASE_URL.rstrip('/')}/api/reminders/webhooks/twilio"
        request = urllib.request.Request(
            f"https://api.twilio.com/2010-04-01/Accounts/{cfg.TWILIO_ACCOUNT_SID}/Messages.json",
            data=urllib.parse.urlencode(form).encode(),
            method="POST",
        )
        credentials = base64.b64encode(f"{cfg.TWILIO_ACCOUNT_SID}:{cfg.TWILIO_AUTH_TOKEN}".encode()).decode()
        request.add_header("Authorization", f"Basic {credentials}")
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.loads(response.read()).get("sid")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            if 400 <= exc.code < 500 and exc.code != 429:
                raise PermanentSendError(f"Twilio rejected the message ({exc.code}): {detail}") from exc
            raise


def get_provider() -> MessageProvider:
    return LiveProvider() if get_settings().MESSAGING_PROVIDER == "live" else LogProvider()


def twilio_signature(auth_token: str, url: str, params: dict[str, str]) -> str:
    """Twilio's request signature: base64(HMAC-SHA1(token, url + sorted key/value pairs))."""
    payload = url + "".join(f"{key}{params[key]}" for key in sorted(params))
    digest = hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()
