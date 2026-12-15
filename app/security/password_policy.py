"""Política única de senha, compartilhada por cadastro e redefinição de senha.

A mesma constante e a mesma validação são usadas em ambos os fluxos, no
backend e no frontend (valor 6, documentado junto em README.md e
docs/ambiente-local.md).
"""

from __future__ import annotations

PASSWORD_MIN_LENGTH = 6
PASSWORD_MAX_LENGTH = 1024


class PasswordPolicyError(ValueError):
    """A senha não atende a um requisito da política de senhas."""


def validate_password(
    password: str,
    *,
    min_length: int = PASSWORD_MIN_LENGTH,
    max_length: int = PASSWORD_MAX_LENGTH,
) -> None:
    """Valida a senha contra a política única.

    Requisitos: ao menos ``min_length`` caracteres, 1 minúscula, 1 maiúscula,
    1 número e 1 símbolo (qualquer caractere que não seja letra, número nem
    espaço). Levanta ``PasswordPolicyError`` com uma mensagem em português que
    nomeia o primeiro requisito falho, sem ecoar a senha.
    """
    if not isinstance(password, str):
        raise PasswordPolicyError("Informe uma senha.")
    if not min_length <= len(password) <= max_length:
        raise PasswordPolicyError(
            f"A senha deve ter entre {min_length} e {max_length} caracteres."
        )
    if not any(c.islower() for c in password):
        raise PasswordPolicyError("A senha precisa de ao menos uma letra minúscula.")
    if not any(c.isupper() for c in password):
        raise PasswordPolicyError("A senha precisa de ao menos uma letra maiúscula.")
    if not any(c.isdigit() for c in password):
        raise PasswordPolicyError("A senha precisa de ao menos um número.")
    if not any((not c.isalnum() and not c.isspace()) for c in password):
        raise PasswordPolicyError(
            "A senha precisa de ao menos um símbolo (não letra, número nem espaço)."
        )
