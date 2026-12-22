"""Modelo de domínio validado e independente de provedores para vagas."""

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
import re
from typing import Any
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.models.professional_profile import Proficiency
from app.models.search_criteria import WorkMode


class VacancyValidationError(ValueError):
    """Indica que os dados de uma vaga ou requisito são inválidos."""


class RequirementCategory(str, Enum):
    """Categorias comparáveis com as informações do perfil profissional."""

    SKILL = "competencia"
    EXPERIENCE = "experiencia"
    EDUCATION = "formacao"
    LANGUAGE = "idioma"


class RequirementImportance(str, Enum):
    """Importância declarada do requisito na vaga."""

    REQUIRED = "obrigatorio"
    DESIRABLE = "desejavel"


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise VacancyValidationError(f"{field} deve ser um texto não vazio.")
    return value.strip()


def _optional_text(value: Any, field: str, *, max_length: int | None = None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise VacancyValidationError(f"{field} deve ser um texto ou None.")
    normalized = value.strip()
    if not normalized:
        return None
    if max_length is not None and len(normalized) > max_length:
        raise VacancyValidationError(f"{field} excede o limite de {max_length} caracteres.")
    return normalized


def _optional_decimal(value: Any, field: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise VacancyValidationError(f"{field} deve ser um número finito e não negativo.")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise VacancyValidationError(f"{field} deve ser um número finito e não negativo.") from None
    if not amount.is_finite() or amount < 0:
        raise VacancyValidationError(f"{field} deve ser um número finito e não negativo.")
    if amount >= Decimal("1000000000000") or amount.quantize(Decimal("0.01")) != amount:
        raise VacancyValidationError(
            f"{field} deve caber em um valor com até 12 dígitos inteiros e 2 decimais.")
    return amount


def _optional_date(value: date | str | None, field: str) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        raise VacancyValidationError(f"{field} deve conter somente uma data.")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            pass
    raise VacancyValidationError(f"{field} deve ser uma data ISO válida.")


def _optional_datetime(value: datetime | str | None, field: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            raise VacancyValidationError(f"{field} deve ser uma data e hora ISO válida.") from None
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise VacancyValidationError(f"{field} deve conter fuso horário.")
    return value.astimezone(timezone.utc)


def canonicalize_job_url(value: str | None) -> str | None:
    """Normaliza URLs HTTP(S), removendo fragmentos e parâmetros de rastreamento conhecidos."""
    if value is None:
        return None
    try:
        parsed = urlsplit(value.strip())
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise VacancyValidationError(
            "original_url deve ser uma URL HTTP ou HTTPS válida.") from None
    scheme = parsed.scheme.casefold()
    if scheme not in {"http", "https"} or not hostname or parsed.username or parsed.password:
        raise VacancyValidationError("original_url deve ser uma URL HTTP ou HTTPS válida.")

    try:
        host = hostname.encode("idna").decode("ascii").casefold().rstrip(".")
    except UnicodeError:
        raise VacancyValidationError(
            "original_url deve ser uma URL HTTP ou HTTPS válida.") from None
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    netloc = host if port is None or default_port else f"{host}:{port}"

    tracking_names = {"ref", "referrer", "source", "campaign", "gh_src", "lever-source"}
    query = [
        (key, item)
        for key, item in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.casefold().startswith("utm_") and key.casefold() not in tracking_names
    ]
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/") or "/"
    return urlunsplit((scheme, netloc, path, urlencode(sorted(query)), ""))


def _optional_work_mode(value: WorkMode | str | None) -> WorkMode | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, WorkMode):
        return value
    if not isinstance(value, str):
        raise VacancyValidationError("work_mode deve ser remoto, presencial ou híbrido.")
    normalized = unicodedata.normalize("NFKD", value.strip().casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    aliases = {
        "remoto": WorkMode.REMOTE,
        "remote": WorkMode.REMOTE,
        "presencial": WorkMode.ONSITE,
        "onsite": WorkMode.ONSITE,
        "on-site": WorkMode.ONSITE,
        "hibrido": WorkMode.HYBRID,
        "hybrid": WorkMode.HYBRID,
    }
    try:
        return aliases[normalized]
    except KeyError:
        raise VacancyValidationError("work_mode deve ser remoto, presencial ou híbrido.") from None


def _optional_years(value: Any) -> Decimal | None:
    years = _optional_decimal(value, "minimum_years")
    return years


@dataclass(frozen=True, slots=True)
class JobRequirement:
    """Um requisito verificável, marcado como obrigatório ou desejável."""

    category: RequirementCategory | str
    description: str
    importance: RequirementImportance | str = RequirementImportance.REQUIRED
    minimum_proficiency: Proficiency | str | None = None
    minimum_years: Decimal | int | float | str | None = None

    def __post_init__(self) -> None:
        try:
            category = RequirementCategory(self.category)
            importance = RequirementImportance(self.importance)
        except (ValueError, TypeError):
            raise VacancyValidationError(
                "Categoria ou importância de requisito inválida.") from None
        description = _required_text(self.description, "description")
        proficiency = self.minimum_proficiency
        if proficiency is not None:
            if category is not RequirementCategory.LANGUAGE:
                raise VacancyValidationError(
                    "minimum_proficiency só pode ser usado em requisitos de idioma.")
            try:
                proficiency = Proficiency(proficiency)
            except (ValueError, TypeError):
                raise VacancyValidationError("Nível mínimo de proficiência inválido.") from None

        minimum_years = _optional_years(self.minimum_years)
        if minimum_years is not None and category is not RequirementCategory.EXPERIENCE:
            raise VacancyValidationError(
                "minimum_years só pode ser usado em requisitos de experiência.")

        object.__setattr__(self, "category", category)
        object.__setattr__(self, "importance", importance)
        object.__setattr__(self, "description", description)
        object.__setattr__(self, "minimum_proficiency", proficiency)
        object.__setattr__(self, "minimum_years", minimum_years)


@dataclass(frozen=True, slots=True)
class JobVacancy:
    """Vaga normalizada com metadados opcionais de origem e contratação."""

    title: str
    professional_area: str | None = None
    requirements: tuple[JobRequirement, ...] = ()
    provider_id: str | None = None
    external_id: str | None = None
    company: str | None = None
    original_url: str | None = None
    description: str | None = None
    location: str | None = None
    work_mode: WorkMode | str | None = None
    seniority: str | None = None
    salary_min: Decimal | int | float | str | None = None
    salary_max: Decimal | int | float | str | None = None
    salary_currency: str | None = None
    published_at: date | str | None = None
    expires_at: date | str | None = None
    collected_at: datetime | str | None = None
    updated_at: datetime | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "title", _required_text(self.title, "title"))
        object.__setattr__(
            self,
            "professional_area",
            _optional_text(
                self.professional_area,
                "professional_area",
                max_length=200))
        object.__setattr__(
            self,
            "provider_id",
            _optional_text(
                self.provider_id,
                "provider_id",
                max_length=80))
        if self.provider_id is not None:
            provider_id = self.provider_id.casefold()
            if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,79}", provider_id):
                raise VacancyValidationError("provider_id contém caracteres inválidos.")
            object.__setattr__(self, "provider_id", provider_id)
        object.__setattr__(
            self,
            "external_id",
            _optional_text(
                self.external_id,
                "external_id",
                max_length=300))
        object.__setattr__(self, "company", _optional_text(self.company, "company", max_length=200))
        object.__setattr__(self, "description", _optional_text(self.description, "description"))
        object.__setattr__(
            self,
            "location",
            _optional_text(
                self.location,
                "location",
                max_length=300))
        object.__setattr__(
            self,
            "seniority",
            _optional_text(
                self.seniority,
                "seniority",
                max_length=100))
        original_url = _optional_text(self.original_url, "original_url", max_length=2048)
        if original_url is not None:
            canonicalize_job_url(original_url)
        object.__setattr__(self, "original_url", original_url)
        object.__setattr__(self, "work_mode", _optional_work_mode(self.work_mode))

        salary_min = _optional_decimal(self.salary_min, "salary_min")
        salary_max = _optional_decimal(self.salary_max, "salary_max")
        if salary_min is not None and salary_max is not None and salary_min > salary_max:
            raise VacancyValidationError("salary_min não pode ser maior que salary_max.")
        object.__setattr__(self, "salary_min", salary_min)
        object.__setattr__(self, "salary_max", salary_max)
        currency = _optional_text(self.salary_currency, "salary_currency", max_length=3)
        if currency is not None:
            currency = currency.upper()
            if not re.fullmatch(r"[A-Z]{3}", currency):
                raise VacancyValidationError(
                    "salary_currency deve ser um código de moeda ISO de três letras.")
        object.__setattr__(self, "salary_currency", currency)

        published_at = _optional_date(self.published_at, "published_at")
        expires_at = _optional_date(self.expires_at, "expires_at")
        if published_at is not None and expires_at is not None and expires_at < published_at:
            raise VacancyValidationError("expires_at não pode anteceder published_at.")
        object.__setattr__(self, "published_at", published_at)
        object.__setattr__(self, "expires_at", expires_at)
        object.__setattr__(
            self,
            "collected_at",
            _optional_datetime(
                self.collected_at,
                "collected_at"))
        object.__setattr__(self, "updated_at", _optional_datetime(self.updated_at, "updated_at"))

        requirements = self.requirements
        if requirements is None:
            requirements = ()
        if isinstance(requirements, (str, bytes)) or not isinstance(requirements, (list, tuple)):
            raise VacancyValidationError("requirements deve ser uma lista de requisitos.")
        normalized: list[JobRequirement] = []
        seen: set[tuple[Any, ...]] = set()
        for requirement in requirements:
            item = _requirement(requirement)
            key = (
                item.category,
                item.description.casefold(),
                item.importance,
                item.minimum_proficiency,
                item.minimum_years,
            )
            if key not in seen:
                normalized.append(item)
                seen.add(key)
        object.__setattr__(self, "requirements", tuple(normalized))

    @property
    def canonical_url(self) -> str | None:
        """URL normalizada usada apenas como chave de deduplicação."""
        return canonicalize_job_url(self.original_url)

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> "JobVacancy":
        if not isinstance(values, dict):
            raise VacancyValidationError("values deve ser um dicionário.")
        allowed = set(cls.__dataclass_fields__)
        unknown = set(values) - allowed
        if unknown:
            raise VacancyValidationError(f"Campos desconhecidos: {', '.join(sorted(unknown))}.")
        converted = dict(values)
        if "requirements" in converted and converted["requirements"] is not None:
            requirements = converted["requirements"]
            if isinstance(requirements, (str, bytes)) or not isinstance(
                    requirements, (list, tuple)):
                raise VacancyValidationError("requirements deve ser uma lista de requisitos.")
            converted["requirements"] = tuple(_requirement(item) for item in requirements)
        try:
            return cls(**converted)
        except TypeError:
            raise VacancyValidationError(
                "Campos obrigatórios ausentes ou inválidos na vaga.") from None

    def to_dict(self) -> dict[str, Any]:
        """Converte enums, datas e decimais para valores simples."""
        result = asdict(self)
        result["requirements"] = [
            {
                **asdict(requirement),
                "category": requirement.category.value,
                "importance": requirement.importance.value,
                "minimum_proficiency": (
                    requirement.minimum_proficiency.value
                    if requirement.minimum_proficiency
                    else None
                ),
                "minimum_years": (
                    str(requirement.minimum_years)
                    if requirement.minimum_years is not None
                    else None
                ),
            }
            for requirement in self.requirements
        ]
        for field in ("work_mode",):
            value = result[field]
            result[field] = value.value if value is not None else None
        for field in ("salary_min", "salary_max"):
            value = result[field]
            result[field] = str(value) if value is not None else None
        for field in ("published_at", "expires_at", "collected_at", "updated_at"):
            value = result[field]
            result[field] = value.isoformat() if value is not None else None
        return result


def _requirement(value: Any) -> JobRequirement:
    if isinstance(value, JobRequirement):
        return value
    if isinstance(value, dict):
        try:
            return JobRequirement(**value)
        except TypeError:
            raise VacancyValidationError(
                "Registro de requisito contém campos ausentes ou desconhecidos.") from None
    raise VacancyValidationError("Cada item de requirements deve ser um requisito válido.")
