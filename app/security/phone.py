"""Validação e normalização simples de números de telefone.

Aceita entradas com espaços, parênteses e hífens. Normaliza para E.164
(``+`` seguido de 8 a 15 dígitos). Não depende de biblioteca externa.
"""


def normalize_phone(value: str) -> str:
    """Remove formatação e retorna o número em E.164 quando válido.

    Retorna a string normalizada (apenas dígitos com ``+``) ou levanta
    ``ValueError`` com mensagem em português sem repetir o número completo.
    """
    if not isinstance(value, str):
        raise ValueError("Telefone inválido.")
    cleaned = value.strip()
    # Remove espaços, parênteses, hífens, pontos e barra
    for ch in " ()-/.":
        cleaned = cleaned.replace(ch, "")
    if not cleaned.startswith("+"):
        raise ValueError("O telefone precisa começar com + (código do país).")
    digits = cleaned[1:]
    if not digits.isdigit():
        raise ValueError("Telefone contém caracteres inválidos.")
    if not 8 <= len(digits) <= 15:
        raise ValueError("O telefone precisa ter de 8 a 15 dígitos após o código do país.")
    return "+" + digits


def mask_phone(e164: str | None) -> str | None:
    """Máscara simples para exibição: mostra só os últimos 4 dígitos."""
    if not e164 or not e164.startswith("+"):
        return e164
    digits = e164[1:]
    if len(digits) <= 4:
        return e164
    visible = digits[-4:]
    country = digits[:2]
    rest_hidden = digits[2:-4]
    # Formato: +55 ** *****-5678 (esconde tudo exceto código do país e últimos 4)
    return f"+{country} {'*' * len(rest_hidden)}-{visible}"
