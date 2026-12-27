"""Modelo validado dos critérios usados na busca de vagas."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any
from uuid import UUID, uuid4
import unicodedata


class CriteriaValidationError(ValueError):
    """Erro de validação dos critérios de busca."""


class WorkMode(str, Enum):
    """Modalidades de trabalho aceitas pelo modelo."""

    REMOTE = "remoto"
    ONSITE = "presencial"
    HYBRID = "híbrido"


def _normalize_text(name: str, value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise CriteriaValidationError(f"{name} deve ser um texto ou None.")
    normalized = value.strip()
    return normalized or None


def _normalize_salary(name: str, value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise CriteriaValidationError(f"{name} deve ser um valor numérico válido.")
    raw = str(value).strip()
    if raw.upper().startswith("R$"):
        raw = raw[2:].strip()
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif len(raw.split(".")) > 1 and all(len(part) == 3 for part in raw.split(".")[1:]):
        raw = raw.replace(".", "")
    try:
        amount = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise CriteriaValidationError(f"{name} deve ser um valor numérico válido.") from None
    if not amount.is_finite() or amount < 0:
        raise CriteriaValidationError(f"{name} deve ser finito e não negativo.")
    return amount


def _normalize_work_mode(value: WorkMode | str | None) -> WorkMode | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, WorkMode):
        return value
    if not isinstance(value, str):
        raise CriteriaValidationError("modalidade deve ser remoto, presencial ou híbrido.")
    text = unicodedata.normalize("NFKD", value.strip().lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    aliases = {"remoto": WorkMode.REMOTE, "presencial": WorkMode.ONSITE, "hibrido": WorkMode.HYBRID}
    try:
        return aliases[text]
    except KeyError:
        raise CriteriaValidationError(
            "modalidade deve ser remoto, presencial ou híbrido.") from None


@dataclass(frozen=True, slots=True)
class SearchCriteria:
    """Critérios tipados, imutáveis e independentes de persistência."""

    professional_area: str | None = None
    desired_title: str | None = None
    work_mode: WorkMode | None = None
    location: str | None = None
    seniority: str | None = None
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    skills: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("professional_area", "desired_title", "location", "seniority"):
            object.__setattr__(self, name, _normalize_text(name, getattr(self, name)))

        object.__setattr__(self, "work_mode", _normalize_work_mode(self.work_mode))
        salary_min = _normalize_salary("salary_min", self.salary_min)
        salary_max = _normalize_salary("salary_max", self.salary_max)
        if salary_min is not None and salary_max is not None and salary_min > salary_max:
            raise CriteriaValidationError("salary_min não pode ser maior que salary_max.")
        object.__setattr__(self, "salary_min", salary_min)
        object.__setattr__(self, "salary_max", salary_max)

        if self.skills is None:
            object.__setattr__(self, "skills", ())
        if isinstance(self.skills, str) or not isinstance(self.skills, (tuple, list)):
            raise CriteriaValidationError("skills deve ser uma lista ou tupla de textos.")
        normalized_skills: list[str] = []
        seen: set[str] = set()
        for skill in self.skills:
            normalized = _normalize_text("skill", skill)
            if normalized and normalized.casefold() not in seen:
                normalized_skills.append(normalized)
                seen.add(normalized.casefold())
        object.__setattr__(self, "skills", tuple(normalized_skills))

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> "SearchCriteria":
        """Valida um dicionário, útil nas fronteiras com arquivos ou futuras APIs."""
        allowed = set(cls.__dataclass_fields__)
        unknown = set(values) - allowed
        if unknown:
            raise CriteriaValidationError(f"Campos desconhecidos: {', '.join(sorted(unknown))}.")
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Retorna valores simples, adequados à futura camada de persistência."""
        result = asdict(self)
        result["work_mode"] = self.work_mode.value if self.work_mode else None
        result["salary_min"] = str(self.salary_min) if self.salary_min is not None else None
        result["salary_max"] = str(self.salary_max) if self.salary_max is not None else None
        result["skills"] = list(self.skills)
        return result


class CriteriaPriority(str, Enum):
    """Classificação entre critério obrigatório (eliminatório) e flexível."""

    MANDATORY = "obrigatorio"
    FLEXIBLE = "flexivel"


class CriteriaSessionStatus(str, Enum):
    """Estado do ciclo de vida de uma conversa de critérios de busca."""

    DRAFT = "rascunho"
    AWAITING_CLARIFICATION = "aguardando_esclarecimento"
    READY_TO_CONFIRM = "pronto_para_confirmar"
    CONFIRMED = "confirmado"


class CriterionSource(str, Enum):
    """Origem do critério estruturado."""

    USER = "usuario"
    PROFILE = "perfil"
    AI_INFERRED = "ia_inferido"
    MANUAL_EDIT = "edicao_manual"


ALLOWED_CRITERIA_FIELDS = frozenset({
    "professional_area",
    "desired_title",
    "work_mode",
    "location",
    "seniority",
    "contract_type",
    "salary_min",
    "salary_max",
    "skills",
    "desired_companies",
    "benefits",
    "additional_preferences",
})

LIST_CRITERIA_FIELDS = frozenset({
    "skills",
    "desired_companies",
    "benefits",
    "additional_preferences",
})

MAX_MESSAGE_LENGTH = 2000
MAX_LIST_ITEMS = 30
MAX_ITEM_TEXT_LENGTH = 200


def _normalize_list_values(name: str, value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw_items = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple)):
        raw_items = []
        for item in value:
            if item is None:
                continue
            if not isinstance(item, str):
                raise CriteriaValidationError(f"{name} deve conter apenas textos.")
            raw_items.append(item.strip())
    else:
        raise CriteriaValidationError(f"{name} deve ser uma lista de textos.")
    result: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if not item:
            continue
        if len(item) > MAX_ITEM_TEXT_LENGTH:
            item = item[:MAX_ITEM_TEXT_LENGTH].strip()
        key = item.casefold()
        if key not in seen:
            result.append(item)
            seen.add(key)
        if len(result) >= MAX_LIST_ITEMS:
            break
    return result


def normalize_criterion_value(key: str, value: Any) -> Any:
    """Valida e normaliza o valor de um critério individual."""
    if key not in ALLOWED_CRITERIA_FIELDS:
        raise CriteriaValidationError(f"Campo de critério não suportado: {key}.")
    if value is None:
        return [] if key in LIST_CRITERIA_FIELDS else None
    if key == "work_mode":
        normalized = _normalize_work_mode(value)
        return normalized.value if normalized else None
    if key in ("salary_min", "salary_max"):
        amount = _normalize_salary(key, value)
        return str(amount) if amount is not None else None
    if key in LIST_CRITERIA_FIELDS:
        return _normalize_list_values(key, value)
    text = _normalize_text(key, value)
    if text is not None and len(text) > MAX_ITEM_TEXT_LENGTH:
        text = text[:MAX_ITEM_TEXT_LENGTH].strip()
    return text


def _criteria_utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class CriterionItem:
    """Representação individual e editável de um critério interpretado."""

    key: str
    value: Any
    priority: CriteriaPriority = CriteriaPriority.FLEXIBLE
    source: CriterionSource = CriterionSource.USER
    negated: bool = False
    original_text: str | None = None

    def __post_init__(self) -> None:
        if self.key not in ALLOWED_CRITERIA_FIELDS:
            raise CriteriaValidationError(f"Campo de critério não suportado: {self.key}.")
        if isinstance(self.priority, str):
            object.__setattr__(self, "priority", CriteriaPriority(self.priority))
        if isinstance(self.source, str):
            object.__setattr__(self, "source", CriterionSource(self.source))
        if not isinstance(self.negated, bool):
            raise CriteriaValidationError("negated deve ser booleano.")
        normalized_value = normalize_criterion_value(self.key, self.value)
        object.__setattr__(self, "value", normalized_value)
        if self.original_text is not None:
            text = _normalize_text("original_text", self.original_text)
            if text and len(text) > 300:
                text = text[:300]
            object.__setattr__(self, "original_text", text)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "value": list(self.value) if isinstance(self.value, list) else self.value,
            "priority": self.priority.value,
            "source": self.source.value,
            "negated": self.negated,
            "original_text": self.original_text,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CriterionItem":
        return cls(
            key=data["key"],
            value=data.get("value"),
            priority=CriteriaPriority(data.get("priority", CriteriaPriority.FLEXIBLE.value)),
            source=CriterionSource(data.get("source", CriterionSource.USER.value)),
            negated=bool(data.get("negated", False)),
            original_text=data.get("original_text"),
        )


@dataclass(frozen=True, slots=True)
class CriteriaContradiction:
    """Contradição detectada entre critérios anteriores e nova mensagem."""

    field: str
    previous_value: str
    new_value: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "field": self.field,
            "previous_value": self.previous_value,
            "new_value": self.new_value,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CriteriaContradiction":
        return cls(
            field=str(data["field"]),
            previous_value=str(data.get("previous_value", "")),
            new_value=str(data.get("new_value", "")),
            message=str(data.get("message", "")),
        )


@dataclass(frozen=True, slots=True)
class ClarificationQuestion:
    """Pergunta complementar solicitada somente quando necessária."""

    field: str
    question: str
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {
            "field": self.field,
            "question": self.question,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ClarificationQuestion":
        return cls(
            field=str(data["field"]),
            question=str(data.get("question", "")),
            reason=str(data.get("reason", "")),
        )


@dataclass(frozen=True, slots=True)
class ConversationMessage:
    """Mensagem preservada no contexto da conversa de critérios."""

    role: str
    content: str
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: str = field(default_factory=lambda: _criteria_utc_now().isoformat())

    def __post_init__(self) -> None:
        if self.role not in ("user", "assistant"):
            raise CriteriaValidationError("role deve ser 'user' ou 'assistant'.")
        if not isinstance(self.content, str):
            raise CriteriaValidationError("content deve ser um texto.")
        text = self.content.strip()
        if not text:
            raise CriteriaValidationError("content não pode ficar vazio.")
        if len(text) > MAX_MESSAGE_LENGTH:
            raise CriteriaValidationError(
                f"A mensagem excede o limite máximo de {MAX_MESSAGE_LENGTH} caracteres."
            )
        object.__setattr__(self, "content", text)

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "role": self.role,
            "content": self.content,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ConversationMessage":
        return cls(
            id=str(data.get("id") or uuid4()),
            role=str(data["role"]),
            content=str(data["content"]),
            created_at=str(data.get("created_at") or _criteria_utc_now().isoformat()),
        )


@dataclass(frozen=True, slots=True)
class StructuredCriteriaDraft:
    """Estrutura de critérios obrigatórios, flexíveis e contexto de revisão."""

    mandatory: dict[str, Any] = field(default_factory=dict)
    flexible: dict[str, Any] = field(default_factory=dict)
    company_preferences: tuple[str, ...] = ()
    negations: dict[str, list[str]] = field(default_factory=dict)
    profile_reused_fields: tuple[str, ...] = ()
    contradictions: tuple[CriteriaContradiction, ...] = ()
    clarification_questions: tuple[ClarificationQuestion, ...] = ()
    items: tuple[CriterionItem, ...] = ()

    def to_search_criteria(self) -> SearchCriteria:
        """Converte os critérios estruturados para o modelo SearchCriteria (#1/#7)."""
        supported = set(SearchCriteria.__dataclass_fields__)
        merged: dict[str, Any] = {}

        # Primeiro aplica campos obrigatórios (filtros eliminatórios).
        for key in supported:
            if key == "skills":
                continue
            value = self.mandatory.get(key)
            if value is not None:
                merged[key] = value

        # Completa campos escalares apenas se não houver obrigatório definido,
        # para manter compatibilidade com o motor de busca atual (#7).
        for key in supported:
            if key == "skills" or key in merged:
                continue
            value = self.flexible.get(key)
            if value is not None:
                merged[key] = value

        # Competências: união sem duplicatas (obrigatórias primeiro).
        skills: list[str] = []
        seen: set[str] = set()
        for source_map in (self.mandatory, self.flexible):
            for skill in source_map.get("skills") or ():
                if isinstance(skill, str) and skill.strip():
                    norm = skill.strip()
                    if norm.casefold() not in seen:
                        skills.append(norm)
                        seen.add(norm.casefold())
        merged["skills"] = skills

        # Garante faixa salarial consistente se ambos foram definidos.
        sal_min = merged.get("salary_min")
        sal_max = merged.get("salary_max")
        if sal_min is not None and sal_max is not None:
            if Decimal(str(sal_min)) > Decimal(str(sal_max)):
                merged.pop("salary_max", None)

        return SearchCriteria.from_dict(merged)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mandatory": dict(self.mandatory),
            "flexible": dict(self.flexible),
            "company_preferences": list(self.company_preferences),
            "negations": {k: list(v) for k, v in self.negations.items()},
            "profile_reused_fields": list(self.profile_reused_fields),
            "contradictions": [item.to_dict() for item in self.contradictions],
            "clarification_questions": [item.to_dict() for item in self.clarification_questions],
            "items": [item.to_dict() for item in self.items],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StructuredCriteriaDraft":
        raw_items = data.get("items") or []
        return cls(
            mandatory=dict(data.get("mandatory") or {}),
            flexible=dict(data.get("flexible") or {}),
            company_preferences=tuple(
                str(c) for c in (data.get("company_preferences") or ()) if str(c).strip()
            ),
            negations={
                str(k): [str(v) for v in (vals or [])]
                for k, vals in (data.get("negations") or {}).items()
            },
            profile_reused_fields=tuple(
                str(f) for f in (data.get("profile_reused_fields") or ())
            ),
            contradictions=tuple(
                CriteriaContradiction.from_dict(item)
                for item in (data.get("contradictions") or ())
            ),
            clarification_questions=tuple(
                ClarificationQuestion.from_dict(item)
                for item in (data.get("clarification_questions") or ())
            ),
            items=tuple(CriterionItem.from_dict(item) for item in raw_items),
        )


def rebuild_draft_maps_from_items(
    items: tuple[CriterionItem, ...],
    *,
    profile_reused_fields: tuple[str, ...] = (),
    contradictions: tuple[CriteriaContradiction, ...] = (),
    clarification_questions: tuple[ClarificationQuestion, ...] = (),
) -> StructuredCriteriaDraft:
    """Reconstrói mandatory, flexible, company_preferences e negations a partir de items."""
    mandatory: dict[str, Any] = {}
    flexible: dict[str, Any] = {}
    negations: dict[str, list[str]] = {}
    companies: list[str] = []
    seen_companies: set[str] = set()

    for item in items:
        if item.negated:
            bucket = negations.setdefault(item.key, [])
            vals = (
                item.value
                if isinstance(item.value, list)
                else ([item.value] if item.value else [])
            )
            for val in vals:
                text = str(val).strip()
                if text and text.casefold() not in {x.casefold() for x in bucket}:
                    bucket.append(text)
            continue

        if item.value is None or (isinstance(item.value, list) and not item.value):
            continue

        target = mandatory if item.priority is CriteriaPriority.MANDATORY else flexible
        if item.key in LIST_CRITERIA_FIELDS:
            existing = list(target.get(item.key) or [])
            seen = {x.casefold() for x in existing}
            for val in item.value:
                if val.casefold() not in seen:
                    existing.append(val)
                    seen.add(val.casefold())
            target[item.key] = existing
            if item.key == "desired_companies":
                for comp in item.value:
                    if comp.casefold() not in seen_companies:
                        companies.append(comp)
                        seen_companies.add(comp.casefold())
        else:
            target[item.key] = item.value

    return StructuredCriteriaDraft(
        mandatory=mandatory,
        flexible=flexible,
        company_preferences=tuple(companies),
        negations=negations,
        profile_reused_fields=profile_reused_fields,
        contradictions=contradictions,
        clarification_questions=clarification_questions,
        items=items,
    )


@dataclass(frozen=True, slots=True)
class SearchCriteriaSession:
    """Sessão persistente de conversa e revisão de critérios de busca."""

    id: UUID
    user_id: UUID
    status: CriteriaSessionStatus = CriteriaSessionStatus.DRAFT
    title: str | None = None
    messages: tuple[ConversationMessage, ...] = ()
    draft: StructuredCriteriaDraft = field(default_factory=StructuredCriteriaDraft)
    confirmed_snapshot: dict[str, Any] | None = None
    change_history: tuple[dict[str, Any], ...] = ()
    ai_provider_used: str | None = None
    ai_model_used: str | None = None
    version: int = 1
    created_at: datetime = field(default_factory=_criteria_utc_now)
    updated_at: datetime = field(default_factory=_criteria_utc_now)
    confirmed_at: datetime | None = None
