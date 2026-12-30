"""Persistência e conversão de documentos profissionais privados."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import DocumentORM, DocumentVersionORM
from app.models.document import Document, DocumentType


class DocumentRepository:
    """Operações de banco para documentos profissionais privados.

    Todas as consultas filtram por ``user_id`` para garantir isolamento
    completo entre usuários.
    """

    def get_by_id(
        self, session: Session, user_id: UUID, document_id: UUID
    ) -> Document | None:
        row = session.scalar(
            select(DocumentORM).where(
                DocumentORM.id == document_id,
                DocumentORM.user_id == user_id,
            )
        )
        return self._to_domain(row) if row else None

    def list_by_user(
        self, session: Session, user_id: UUID, offset: int = 0, limit: int = 50
    ) -> tuple[list[Document], int]:
        total = session.scalar(
            select(func.count(DocumentORM.id)).where(DocumentORM.user_id == user_id)
        ) or 0

        rows = session.scalars(
            select(DocumentORM)
            .where(DocumentORM.user_id == user_id)
            .order_by(DocumentORM.uploaded_at.desc(), DocumentORM.id)
            .offset(offset)
            .limit(limit)
        )
        return [self._to_domain(row) for row in rows], int(total)

    def save(self, session: Session, document: Document) -> Document:
        row = session.get(DocumentORM, document.id)
        now = datetime.now(timezone.utc)
        if row is None:
            row = DocumentORM(
                id=document.id,
                user_id=document.user_id,
                filename=document.filename,
                content_type=document.content_type,
                file_size=document.file_size,
                storage_path=document.storage_path,
                document_type=document.document_type.value,
                version=1,
                uploaded_at=document.created_at or now,
                updated_at=document.updated_at,
            )
            session.add(row)
        else:
            if row.user_id != document.user_id:
                raise ValueError("O documento não pertence ao usuário informado.")
            version_row = DocumentVersionORM(
                document_id=row.id,
                filename=row.filename,
                content_type=row.content_type,
                file_size=row.file_size,
                storage_path=row.storage_path,
                version=row.version,
                replaced_at=now,
            )
            session.add(version_row)
            row.filename = document.filename
            row.content_type = document.content_type
            row.file_size = document.file_size
            row.storage_path = document.storage_path
            row.document_type = document.document_type.value
            row.version = document.version
            row.updated_at = document.updated_at
        session.flush()
        return self._to_domain(row)

    def delete(self, session: Session, user_id: UUID, document_id: UUID) -> bool:
        row = session.scalar(
            select(DocumentORM).where(
                DocumentORM.id == document_id,
                DocumentORM.user_id == user_id,
            )
        )
        if row is None:
            return False
        session.delete(row)
        session.flush()
        return True

    def get_storage_path(
        self, session: Session, user_id: UUID, document_id: UUID
    ) -> str | None:
        """Retorna o caminho relativo de armazenamento (uso interno apenas)."""
        return session.scalar(
            select(DocumentORM.storage_path).where(
                DocumentORM.id == document_id,
                DocumentORM.user_id == user_id,
            )
        )

    @staticmethod
    def _to_domain(row: DocumentORM) -> Document:
        return Document(
            id=row.id,
            user_id=row.user_id,
            filename=row.filename,
            content_type=row.content_type,
            file_size=row.file_size,
            storage_path=row.storage_path,
            document_type=DocumentType(row.document_type),
            version=row.version,
            created_at=row.uploaded_at,
            updated_at=row.updated_at,
        )
