"""Serviço de documentos profissionais privados (Issue #37).

Coordena validação de arquivo, gravação atômica em disco privado, extração
isolada de texto e persistência com isolamento estrito por usuário.
"""

import logging
import os
from pathlib import Path
import tempfile
from uuid import UUID, uuid4

from config.settings import Settings
from app.models.document import Document, DocumentType, DocumentValidationError
from app.repositories.document_repository import DocumentRepository
from app.security.file_validation import (
    FileValidationError,
    build_storage_path,
    extract_text_safely,
    resolve_safe_storage_path,
    sanitize_filename,
    validate_file,
)


_logger = logging.getLogger(__name__)


class DocumentServiceError(RuntimeError):
    """Erro inesperado no serviço de documentos."""


class DocumentService:
    """Lógica de negócio para upload, listagem, substituição, leitura e exclusão."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._max_size = settings.document_max_upload_size
        self._storage_base = settings.document_storage_path
        raw_exts = settings.document_allowed_extensions or ".pdf,.docx"
        self._allowed_extensions = frozenset(
            ext.strip().lower() for ext in raw_exts.split(",") if ext.strip()
        )
        self._repository = DocumentRepository()
        self._ensure_storage_dir()

    def _ensure_storage_dir(self) -> None:
        try:
            Path(self._storage_base).mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise DocumentServiceError(
                "Não foi possível preparar o diretório de armazenamento de documentos."
            ) from error

    def _save_file_atomic(
        self,
        user_id: UUID,
        document_id: UUID,
        safe_filename: str,
        content: bytes,
    ) -> str:
        """Grava atomicamente via arquivo temporário + os.replace()."""
        storage_path = build_storage_path(str(user_id), str(document_id), safe_filename)
        full_path = resolve_safe_storage_path(self._storage_base, storage_path)
        full_path.parent.mkdir(parents=True, exist_ok=True)

        tmp_path: str | None = None
        try:
            fd, tmp_path = tempfile.mkstemp(dir=str(full_path.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
            except Exception:
                raise
            os.replace(tmp_path, full_path)
            tmp_path = None
        except OSError as error:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise DocumentServiceError(
                "Falha ao gravar o arquivo no armazenamento privado."
            ) from error
        return storage_path

    def _delete_file(self, storage_path: str) -> None:
        try:
            full_path = resolve_safe_storage_path(self._storage_base, storage_path)
            full_path.unlink(missing_ok=True)
        except (OSError, FileValidationError):
            _logger.warning("Não foi possível remover arquivo do armazenamento privado.")

    def resolve_document_file_path(
        self, session, user_id: UUID, document_id: UUID
    ) -> tuple[Document, Path] | None:
        document = self._repository.get_by_id(session, user_id, document_id)
        if document is None:
            return None
        storage_path = self._repository.get_storage_path(session, user_id, document_id)
        if not storage_path:
            return None
        full_path = resolve_safe_storage_path(self._storage_base, storage_path)
        if not full_path.is_file():
            return None
        return document, full_path

    def upload_document(
        self,
        *,
        session,
        user_id: UUID,
        filename: str,
        content: bytes,
        document_type: str = "document",
    ) -> Document:
        """Valida tipo, extensão, MIME real e conteúdo antes de gravar."""
        try:
            parsed_type = DocumentType(document_type)
        except (ValueError, TypeError):
            raise FileValidationError(
                "Tipo de documento inválido. Use 'curriculum' ou 'document'."
            ) from None

        _ext, mime_type = validate_file(
            filename,
            content,
            max_size=self._max_size,
            allowed_extensions=self._allowed_extensions,
        )
        safe_filename = sanitize_filename(filename)
        document_id = uuid4()
        storage_path = self._save_file_atomic(user_id, document_id, safe_filename, content)

        try:
            document = Document.create(
                user_id=user_id,
                filename=safe_filename,
                content_type=mime_type,
                file_size=len(content),
                storage_path=storage_path,
                document_type=parsed_type,
                document_id=document_id,
            )
            saved = self._repository.save(session, document)
        except (DocumentValidationError, Exception):
            self._delete_file(storage_path)
            raise

        _logger.info(
            "Documento privado enviado (usuario=%s, doc_id=%s, tipo=%s, bytes=%d).",
            user_id,
            saved.id,
            saved.document_type.value,
            saved.file_size,
        )
        return saved

    def list_documents(
        self, session, user_id: UUID, offset: int = 0, limit: int = 50
    ) -> tuple[list[Document], int]:
        return self._repository.list_by_user(session, user_id, offset=offset, limit=limit)

    def get_document(
        self, session, user_id: UUID, document_id: UUID
    ) -> Document | None:
        return self._repository.get_by_id(session, user_id, document_id)

    def get_document_storage_path(
        self, session, user_id: UUID, document_id: UUID
    ) -> str | None:
        return self._repository.get_storage_path(session, user_id, document_id)

    def replace_document(
        self,
        *,
        session,
        user_id: UUID,
        document_id: UUID,
        filename: str,
        content: bytes,
    ) -> Document | None:
        current = self._repository.get_by_id(session, user_id, document_id)
        if current is None:
            return None

        _ext, mime_type = validate_file(
            filename,
            content,
            max_size=self._max_size,
            allowed_extensions=self._allowed_extensions,
        )
        safe_filename = sanitize_filename(filename)
        next_version = current.version + 1
        versioned_filename = f"v{next_version}_{safe_filename}"
        new_storage_path = self._save_file_atomic(
            user_id, document_id, versioned_filename, content
        )

        try:
            updated = current.with_updated_metadata(
                filename=safe_filename,
                content_type=mime_type,
                file_size=len(content),
                storage_path=new_storage_path,
            )
            saved = self._repository.save(session, updated)
        except Exception:
            self._delete_file(new_storage_path)
            raise

        old_storage_path = current.storage_path
        if old_storage_path and old_storage_path != new_storage_path:
            self._delete_file(old_storage_path)

        _logger.info(
            "Documento privado substituído (usuario=%s, doc_id=%s, versao=%d).",
            user_id,
            saved.id,
            saved.version,
        )
        return saved

    def delete_document(
        self,
        *,
        session,
        user_id: UUID,
        document_id: UUID,
    ) -> bool:
        document = self._repository.get_by_id(session, user_id, document_id)
        if document is None:
            return False

        storage_path = document.storage_path
        deleted = self._repository.delete(session, user_id, document_id)
        if deleted and storage_path:
            self._delete_file(storage_path)
            _logger.info(
                "Documento privado excluído (usuario=%s, doc_id=%s).",
                user_id,
                document_id,
            )
        return deleted

    def extract_document_text(
        self,
        *,
        session,
        user_id: UUID,
        document_id: UUID,
    ) -> tuple[Document, str] | None:
        """Extrai texto localmente sem enviar a provedores externos nem logar conteúdo."""
        resolved = self.resolve_document_file_path(session, user_id, document_id)
        if resolved is None:
            return None
        document, full_path = resolved
        content = full_path.read_bytes()
        text = extract_text_safely(content, document.content_type)
        return document, text

    def get_config(self) -> dict:
        return {
            "max_upload_size_bytes": self._max_size,
            "max_upload_size_mb": max(1, self._max_size // (1024 * 1024)),
            "allowed_extensions": sorted(self._allowed_extensions),
        }
