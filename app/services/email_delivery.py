"""Entrega de e-mail de confirmação via SMTP, com fallback seguro por ambiente.

Sem SMTP configurado:
- em desenvolvimento, escreve o link de confirmação no terminal;
- em produção, falha de forma segura, sem registrar o token.

O corpo da mensagem é curto, em português e sem dados desnecessários.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from config.settings import Settings

_logger = logging.getLogger(__name__)


class EmailDelivery(Protocol):
    """Contrato de entrega de links de e-mail de autenticação."""

    def send_confirmation_link(self, recipient_email: str, confirmation_link: str) -> None:
        """Envia o link de confirmação para o destinatário.

        Nunca levanta exceção em desenvolvimento sem SMTP (apenas registra no terminal).
        Em produção sem SMTP, levanta ``RuntimeError`` para falha fechada.
        """

    def send_reset_link(self, recipient_email: str, reset_link: str) -> None:
        """Envia o link de redefinição de senha para o destinatário.

        Nunca levanta exceção em desenvolvimento sem SMTP (apenas escreve o link no terminal).
        Em produção sem SMTP, levanta ``RuntimeError`` para falha fechada, sem registrar o token.
        """


class SmtpEmailDelivery:
    """Envia o e-mail por SMTP usando variáveis de ambiente."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def send_confirmation_link(self, recipient_email: str, confirmation_link: str) -> None:
        if not self._settings.smtp_host or not self._settings.smtp_from_email:
            self._fail_without_smtp()
        if not self._settings.smtp_username or not self._settings.smtp_password:
            self._fail_without_smtp()

        message = EmailMessage()
        message["Subject"] = "Confirme seu e-mail no Nexus Career Copilot"
        message["From"] = self._format_from()
        message["To"] = recipient_email
        message.set_content(
            "Olá!\n\n"
            "Clique no link abaixo para confirmar o seu e-mail no Nexus Career Copilot:\n\n"
            f"{confirmation_link}\n\n"
            "O link expira em 24 horas e pode ser usado apenas uma vez.\n\n"
            "Se você não solicitou este e-mail, pode ignorá-lo com segurança.\n\n"
            "— Nexus Career Copilot"
        )

        context = ssl.create_default_context()
        with smtplib.SMTP(self._settings.smtp_host, self._settings.smtp_port) as server:
            server.starttls(context=context)
            if self._settings.smtp_username and self._settings.smtp_password:
                server.login(self._settings.smtp_username, self._settings.smtp_password)
            server.send_message(message)
        _logger.info("E-mail de confirmação enviado via SMTP.")

    def send_reset_link(self, recipient_email: str, reset_link: str) -> None:
        if not self._settings.smtp_host or not self._settings.smtp_from_email:
            self._fail_without_smtp()
        if not self._settings.smtp_username or not self._settings.smtp_password:
            self._fail_without_smtp()

        message = EmailMessage()
        message["Subject"] = "Redefinição de senha no Nexus Career Copilot"
        message["From"] = self._format_from()
        message["To"] = recipient_email
        message.set_content(
            "Olá!\n\n"
            "Clique no link abaixo para redefinir a sua senha no Nexus Career Copilot:\n\n"
            f"{reset_link}\n\n"
            "O link expira em 1 hora e pode ser usado apenas uma vez.\n\n"
            "Se você não solicitou esta redefinição, pode ignorá-lo com segurança.\n\n"
            "— Nexus Career Copilot"
        )

        context = ssl.create_default_context()
        with smtplib.SMTP(self._settings.smtp_host, self._settings.smtp_port) as server:
            server.starttls(context=context)
            if self._settings.smtp_username and self._settings.smtp_password:
                server.login(self._settings.smtp_username, self._settings.smtp_password)
            server.send_message(message)
        _logger.info("E-mail de redefinição de senha enviado via SMTP.")

    def _format_from(self) -> str:
        name = self._settings.smtp_from_name or "Nexus Career Copilot"
        email = self._settings.smtp_from_email or ""
        return f"{name} <{email}>" if name else email

    def _fail_without_smtp(self) -> None:
        from config.settings import Settings

        settings = Settings.from_env() if not self._settings else self._settings
        if settings.app_env.casefold() == "production":
            raise RuntimeError("SMTP não configurado em produção.")
        raise RuntimeError("SMTP não configurado.")


class DevelopmentConsoleEmailDelivery:
    """Escreve o link de confirmação/redefinição no terminal (apenas desenvolvimento)."""

    def send_confirmation_link(self, recipient_email: str, confirmation_link: str) -> None:
        # Não registra o e-mail do destinatário nem dados pessoais no log.
        print(f"LINK DE CONFIRMAÇÃO (desenvolvimento, sem SMTP): {confirmation_link}")
        _logger.info("E-mail de confirmação enviado (desenvolvimento, sem SMTP).")

    def send_reset_link(self, recipient_email: str, reset_link: str) -> None:
        # Não registra o e-mail do destinatário no log; o link é exibido no terminal
        # apenas para desenvolvimento, sem SMTP.
        print(f"LINK DE REDEFINIÇÃO DE SENHA (desenvolvimento, sem SMTP): {reset_link}")
        _logger.info("E-mail de redefinição de senha enviado (desenvolvimento, sem SMTP).")


def create_email_delivery(settings: Settings) -> EmailDelivery:
    """Cria a estratégia de entrega com base no ambiente e na configuração de SMTP.

    Sem SMTP configurado:
    - desenvolvimento: imprime o link no terminal;
    - produção: falha de forma segura.
    """
    has_smtp = bool(
        settings.smtp_host
        and settings.smtp_from_email
        and settings.smtp_username
        and settings.smtp_password
    )
    if has_smtp:
        return SmtpEmailDelivery(settings)
    if settings.app_env.casefold() == "production":
        # Falha fechada em produção sem SMTP: não tenta enviar sem configuração.
        return SmtpEmailDelivery(settings)  # levantará RuntimeError ao enviar
    return DevelopmentConsoleEmailDelivery()
