"""Schemas validados para rotas de autenticação."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

from app.security.password_policy import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH


def _trim(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _has_control_chars(value: str) -> bool:
    return any(ord(c) < 32 or ord(c) == 127 for c in value)


class _AuthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def trim_email(cls, value: object) -> object:
        return _trim(value)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).casefold()


class RegisterRequest(_AuthInput):
    full_name: str = Field(min_length=1, max_length=120)
    display_name: str = Field(min_length=1, max_length=120)
    password: SecretStr = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)
    phone: str | None = Field(default=None, max_length=32)
    phone_consent: bool = False

    @field_validator("full_name", "display_name", mode="before")
    @classmethod
    def trim_name_fields(cls, value: object) -> object:
        return _trim(value)

    @field_validator("full_name", "display_name")
    @classmethod
    def no_control_chars(cls, value: str) -> str:
        if _has_control_chars(value):
            raise ValueError("Nome não pode conter caracteres de controle.")
        return value

    @field_validator("phone", mode="before")
    @classmethod
    def trim_phone(cls, value: object) -> object:
        return _trim(value)

    @model_validator(mode="after")
    def phone_requires_consent(self) -> "RegisterRequest":
        if self.phone and not self.phone_consent:
            raise ValueError(
                "É necessário marcar o consentimento para usar o telefone informado."
            )
        return self


class LoginRequest(_AuthInput):
    password: SecretStr = Field(min_length=1, max_length=1024)


class UserResponse(BaseModel):
    """Lista explícita de campos públicos; não serializa o modelo ORM inteiro."""

    id: UUID
    email: str
    created_at: datetime
    full_name: str | None = None
    display_name: str | None = None
    phone: str | None = None
    has_phone_consent: bool = False
    linked_providers: list[str] = []
    has_password: bool = False


class GenericMessageResponse(BaseModel):
    message: str


class VerifyEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=128)


class ResendVerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def trim_email(cls, value: object) -> object:
        return _trim(value)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).casefold()


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def trim_email(cls, value: object) -> object:
        return _trim(value)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).casefold()


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class VerifyEmailResponse(BaseModel):
    status: str
    message: str


class ValidateResetTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=128)


class ValidateResetTokenResponse(BaseModel):
    status: str
    message: str


class MePatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    phone_consent: bool | None = None

    @field_validator("full_name", "display_name", mode="before")
    @classmethod
    def trim_name_fields(cls, value: object) -> object:
        return _trim(value)

    @field_validator("full_name", "display_name")
    @classmethod
    def no_control_chars(cls, value: str | None) -> str | None:
        if value is not None and _has_control_chars(value):
            raise ValueError("Nome não pode conter caracteres de controle.")
        return value

    @field_validator("phone", mode="before")
    @classmethod
    def trim_phone(cls, value: object) -> object:
        return _trim(value)

    @model_validator(mode="after")
    def phone_change_requires_consent(self) -> "MePatchRequest":
        if self.phone is not None and self.phone_consent is not True:
            raise ValueError(
                "É necessário marcar o consentimento para alterar o telefone."
            )
        return self


class DeleteAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1)
