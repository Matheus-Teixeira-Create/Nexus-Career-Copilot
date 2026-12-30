"""Testes completos de documentos profissionais privados (Issue #37)."""

import io
import logging
import secrets
from uuid import UUID, uuid4
import zipfile

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select

from app.api.dependencies import get_db_session
from app.db.models import UserORM
from app.db.session import create_database_engine, create_session_factory
from app.main import create_app
from app.models.document import Document, DocumentType, DocumentValidationError
from app.security.file_validation import (
    FileValidationError,
    build_storage_path,
    detect_mime_by_magic,
    extract_text_safely,
    resolve_safe_storage_path,
    sanitize_filename,
    validate_file,
)
from config.settings import Settings


def _make_valid_docx(text: str = "Engenheira Python com experiencia em FastAPI") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )
    return buf.getvalue()


def _make_fake_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("evil.exe", b"not-a-docx")
    return buf.getvalue()


def _make_client(database_engine, storage_path: str):
    factory = create_session_factory(database_engine)
    app = create_app(
        Settings(
            app_env="test",
            jwt_secret_key=secrets.token_urlsafe(48),
            document_storage_path=storage_path,
            document_max_upload_size=2 * 1024 * 1024,
        )
    )

    def override_session():
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_session
    return TestClient(app), factory


def _register_and_login(client: TestClient, factory, email: str) -> tuple[UUID, dict]:
    password = "StrongPassword123!"
    reg = client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": "Pessoa Teste",
            "display_name": "Teste",
        },
    )
    assert reg.status_code == 202
    with factory() as session:
        user = session.scalar(select(UserORM).where(UserORM.email == email))
        user.email_verified = True
        session.commit()
        user_id = user.id
    login = client.post("/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    return user_id, {"X-CSRF-Token": client.cookies.get("csrf_token")}


# ---------------------------------------------------------------------------
# Unit: domain model & file validation
# ---------------------------------------------------------------------------

def test_document_create_and_update():
    doc = Document.create(
        user_id=uuid4(),
        filename="curriculo.pdf",
        content_type="application/pdf",
        file_size=1234,
        storage_path="abc/def_curriculo.pdf",
        document_type=DocumentType.CURRICULUM,
    )
    assert doc.version == 1
    updated = doc.with_updated_metadata(filename="novo.pdf", file_size=2000)
    assert updated.version == 2
    assert updated.filename == "novo.pdf"
    assert updated.content_type == doc.content_type


def test_document_validation_empty_filename():
    with pytest.raises(DocumentValidationError):
        Document.create(
            user_id=uuid4(),
            filename="",
            content_type="application/pdf",
            file_size=100,
            storage_path="abc/file.pdf",
        )


def test_sanitize_filename_traversal_posix_and_windows():
    assert sanitize_filename("../../../etc/passwd") == "passwd"
    assert sanitize_filename(r"..\..\secret\curriculo.pdf") == "curriculo.pdf"
    assert sanitize_filename("meu currículo v2.pdf") == "meu currículo v2.pdf"
    with pytest.raises(FileValidationError):
        sanitize_filename("CON.pdf")
    with pytest.raises(FileValidationError):
        sanitize_filename("evil\x00.pdf")


def test_validate_pdf_and_docx_and_reject_malicious():
    ext, mime = validate_file("cv.pdf", b"%PDF-1.4\n(Curriculo Maria)\n%%EOF")
    assert (ext, mime) == (".pdf", "application/pdf")

    docx_bytes = _make_valid_docx("Experiencia backend")
    ext2, mime2 = validate_file("cv.docx", docx_bytes)
    assert ext2 == ".docx"
    assert "wordprocessingml" in mime2

    # ZIP comum renomeado para .docx deve ser rejeitado.
    with pytest.raises(FileValidationError):
        validate_file("fake.docx", _make_fake_zip())

    # PDF com JavaScript ativo deve ser rejeitado.
    with pytest.raises(FileValidationError):
        validate_file("evil.pdf", b"%PDF-1.4\n/JavaScript (alert(1))\n%%EOF")

    # Vazio, tamanho excedido, extensão incompatível e sem extensão.
    with pytest.raises(FileValidationError):
        validate_file("empty.pdf", b"")
    with pytest.raises(FileValidationError):
        validate_file("big.pdf", b"%PDF-" + b"x" * (3 * 1024 * 1024), max_size=2 * 1024 * 1024)
    with pytest.raises(FileValidationError):
        validate_file("fake.pdf", docx_bytes)
    with pytest.raises(FileValidationError):
        validate_file("noext", b"%PDF-1.4")


def test_detect_mime_and_storage_path_safety(tmp_path):
    assert detect_mime_by_magic(b"%PDF-1.7") == "application/pdf"
    with pytest.raises(FileValidationError):
        detect_mime_by_magic(b"random")

    rel = build_storage_path("user-1", "doc-1", "curriculo.pdf")
    assert rel == "user-1/doc-1_curriculo.pdf"
    resolved = resolve_safe_storage_path(str(tmp_path), rel)
    assert resolved.is_relative_to(tmp_path.resolve())

    with pytest.raises(FileValidationError):
        resolve_safe_storage_path(str(tmp_path), "../../escape.pdf")

    extracted = extract_text_safely(
        _make_valid_docx("Maria Silva Python"),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert "Maria Silva Python" in extracted


# ---------------------------------------------------------------------------
# Integration: API, isolation, security, replace, delete, text extraction
# ---------------------------------------------------------------------------

def test_documents_api_full_lifecycle_and_security(database_engine, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    storage_dir = str(tmp_path / "docs")
    client, factory = _make_client(database_engine, storage_dir)

    # Sem autenticação -> 401.
    assert client.get("/me/documents").status_code == 401
    assert client.get("/me/documents/config").status_code == 401

    _ua, headers_a = _register_and_login(client, factory, "doc-a@example.com")

    # Config pública autenticada.
    cfg = client.get("/me/documents/config")
    assert cfg.status_code == 200
    assert cfg.json()["max_upload_size_mb"] == 2

    # Upload DOCX válido como currículo.
    secret_phrase = "SEGREDOPESSOAL-EXPERIENCIA-ALFA"
    docx_bytes = _make_valid_docx(secret_phrase)
    # Sem CSRF -> 403.
    no_csrf = client.post(
        "/me/documents",
        files={"file": ("cv.docx", docx_bytes, "application/octet-stream")},
        data={"document_type": "curriculum"},
    )
    assert no_csrf.status_code == 403

    up = client.post(
        "/me/documents",
        files={"file": ("curriculo.docx", docx_bytes, "application/octet-stream")},
        data={"document_type": "curriculum"},
        headers=headers_a,
    )
    assert up.status_code == 201
    doc_id = up.json()["id"]
    assert up.json()["document_type"] == "curriculum"
    assert "storage_path" not in up.json()

    # Listagem e detalhe.
    listed = client.get("/me/documents")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == doc_id

    # Download autenticado com headers privados e sem cache.
    dl = client.get(f"/me/documents/{doc_id}/download")
    assert dl.status_code == 200
    assert dl.headers.get("x-content-type-options") == "nosniff"
    assert "private" in dl.headers.get("cache-control", "")
    assert "no-store" in dl.headers.get("cache-control", "")

    # Extração isolada de texto (não deve aparecer em logs).
    txt = client.get(f"/me/documents/{doc_id}/text")
    assert txt.status_code == 200
    assert secret_phrase in txt.json()["extracted_text"]
    assert secret_phrase not in caplog.text

    # Rejeita arquivo malicioso / inválido.
    bad = client.post(
        "/me/documents",
        files={"file": ("bad.docx", _make_fake_zip(), "application/octet-stream")},
        headers=headers_a,
    )
    assert bad.status_code == 422

    # Substituição por PDF incrementa versão.
    rep = client.put(
        f"/me/documents/{doc_id}",
        files={
            "file": (
                "curriculo_v2.pdf",
                b"%PDF-1.4\n(Curriculo Novo)\n%%EOF",
                "application/pdf",
            )
        },
        headers=headers_a,
    )
    assert rep.status_code == 200
    assert rep.json()["version"] == 2
    assert rep.json()["filename"] == "curriculo_v2.pdf"

    # Isolamento: usuário B não vê, não baixa, não lê texto, não substitui, não exclui.
    client.cookies.clear()
    _ub, headers_b = _register_and_login(client, factory, "doc-b@example.com")
    assert client.get("/me/documents").json()["total"] == 0
    assert client.get(f"/me/documents/{doc_id}").status_code == 404
    assert client.get(f"/me/documents/{doc_id}/download").status_code == 404
    assert client.get(f"/me/documents/{doc_id}/text").status_code == 404
    assert client.put(
        f"/me/documents/{doc_id}",
        files={"file": ("hack.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")},
        headers=headers_b,
    ).status_code == 404
    assert client.delete(f"/me/documents/{doc_id}", headers=headers_b).status_code == 404

    # Volta para usuário A e exclui documento (remove arquivo do disco).
    client.cookies.clear()
    client.post(
        "/auth/login",
        json={"email": "doc-a@example.com", "password": "StrongPassword123!"},
    )
    csrf_a = {"X-CSRF-Token": client.cookies.get("csrf_token")}
    deleted = client.delete(f"/me/documents/{doc_id}", headers=csrf_a)
    assert deleted.status_code == 200
    assert client.get("/me/documents").json()["total"] == 0
    assert list((tmp_path / "docs").rglob("*.pdf")) == []


def test_issue_37_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_file = tmp_path / "mig37.sqlite3"
    url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "i7j8k9l0m1n2")
    engine = create_database_engine(url)
    tables = inspect(engine).get_table_names()
    assert "user_documents" in tables
    assert "document_versions" in tables
    engine.dispose()

    command.downgrade(cfg, "h60a1b2c3d4e")
    engine = create_database_engine(url)
    tables = inspect(engine).get_table_names()
    assert "user_documents" not in tables
    assert "document_versions" not in tables
    engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_database_engine(url)
    tables = inspect(engine).get_table_names()
    assert "user_documents" in tables
    assert "document_versions" in tables
    engine.dispose()
