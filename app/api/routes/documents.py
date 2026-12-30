"""Rotas autenticadas para gerenciamento privado de documentos profissionais (Issue #37).

Todos os endpoints exigem autenticação. Mutações exigem CSRF.
O ID do usuário vem exclusivamente da identidade autenticada.
"""

from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.schemas.documents import (
    DocumentConfigResponse,
    DocumentDeleteResult,
    DocumentListResponse,
    DocumentReplaceResult,
    DocumentResponse,
    DocumentTextResponse,
    DocumentUploadResult,
)
from app.security.file_validation import FileValidationError
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.document_service import DocumentService, DocumentServiceError

router = APIRouter(prefix="/me/documents", tags=["documentos privados"])


def _get_service(request: Request) -> DocumentService:
    settings = request.app.state.settings
    return DocumentService(settings)


def _parse_document_id(document_id: str) -> UUID:
    try:
        return UUID(document_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="ID do documento inválido.",
        ) from None


def _document_response(document) -> DocumentResponse:
    return DocumentResponse(
        id=document.id,
        user_id=document.user_id,
        filename=document.filename,
        content_type=document.content_type,
        file_size=document.file_size,
        document_type=document.document_type.value,
        version=document.version,
        uploaded_at=document.created_at,
        updated_at=document.updated_at,
    )


@router.get("/config", response_model=DocumentConfigResponse, status_code=status.HTTP_200_OK)
def get_upload_config(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> DocumentConfigResponse:
    """Retorna configurações públicas de upload (limite, extensões permitidas)."""
    service = _get_service(request)
    config = service.get_config()
    return DocumentConfigResponse(
        max_upload_size_bytes=config["max_upload_size_bytes"],
        allowed_extensions=config["allowed_extensions"],
        max_upload_size_mb=config["max_upload_size_mb"],
    )


@router.post("", response_model=DocumentUploadResult, status_code=status.HTTP_201_CREATED)
def upload_document(
    request: Request,
    file: UploadFile = File(...),
    document_type: str = Form(default="document"),
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> DocumentUploadResult:
    """Faz upload de um documento profissional privado."""
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Nome do arquivo é obrigatório.",
        )

    service = _get_service(request)
    max_size = request.app.state.settings.document_max_upload_size
    try:
        # Lê no máximo max_size + 1 bytes para evitar abuso de memória.
        content = file.file.read(max_size + 1)
        document = service.upload_document(
            session=session,
            user_id=principal.user.id,
            filename=file.filename,
            content=content,
            document_type=document_type,
        )
    except FileValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    except DocumentServiceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None

    return DocumentUploadResult(
        id=document.id,
        filename=document.filename,
        content_type=document.content_type,
        file_size=document.file_size,
        document_type=document.document_type.value,
        version=document.version,
        uploaded_at=document.created_at,
    )


@router.get("", response_model=DocumentListResponse, status_code=status.HTTP_200_OK)
def list_documents(
    request: Request,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> DocumentListResponse:
    """Lista os documentos privados do usuário autenticado."""
    service = _get_service(request)
    items, total = service.list_documents(session, principal.user.id, offset=offset, limit=limit)
    return DocumentListResponse(
        items=[_document_response(d) for d in items],
        offset=offset,
        limit=limit,
        total=total,
    )


@router.get("/{document_id}", response_model=DocumentResponse, status_code=status.HTTP_200_OK)
def get_document(
    document_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> DocumentResponse:
    """Retorna os metadados de um documento do usuário autenticado."""
    doc_id = _parse_document_id(document_id)
    service = _get_service(request)
    document = service.get_document(session, principal.user.id, doc_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Documento não encontrado.")
    return _document_response(document)


@router.get("/{document_id}/download", status_code=status.HTTP_200_OK)
def download_document(
    document_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
):
    """Faz download autenticado e privado (sem URL pública nem cache)."""
    doc_id = _parse_document_id(document_id)
    service = _get_service(request)
    try:
        resolved = service.resolve_document_file_path(session, principal.user.id, doc_id)
    except FileValidationError:
        raise HTTPException(status_code=404, detail="Arquivo não encontrado no armazenamento.")

    if resolved is None:
        raise HTTPException(status_code=404, detail="Documento não encontrado.")
    document, full_path = resolved

    return FileResponse(
        path=str(full_path),
        media_type=document.content_type,
        filename=document.filename,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Content-Disposition": f'attachment; filename="{document.filename}"',
        },
    )


@router.get(
    "/{document_id}/text",
    response_model=DocumentTextResponse,
    status_code=status.HTTP_200_OK,
)
def extract_document_text(
    document_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> DocumentTextResponse:
    """Retorna texto extraído localmente, sem logs nem envio externo."""
    doc_id = _parse_document_id(document_id)
    service = _get_service(request)
    try:
        result = service.extract_document_text(
            session=session,
            user_id=principal.user.id,
            document_id=doc_id,
        )
    except FileValidationError:
        raise HTTPException(status_code=404, detail="Documento não encontrado.")

    if result is None:
        raise HTTPException(status_code=404, detail="Documento não encontrado.")
    document, extracted_text = result
    return DocumentTextResponse(
        id=document.id,
        filename=document.filename,
        content_type=document.content_type,
        extracted_text=extracted_text,
        char_count=len(extracted_text),
    )


@router.put(
    "/{document_id}",
    response_model=DocumentReplaceResult,
    status_code=status.HTTP_200_OK,
)
def replace_document(
    document_id: str,
    request: Request,
    file: UploadFile = File(...),
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> DocumentReplaceResult:
    """Substitui o conteúdo de um documento existente preservando a segurança."""
    doc_id = _parse_document_id(document_id)
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Nome do arquivo é obrigatório.",
        )

    service = _get_service(request)
    max_size = request.app.state.settings.document_max_upload_size
    try:
        content = file.file.read(max_size + 1)
        document = service.replace_document(
            session=session,
            user_id=principal.user.id,
            document_id=doc_id,
            filename=file.filename,
            content=content,
        )
    except FileValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    except DocumentServiceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None

    if document is None:
        raise HTTPException(status_code=404, detail="Documento não encontrado.")

    return DocumentReplaceResult(
        id=document.id,
        filename=document.filename,
        content_type=document.content_type,
        file_size=document.file_size,
        version=document.version,
        updated_at=document.updated_at,
    )


@router.delete(
    "/{document_id}",
    response_model=DocumentDeleteResult,
    status_code=status.HTTP_200_OK,
)
def delete_document(
    document_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> DocumentDeleteResult:
    """Exclui um documento privado do usuário autenticado."""
    doc_id = _parse_document_id(document_id)
    service = _get_service(request)
    document = service.get_document(session, principal.user.id, doc_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Documento não encontrado.")

    deleted = service.delete_document(
        session=session, user_id=principal.user.id, document_id=doc_id
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Documento não encontrado.")

    return DocumentDeleteResult(
        id=document.id,
        filename=document.filename,
        deleted_at=document.updated_at,
    )
