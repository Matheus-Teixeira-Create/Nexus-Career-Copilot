"""Schemas estritos de entrada e saída dos documentos profissionais privados."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class DocumentResponse(BaseModel):
    """Dados de um documento profissional privado (somente leitura)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    filename: str
    content_type: str
    file_size: int
    document_type: str
    version: int
    uploaded_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    """Lista paginada de documentos do usuário autenticado."""

    items: list[DocumentResponse]
    offset: int
    limit: int
    total: int


class DocumentUploadResult(BaseModel):
    """Resultado de upload de documento."""

    id: UUID
    filename: str
    content_type: str
    file_size: int
    document_type: str
    version: int
    uploaded_at: datetime


class DocumentReplaceResult(BaseModel):
    """Resultado de substituição de documento."""

    id: UUID
    filename: str
    content_type: str
    file_size: int
    version: int
    updated_at: datetime


class DocumentDeleteResult(BaseModel):
    """Resultado de exclusão de documento."""

    id: UUID
    filename: str
    deleted_at: datetime


class DocumentConfigResponse(BaseModel):
    """Configurações públicas de upload (sem segredos)."""

    max_upload_size_bytes: int
    allowed_extensions: list[str]
    max_upload_size_mb: int


class DocumentTextResponse(BaseModel):
    """Texto extraído localmente de um documento privado (sem URL pública)."""

    id: UUID
    filename: str
    content_type: str
    extracted_text: str
    char_count: int
