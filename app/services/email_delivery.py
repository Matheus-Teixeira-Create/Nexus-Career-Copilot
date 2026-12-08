"""Envio de mensagens para confirmação de e-mail."""

from email.message import EmailMessage
import logging
import smtplib
import ssl
from urllib.parse import quote

from config.settings import Settings, SettingsError


_logger = logging.getLogger(__name__)


def send_verification_email(settings: Settings, recipient: str, token: str) -> None:
    verification_url = (
        f"{settings.app_public_url.rstrip('/')}/verificar-email?token={quote(token)}"
    )
    if not settings.smtp_host or not settings.smtp_from_email:
        if settings.app_env == "development":
            _logger.info("Link local de confirmação de e-mail: %s", verification_url)
            return
        raise SettingsError("O envio de e-mail não está configurado.")

    message = EmailMessage()
    message["Subject"] = "Confirme seu e-mail"
    message["From"] = settings.smtp_from_email
    message["To"] = recipient
    message.set_content(
        "Olá!\n\n"
        "Confirme seu endereço de e-mail abrindo este link (válido por 24 horas):\n"
        f"{verification_url}\n\n"
        "Se você não pediu esta conta, ignore esta mensagem."
    )

    context = ssl.create_default_context()
    try:
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10, context=context) as server:
                if settings.smtp_username:
                    server.login(settings.smtp_username, settings.smtp_password or "")
                server.send_message(message)
            return

        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password or "")
            server.send_message(message)
    except Exception:
        if settings.app_env == "development":
            _logger.info("Link local de confirmação de e-mail: %s", verification_url)
            return
        raise
