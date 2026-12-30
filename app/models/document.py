"""Modelos de domínio para documentos profissionais privados."""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4


class DocumentType(str, Enum):
    """Tipos de documento profissional aceitos."""
    CURRICULUM = "curriculum"
    DOCUMENT = "document"


class DocumentValidationError(ValueError):
    """Dados inválidos em um documento profissional."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class Document:
    """Representa um documento profissional privado de um usuário."""

    id: UUID
    user_id: UUID
    filename: str
    content_type: str
    file_size: int
    storage_path: str
    document_type: DocumentType
    version: int
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.id, UUID):
            raise DocumentValidationError("id do documento deve ser UUID.")
        if not isinstance(self.user_id, UUID):
            raise DocumentValidationError("user_id deve ser UUID.")
        if not isinstance(self.filename, str) or not self.filename.strip():
            raise DocumentValidationError("filename deve ser uma string não vazia.")
        if not isinstance(self.content_type, str) or not self.content_type.strip():
            raise DocumentValidationError("content_type deve ser uma string não vazia.")
        if not isinstance(self.file_size, int) or self.file_size <= 0:
            raise DocumentValidationError("file_size deve ser um inteiro positivo.")
        if not isinstance(self.storage_path, str) or not self.storage_path.strip():
            raise DocumentValidationError("storage_path deve ser uma string não vazia.")
        try:
            DocumentType(self.document_type)
        except (ValueError, TypeError):
            raise DocumentValidationError("Tipo de documento inválido.")
        if not isinstance(self.storage_path, str) or not self.storage_path.strip():
            raise DocumentValidationError("storage_path deve ser uma string não vazia.")

    def with_updated_metadata(
        self,
        *,
        filename: str | None = None,
        content_type: str | None = None,
        file_size: int | None = None,
        storage_path: str | None = None,
    ) -> "Document":
        """Retorna uma cópia com metadados atualizados e versão incrementada."""
        return replace(
            self,
            filename=filename if filename is not None else self.filename,
            content_type=content_type if content_type is not None else self.content_type,
            file_size=file_size if file_size is not None else self.file_size,
            storage_path=storage_path if storage_path is not None else self.storage_path,
            version=self.version + 1,
            updated_at=_utc_now(),
        )

    @classmethod
    def create(
        cls,
        *,
        user_id: UUID,
        filename: str,
        content_type: str,
        file_size: int,
        storage_path: str,
        document_type: DocumentType = DocumentType.DOCUMENT,
        document_id: UUID | None = None,
    ) -> "Document":
        """Cria uma nova instância de Document."""
        return cls(
            id=document_id if document_id is not None else uuid4(),
            user_id=user_id,
            filename=filename,
            content_type=content_type,
            file_size=file_size,
            storage_path=storage_path,
            document_type=document_type,
            version=1,
            created_at=_utc_now(),
            updated_at=_utc_now(),
        )
