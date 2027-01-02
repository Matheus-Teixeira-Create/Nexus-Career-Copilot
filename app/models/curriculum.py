"""Modelos de domínio para criação conversacional de currículo (Issue #38)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import io
from typing import Any
from uuid import UUID
from xml.sax.saxutils import escape
import zipfile

from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import CriteriaValidationError
from app.models.user_preference import AssistantMessage


class CurriculumValidationError(ValueError):
    """Indica dados inválidos no rascunho ou versão de currículo."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_text(value: Any, *, max_length: int = 2000) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise CurriculumValidationError("Campo textual inválido.")
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        raise CurriculumValidationError(f"Texto excede o limite de {max_length} caracteres.")
    return cleaned


def _clean_list(values: Any, *, max_items: int = 40, max_item_length: int = 160) -> tuple[str, ...]:
    if values is None:
        return ()
    if isinstance(values, str) or not isinstance(values, (list, tuple)):
        raise CurriculumValidationError("Lista de itens inválida.")
    result: list[str] = []
    seen: set[str] = set()
    for raw in values[:max_items]:
        item = _clean_text(raw, max_length=max_item_length)
        if item and item.casefold() not in seen:
            result.append(item)
            seen.add(item.casefold())
    return tuple(result)


def _clean_dict_list(
    values: Any,
    *,
    allowed_keys: frozenset[str],
    required_key: str,
    max_items: int = 20,
) -> tuple[dict[str, Any], ...]:
    if values is None:
        return ()
    if not isinstance(values, (list, tuple)):
        raise CurriculumValidationError("Lista estruturada inválida.")
    result: list[dict[str, Any]] = []
    for raw in values[:max_items]:
        if not isinstance(raw, dict):
            raise CurriculumValidationError("Item estruturado deve ser um objeto.")
        entry: dict[str, Any] = {}
        for key in allowed_keys:
            if key not in raw or raw[key] is None:
                continue
            val = raw[key]
            if key == "is_current":
                if not isinstance(val, bool):
                    raise CurriculumValidationError("is_current deve ser booleano.")
                entry[key] = val
            else:
                cleaned = _clean_text(val, max_length=1200)
                if cleaned is not None:
                    entry[key] = cleaned
        if not entry.get(required_key):
            continue
        result.append(entry)
    return tuple(result)


@dataclass(frozen=True, slots=True)
class CurriculumGapQuestion:
    """Pergunta objetiva sobre informação ausente ou incompleta no currículo."""

    field: str
    question: str
    reason: str

    def __post_init__(self) -> None:
        field_name = _clean_text(self.field, max_length=60)
        question_text = _clean_text(self.question, max_length=500)
        reason_text = _clean_text(self.reason, max_length=300)
        if not field_name or not question_text or not reason_text:
            raise CurriculumValidationError("Pergunta de lacuna inválida.")
        object.__setattr__(self, "field", field_name)
        object.__setattr__(self, "question", question_text)
        object.__setattr__(self, "reason", reason_text)

    def to_dict(self) -> dict[str, str]:
        return {"field": self.field, "question": self.question, "reason": self.reason}

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CurriculumGapQuestion":
        return cls(
            field=str(payload.get("field") or ""),
            question=str(payload.get("question") or ""),
            reason=str(payload.get("reason") or ""),
        )


@dataclass(frozen=True, slots=True)
class CurriculumDraft:
    """Prévia estruturada e editável do currículo antes de salvar."""

    target_role: str | None = None
    name: str | None = None
    location: str | None = None
    professional_summary: str | None = None
    technical_skills: tuple[str, ...] = ()
    behavioral_skills: tuple[str, ...] = ()
    technologies: tuple[str, ...] = ()
    experiences: tuple[dict[str, Any], ...] = ()
    education: tuple[dict[str, Any], ...] = ()
    languages: tuple[dict[str, Any], ...] = ()
    projects: tuple[dict[str, Any], ...] = ()
    certifications: tuple[dict[str, Any], ...] = ()
    links: tuple[dict[str, Any], ...] = ()
    pending_items: tuple[str, ...] = ()

    _EXP_KEYS = frozenset(
        {"organization", "role", "start_date", "end_date", "description", "is_current"}
    )
    _EDU_KEYS = frozenset(
        {"institution", "degree", "field_of_study", "start_date", "end_date", "description"}
    )
    _LANG_KEYS = frozenset({"name", "proficiency"})
    _PROJ_KEYS = frozenset({"name", "description", "url", "start_date", "end_date"})
    _CERT_KEYS = frozenset({"name", "issuer", "issued_at", "credential_url"})
    _LINK_KEYS = frozenset({"label", "url"})

    def __post_init__(self) -> None:
        object.__setattr__(self, "target_role", _clean_text(self.target_role, max_length=160))
        object.__setattr__(self, "name", _clean_text(self.name, max_length=160))
        object.__setattr__(self, "location", _clean_text(self.location, max_length=160))
        object.__setattr__(
            self, "professional_summary", _clean_text(self.professional_summary, max_length=2500)
        )
        object.__setattr__(self, "technical_skills", _clean_list(self.technical_skills))
        object.__setattr__(self, "behavioral_skills", _clean_list(self.behavioral_skills))
        object.__setattr__(self, "technologies", _clean_list(self.technologies))
        object.__setattr__(
            self,
            "experiences",
            _clean_dict_list(self.experiences, allowed_keys=self._EXP_KEYS, required_key="organization"),
        )
        object.__setattr__(
            self,
            "education",
            _clean_dict_list(self.education, allowed_keys=self._EDU_KEYS, required_key="institution"),
        )
        object.__setattr__(
            self,
            "languages",
            _clean_dict_list(self.languages, allowed_keys=self._LANG_KEYS, required_key="name"),
        )
        object.__setattr__(
            self,
            "projects",
            _clean_dict_list(self.projects, allowed_keys=self._PROJ_KEYS, required_key="name"),
        )
        object.__setattr__(
            self,
            "certifications",
            _clean_dict_list(self.certifications, allowed_keys=self._CERT_KEYS, required_key="name"),
        )
        object.__setattr__(
            self,
            "links",
            _clean_dict_list(self.links, allowed_keys=self._LINK_KEYS, required_key="url"),
        )
        object.__setattr__(
            self, "pending_items", _clean_list(self.pending_items, max_items=20, max_item_length=240)
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_role": self.target_role,
            "name": self.name,
            "location": self.location,
            "professional_summary": self.professional_summary,
            "technical_skills": list(self.technical_skills),
            "behavioral_skills": list(self.behavioral_skills),
            "technologies": list(self.technologies),
            "experiences": [dict(item) for item in self.experiences],
            "education": [dict(item) for item in self.education],
            "languages": [dict(item) for item in self.languages],
            "projects": [dict(item) for item in self.projects],
            "certifications": [dict(item) for item in self.certifications],
            "links": [dict(item) for item in self.links],
            "pending_items": list(self.pending_items),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any] | None) -> "CurriculumDraft":
        if not payload:
            return cls()
        return cls(
            target_role=payload.get("target_role"),
            name=payload.get("name"),
            location=payload.get("location"),
            professional_summary=payload.get("professional_summary"),
            technical_skills=tuple(payload.get("technical_skills") or ()),
            behavioral_skills=tuple(payload.get("behavioral_skills") or ()),
            technologies=tuple(payload.get("technologies") or ()),
            experiences=tuple(payload.get("experiences") or ()),
            education=tuple(payload.get("education") or ()),
            languages=tuple(payload.get("languages") or ()),
            projects=tuple(payload.get("projects") or ()),
            certifications=tuple(payload.get("certifications") or ()),
            links=tuple(payload.get("links") or ()),
            pending_items=tuple(payload.get("pending_items") or ()),
        )

    @classmethod
    def from_profile(cls, profile: ProfessionalProfile | None) -> "CurriculumDraft":
        """Inicializa o rascunho reutilizando exclusivamente dados reais do perfil."""
        if profile is None:
            draft = cls()
            return replace(draft, pending_items=compute_curriculum_gaps(draft))
        raw = profile.to_dict()
        draft = cls(
            name=raw.get("name"),
            location=raw.get("location"),
            professional_summary=raw.get("professional_summary"),
            technical_skills=tuple(raw.get("technical_skills") or ()),
            behavioral_skills=tuple(raw.get("behavioral_skills") or ()),
            technologies=tuple(raw.get("technologies") or ()),
            experiences=tuple(raw.get("experiences") or raw.get("experience") or ()),
            education=tuple(raw.get("education") or ()),
            languages=tuple(raw.get("languages") or ()),
            projects=tuple(raw.get("projects") or ()),
            certifications=tuple(
                raw.get("certifications") or raw.get("courses_certifications") or ()
            ),
            links=tuple(raw.get("links") or ()),
        )
        return replace(draft, pending_items=compute_curriculum_gaps(draft))


def compute_curriculum_gaps(draft: CurriculumDraft) -> tuple[str, ...]:
    """Identifica lacunas objetivas no rascunho sem inventar dados."""
    gaps: list[str] = []
    if not draft.target_role:
        gaps.append("Cargo ou objetivo profissional desejado não informado.")
    if not draft.name:
        gaps.append("Nome completo ausente no perfil/currículo.")
    if not draft.professional_summary:
        gaps.append("Resumo profissional ausente.")
    if not draft.experiences:
        gaps.append("Nenhuma experiência profissional informada.")
    else:
        for exp in draft.experiences:
            if not exp.get("description"):
                org = exp.get("organization", "experiência")
                gaps.append(f"Descrição e resultados ausentes na experiência em {org}.")
                break
    if not draft.education:
        gaps.append("Formação acadêmica não informada.")
    if not draft.technical_skills and not draft.technologies:
        gaps.append("Competências técnicas ou tecnologias não informadas.")
    return tuple(gaps)


@dataclass(frozen=True, slots=True)
class CurriculumConversation:
    """Conversa dedicada para criação e atualização guiada de currículo."""

    id: UUID
    user_id: UUID
    title: str
    version: int
    messages: tuple[AssistantMessage, ...] = ()
    draft: CurriculumDraft = field(default_factory=CurriculumDraft)
    questions: tuple[CurriculumGapQuestion, ...] = ()
    summary: str | None = None
    ai_provider_used: str | None = None
    ai_model_used: str | None = None
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not isinstance(self.id, UUID):
            raise CurriculumValidationError("id da conversa deve ser UUID.")
        if not isinstance(self.user_id, UUID):
            raise CurriculumValidationError("user_id deve ser UUID.")
        cleaned_title = _clean_text(self.title, max_length=160)
        if not cleaned_title:
            raise CurriculumValidationError("Título da conversa é obrigatório.")
        object.__setattr__(self, "title", cleaned_title)
        if self.version < 1:
            raise CurriculumValidationError("Versão deve ser positiva.")
        for msg in self.messages:
            if not isinstance(msg, AssistantMessage):
                raise CriteriaValidationError("Mensagem inválida na conversa.")


@dataclass(frozen=True, slots=True)
class CurriculumVersionRecord:
    """Registro identificável de versão salva do currículo no Document Center."""

    id: UUID
    user_id: UUID
    conversation_id: UUID
    document_id: UUID
    version_number: int
    filename: str
    target_role: str | None
    snapshot: CurriculumDraft
    created_at: datetime = field(default_factory=_utc_now)


def render_curriculum_docx(draft: CurriculumDraft) -> bytes:
    """Gera um arquivo DOCX válido (OOXML) contendo apenas os dados reais do rascunho."""
    paragraphs: list[str] = []

    def add_line(text: str | None) -> None:
        if text and text.strip():
            paragraphs.append(text.strip())

    add_line(draft.name or "Currículo Profissional")
    if draft.target_role:
        add_line(f"Objetivo: {draft.target_role}")
    if draft.location:
        add_line(f"Localização: {draft.location}")

    if draft.professional_summary:
        add_line("Resumo Profissional")
        add_line(draft.professional_summary)

    if draft.experiences:
        add_line("Experiência Profissional")
        for exp in draft.experiences:
            role = exp.get("role", "")
            org = exp.get("organization", "")
            period_parts = [
                p
                for p in (
                    exp.get("start_date"),
                    "Atual" if exp.get("is_current") else exp.get("end_date"),
                )
                if p
            ]
            period = f" ({' - '.join(period_parts)})" if period_parts else ""
            header = f"{role} — {org}{period}".strip(" —")
            add_line(header)
            if exp.get("description"):
                add_line(exp.get("description"))

    if draft.education:
        add_line("Formação Acadêmica")
        for edu in draft.education:
            parts = [p for p in (edu.get("degree"), edu.get("field_of_study"), edu.get("institution")) if p]
            add_line(" | ".join(parts))

    skills = list(draft.technical_skills) + [t for t in draft.technologies if t not in draft.technical_skills]
    if skills:
        add_line("Competências Técnicas")
        add_line(", ".join(skills))

    if draft.behavioral_skills:
        add_line("Competências Comportamentais")
        add_line(", ".join(draft.behavioral_skills))

    if draft.projects:
        add_line("Projetos")
        for proj in draft.projects:
            line = proj.get("name", "")
            if proj.get("description"):
                line = f"{line}: {proj['description']}"
            add_line(line)

    if draft.certifications:
        add_line("Certificações")
        for cert in draft.certifications:
            parts = [p for p in (cert.get("name"), cert.get("issuer")) if p]
            add_line(" — ".join(parts))

    if draft.languages:
        add_line("Idiomas")
        add_line(
            ", ".join(
                f"{lang.get('name')} ({lang.get('proficiency')})"
                if lang.get("proficiency")
                else str(lang.get("name"))
                for lang in draft.languages
            )
        )

    if draft.links:
        add_line("Links")
        for link in draft.links:
            label = link.get("label")
            url = link.get("url", "")
            add_line(f"{label}: {url}" if label else url)

    body_xml = "".join(
        f"<w:p><w:r><w:t>{escape(p)}</w:t></w:r></w:p>" for p in (paragraphs or ["Currículo em rascunho"])
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body_xml}</w:body>"
        "</w:document>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()
