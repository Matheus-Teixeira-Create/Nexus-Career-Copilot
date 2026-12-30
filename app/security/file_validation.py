"""Validação segura de arquivos enviados para a área privada (Issue #37).

Valida extensão, tipo MIME real (magic bytes e estrutura OOXML para DOCX),
tamanho, nomes reservados e protege contra path traversal e zip bombs.
Nunca registra conteúdo de documentos em logs.
"""

import io
from pathlib import Path, PurePosixPath
import re
from typing import Final
import xml.etree.ElementTree as ET
import zipfile

_MAGIC_PDF: Final[bytes] = b"%PDF-"
_MAGIC_ZIP: Final[bytes] = b"PK\x03\x04"

_ALLOWED_EXTENSIONS: Final[frozenset[str]] = frozenset({".pdf", ".docx"})
_DOCX_MIME: Final[str] = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
_PDF_MIME: Final[str] = "application/pdf"

DEFAULT_MAX_UPLOAD_SIZE: Final[int] = 10 * 1024 * 1024
_MAX_DOCX_UNCOMPRESSED_SIZE: Final[int] = 25 * 1024 * 1024
_MAX_DOCX_ENTRIES: Final[int] = 200
_MAX_EXTRACTED_TEXT_CHARS: Final[int] = 100_000

_RESERVED_NAMES: Final[frozenset[str]] = frozenset({
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
})

_PDF_SUSPICIOUS_PATTERNS: Final[tuple[bytes, ...]] = (
    b"/JavaScript",
    b"/JS",
    b"/Launch",
    b"/EmbeddedFile",
)


class FileValidationError(ValueError):
    """Erro de validação de arquivo enviado pelo usuário."""


def sanitize_filename(filename: str) -> str:
    """Remove diretórios (POSIX e Windows) e caracteres perigosos."""
    if not filename or not filename.strip():
        raise FileValidationError("Nome do arquivo não pode estar vazio.")
    if "\x00" in filename:
        raise FileValidationError("Nome do arquivo contém caracteres inválidos.")

    normalized_slashes = filename.replace("\\", "/")
    base = PurePosixPath(normalized_slashes).name
    if not base or base in {".", ".."}:
        raise FileValidationError("Nome do arquivo inválido.")

    sanitized = "".join(
        ch if ch.isalnum() or ch in {" ", "-", "_", "."} else "_"
        for ch in base
    ).strip()

    sanitized = sanitized.strip(".")
    if not sanitized:
        raise FileValidationError("Nome do arquivo inválido após sanitização.")

    name_without_ext = sanitized.rsplit(".", 1)[0].upper()
    if name_without_ext in _RESERVED_NAMES:
        raise FileValidationError("Nome de arquivo reservado não é permitido.")

    if len(sanitized) > 200:
        if "." in sanitized:
            stem, ext = sanitized.rsplit(".", 1)
            sanitized = f"{stem[: 199 - len(ext)]}.{ext}"
        else:
            sanitized = sanitized[:200]

    return sanitized


def allowed_extension(
    filename: str, allowed_extensions: frozenset[str] | None = None
) -> str:
    """Valida a extensão do arquivo e a retorna normalizada (com ponto)."""
    extensions = allowed_extensions or _ALLOWED_EXTENSIONS
    dot_index = filename.rfind(".")
    if dot_index <= 0 or dot_index == len(filename) - 1:
        raise FileValidationError("Arquivo sem extensão não é permitido.")
    ext = filename[dot_index:].lower()
    if ext not in extensions:
        raise FileValidationError(
            f"Extensão '{ext}' não permitida. Use: {', '.join(sorted(extensions))}."
        )
    return ext


def _validate_docx_structure(content: bytes) -> None:
    """Garante que o DOCX é um OOXML válido sem zip bomb nem traversal."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_DOCX_ENTRIES:
                raise FileValidationError("Arquivo DOCX excede o limite estrutural.")
            total_uncompressed = 0
            names: set[str] = set()
            for info in infos:
                name = info.filename.replace("\\", "/")
                if name.startswith("/") or ".." in PurePosixPath(name).parts:
                    raise FileValidationError("Arquivo DOCX contém caminhos inválidos.")
                total_uncompressed += info.file_size
                if total_uncompressed > _MAX_DOCX_UNCOMPRESSED_SIZE:
                    raise FileValidationError("Arquivo DOCX excede o tamanho seguro.")
                names.add(name)
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise FileValidationError(
                    "O conteúdo do arquivo não corresponde a um DOCX válido."
                )
    except FileValidationError:
        raise
    except (zipfile.BadZipFile, OSError, ValueError):
        raise FileValidationError(
            "O conteúdo do arquivo não corresponde a um DOCX válido."
        ) from None


def _validate_pdf_structure(content: bytes) -> None:
    """Rejeita PDFs com diretivas ativas potencialmente maliciosas."""
    lowered_sample = content
    for marker in _PDF_SUSPICIOUS_PATTERNS:
        if marker in lowered_sample:
            raise FileValidationError(
                "O arquivo PDF contém recursos ativos não permitidos por segurança."
            )


def detect_mime_by_magic(content: bytes) -> str:
    """Detecta o tipo MIME real pelas assinaturas de magic bytes."""
    if content.startswith(_MAGIC_PDF):
        return _PDF_MIME
    if content.startswith(_MAGIC_ZIP):
        return _DOCX_MIME
    raise FileValidationError("Tipo de arquivo não reconhecido pelo conteúdo.")


def validate_file(
    filename: str,
    content: bytes,
    max_size: int = DEFAULT_MAX_UPLOAD_SIZE,
    allowed_extensions: frozenset[str] | None = None,
) -> tuple[str, str]:
    """Valida nome, extensão, tamanho, MIME real e estrutura do conteúdo."""
    safe_name = sanitize_filename(filename)
    ext = allowed_extension(safe_name, allowed_extensions)

    if len(content) == 0:
        raise FileValidationError("Arquivo vazio não é permitido.")
    if len(content) > max_size:
        max_mb = max(1, max_size // (1024 * 1024))
        raise FileValidationError(f"Arquivo excede o limite de {max_mb} MB.")

    mime_type = detect_mime_by_magic(content)

    if ext == ".pdf":
        if mime_type != _PDF_MIME:
            raise FileValidationError("O conteúdo do arquivo não corresponde a um PDF válido.")
        _validate_pdf_structure(content)
    elif ext == ".docx":
        if mime_type != _DOCX_MIME:
            raise FileValidationError("O conteúdo do arquivo não corresponde a um DOCX válido.")
        _validate_docx_structure(content)

    return ext, mime_type


def build_storage_path(
    user_id: str,
    document_id: str,
    safe_filename: str,
) -> str:
    """Constrói o caminho RELATIVO de armazenamento privado do arquivo.

    Isola fisicamente por ``user_id`` e evita colisões por ``document_id``.
    """
    return str(PurePosixPath(str(user_id)) / f"{document_id}_{safe_filename}")


def resolve_safe_storage_path(base_storage_path: str, relative_path: str) -> Path:
    """Resolve o caminho completo garantindo que permaneça dentro do diretório base."""
    base_dir = Path(base_storage_path).resolve()
    rel = relative_path.replace("\\", "/")
    if rel.startswith("/") or ".." in PurePosixPath(rel).parts:
        raise FileValidationError("Caminho de armazenamento inválido.")
    target = (base_dir / rel).resolve()
    if not target.is_relative_to(base_dir):
        raise FileValidationError("Acesso fora do diretório privado bloqueado.")
    return target


def extract_text_safely(content: bytes, content_type: str) -> str:
    """Extrai texto localmente sem enviar dados para serviços externos nem logar."""
    if content_type == _DOCX_MIME:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                xml_bytes = zf.read("word/document.xml")
            if len(xml_bytes) > _MAX_DOCX_UNCOMPRESSED_SIZE:
                return ""
            root = ET.fromstring(xml_bytes)
            texts = [node.text for node in root.iter() if node.tag.endswith("}t") and node.text]
            return " ".join(texts)[:_MAX_EXTRACTED_TEXT_CHARS].strip()
        except Exception:
            return ""
    if content_type == _PDF_MIME:
        # Extração best-effort de literais textuais entre parênteses em PDFs simples.
        matches = re.findall(rb"\(([^()\\]{2,200})\)", content)
        decoded: list[str] = []
        for raw in matches:
            try:
                text = raw.decode("latin-1").strip()
            except Exception:
                continue
            if any(ch.isalpha() for ch in text):
                decoded.append(text)
        return " ".join(decoded)[:_MAX_EXTRACTED_TEXT_CHARS].strip()
    return ""
