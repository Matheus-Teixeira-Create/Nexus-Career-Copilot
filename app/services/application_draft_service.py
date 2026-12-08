"""Gera rascunhos determinísticos a partir de dados informados pelo usuário."""

from dataclasses import dataclass
from decimal import Decimal
import re
import unicodedata
from uuid import UUID, uuid4

from app.models.application_draft import (
    ApplicationDraft,
    DraftItem,
    DraftItemType,
    DraftPending,
    DraftValidationError,
)
from app.models.job_vacancy import JobVacancy, RequirementCategory
from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import SearchCriteria
from app.services.compatibility_service import CompatibilityService


class DraftFactValidationError(ValueError):
    """Um rascunho gerado não corresponde às fontes registradas."""


def _plain(value: object) -> str:
    if hasattr(value, "value"):
        value = getattr(value, "value")
    return str(value)


def _resolve(root: object, path: str) -> object:
    match = re.fullmatch(r"(profile|vacancy|criteria)((?:\.[A-Za-z_][A-Za-z0-9_]*|\[\d+\])*)", path)
    if not match:
        raise DraftFactValidationError("Referência de origem malformada.")
    value = {"profile": None, "vacancy": None, "criteria": None}
    value.update(root if isinstance(root, dict) else {})
    current = value[match.group(1)]
    suffix = match.group(2)
    tokens = re.findall(r"\.([A-Za-z_][A-Za-z0-9_]*)|\[(\d+)\]", suffix)
    for attr, index in tokens:
        if attr:
            if isinstance(current, dict):
                current = current[attr]
            else:
                current = getattr(current, attr)
        else:
            current = current[int(index)]
    return current


class FactValidator:
    """Confere caminhos de origem e a presença literal das fontes no texto."""

    def validate(
        self,
        items: tuple[DraftItem, ...],
        *,
        profile: ProfessionalProfile,
        vacancy: JobVacancy,
        criteria: SearchCriteria | None = None,
    ) -> None:
        roots = {"profile": profile, "vacancy": vacancy, "criteria": criteria}
        template_words = {"Tenho", "Meu", "No", "O", "Atenciosamente", "Faixa"}
        for item in items:
            if item.user_edited:
                continue
            if not item.sources:
                raise DraftFactValidationError("Todo item gerado precisa de ao menos uma origem.")
            sourced_tokens: set[str] = set()
            for source in item.sources:
                try:
                    value = _resolve(roots, source)
                except (AttributeError, IndexError, KeyError, TypeError):
                    raise DraftFactValidationError("O rascunho referencia uma origem inexistente.") from None
                rendered = _plain(value)
                if not rendered or rendered.casefold() not in item.content.casefold():
                    raise DraftFactValidationError("O conteúdo não corresponde à origem declarada.")
                sourced_tokens.update(token.casefold() for token in re.findall(r"[\wÀ-ÿ]+", rendered))
            # Os builders usam frases fixas curtas; nomes e termos iniciados
            # por maiúscula precisam estar literalmente nas fontes do item.
            for token in re.findall(r"\b[A-ZÀ-Þ][\wÀ-ÿ]*\b", item.content):
                if token not in template_words and token.casefold() not in sourced_tokens:
                    raise DraftFactValidationError("O texto cita um nome ou termo sem evidência nas origens.")


@dataclass(frozen=True, slots=True)
class DraftGeneration:
    draft: ApplicationDraft
    compatibility_score: float
    compatibility_coverage: float


class ResumeBuilder:
    """Organiza fatos do perfil e prioriza evidências compatíveis com a vaga."""

    def __init__(self, compatibility: CompatibilityService | None = None) -> None:
        self.compatibility = compatibility or CompatibilityService()

    def build(self, profile: ProfessionalProfile, vacancy: JobVacancy) -> tuple[DraftItem, ...]:
        items: list[DraftItem] = []
        position = 0

        def add(label: str, content: str, sources: list[str]) -> None:
            nonlocal position
            if content.strip() and sources:
                items.append(DraftItem(DraftItemType.RESUME_SECTION, position, label, content, tuple(sources)))
                position += 1

        if profile.name:
            add("Nome", profile.name, ["profile.name"])
        if profile.professional_summary:
            add("Resumo profissional", profile.professional_summary, ["profile.professional_summary"])

        result = self.compatibility.evaluate(profile, vacancy)
        matched = {e.casefold() for assessment in result.met for e in assessment.evidence}
        skills = [*profile.technical_skills, *profile.technologies, *profile.behavioral_skills]
        ordered_skills = sorted(enumerate(skills), key=lambda pair: (pair[1].casefold() not in matched, pair[0]))
        if ordered_skills:
            skill_sources = []
            for index, skill in ordered_skills:
                original_index = index
                if original_index < len(profile.technical_skills):
                    path = f"profile.technical_skills[{original_index}]"
                elif original_index < len(profile.technical_skills) + len(profile.technologies):
                    path = f"profile.technologies[{original_index - len(profile.technical_skills)}]"
                else:
                    path = f"profile.behavioral_skills[{original_index - len(profile.technical_skills) - len(profile.technologies)}]"
                skill_sources.append(path)
            add("Competências", ", ".join(skill for _, skill in ordered_skills), skill_sources)

        experience_evidence = {
            _normalize(e)
            for assessment in result.met
            if assessment.requirement.category is RequirementCategory.EXPERIENCE
            for e in assessment.evidence
        }
        experiences = list(enumerate(profile.experience))
        experiences.sort(key=lambda pair: (_normalize(f"{pair[1].role} — {pair[1].organization}") not in experience_evidence, pair[0]))
        for index, experience in experiences:
            values = [experience.role, experience.organization]
            sources = [f"profile.experience[{index}].role", f"profile.experience[{index}].organization"]
            if experience.description:
                values.append(experience.description)
                sources.append(f"profile.experience[{index}].description")
            add("Experiência", " — ".join(values), sources)

        for index, education in enumerate(profile.education):
            values = [value for value in (education.degree, education.field_of_study, education.institution, education.description) if value]
            paths = [name for name in ("degree", "field_of_study", "institution", "description") if getattr(education, name)]
            add("Formação", " — ".join(values), [f"profile.education[{index}].{name}" for name in paths])
        for index, language in enumerate(profile.languages):
            add("Idioma", f"{language.name}: {language.proficiency.value}", [f"profile.languages[{index}].name", f"profile.languages[{index}].proficiency"])
        for index, project in enumerate(profile.projects):
            values = [project.name] + ([project.description] if project.description else []) + ([project.url] if project.url else [])
            paths = [f"profile.projects[{index}].name"] + ([f"profile.projects[{index}].description"] if project.description else []) + ([f"profile.projects[{index}].url"] if project.url else [])
            add("Projeto", " — ".join(values), paths)
        for index, certification in enumerate(profile.courses_certifications):
            values = [certification.name] + ([certification.issuer] if certification.issuer else []) + ([certification.credential_url] if certification.credential_url else [])
            paths = [f"profile.courses_certifications[{index}].name"] + ([f"profile.courses_certifications[{index}].issuer"] if certification.issuer else []) + ([f"profile.courses_certifications[{index}].credential_url"] if certification.credential_url else [])
            add("Curso ou certificação", " — ".join(values), paths)
        for index, link in enumerate(profile.links):
            add("Link profissional", f"{link.label}: {link.url}", [f"profile.links[{index}].label", f"profile.links[{index}].url"])
        return tuple(items)


class CoverLetterBuilder:
    """Monta uma carta curta com interpolação somente de fatos existentes."""

    def build(self, profile: ProfessionalProfile, vacancy: JobVacancy) -> DraftItem | None:
        result = CompatibilityService().evaluate(profile, vacancy)
        sources: list[str] = ["vacancy.title"]
        opening = f"Tenho interesse na vaga de {vacancy.title}"
        if vacancy.company:
            opening += f" na {vacancy.company}"
            sources.append("vacancy.company")
        paragraphs = [opening + "."]
        if profile.name:
            paragraphs.append(f"Meu nome é {profile.name}.")
            sources.append("profile.name")
        skills = [e for a in result.met if a.requirement.category is RequirementCategory.SKILL for e in a.evidence]
        if skills:
            paragraphs.append("No meu perfil, constam estas competências relacionadas: " + ", ".join(skills) + ".")
            for skill in skills:
                for field in ("technical_skills", "technologies", "behavioral_skills"):
                    try:
                        idx = next(i for i, value in enumerate(getattr(profile, field)) if value == skill)
                    except StopIteration:
                        continue
                    sources.append(f"profile.{field}[{idx}]")
                    break
        experience = next((e for a in result.met if a.requirement.category is RequirementCategory.EXPERIENCE for e in a.evidence), None)
        if experience:
            paragraphs.append(f"O perfil também registra a experiência: {experience}.")
            index = next(i for i, e in enumerate(profile.experience) if f"{e.role} — {e.organization}" == experience)
            sources.extend([f"profile.experience[{index}].role", f"profile.experience[{index}].organization"])
        if len(paragraphs) == 1 and not profile.name:
            return None
        paragraphs.append("Atenciosamente,")
        if profile.name:
            paragraphs.append(profile.name)
        return DraftItem(DraftItemType.COVER_LETTER, 0, "Carta de apresentação", "\n\n".join(paragraphs), tuple(dict.fromkeys(sources)))


class AnswerPreparer:
    """Prepara respostas apenas quando existe um valor explicitamente informado."""

    def build(
        self, profile: ProfessionalProfile, criteria: SearchCriteria | None
    ) -> tuple[tuple[DraftItem, ...], tuple[DraftPending, ...]]:
        items: list[DraftItem] = []
        pending: list[DraftPending] = []

        def answer(label: str, content: str | None, source: str | None, key: str, description: str) -> None:
            if content and source:
                items.append(DraftItem(DraftItemType.ANSWER, len(items), label, content, (source,)))
            else:
                pending.append(DraftPending(key, description))

        location = profile.location or (criteria.location if criteria else None)
        location_source = "profile.location" if profile.location else ("criteria.location" if criteria and criteria.location else None)
        answer("Localização", location, location_source, "location", "Informe a localização que deseja usar na candidatura.")
        mode = criteria.work_mode if criteria else None
        mode_value = getattr(mode, "value", mode) if mode else None
        answer("Modalidade", str(mode_value) if mode_value else None, "criteria.work_mode" if mode_value else None, "work_mode", "Informe a modalidade de trabalho desejada.")
        if profile.languages:
            content = ", ".join(f"{language.name}: {language.proficiency.value}" for language in profile.languages)
            items.append(DraftItem(DraftItemType.ANSWER, len(items), "Idiomas", content, tuple(f"profile.languages[{i}].{field}" for i in range(len(profile.languages)) for field in ("name", "proficiency"))))
        else:
            pending.append(DraftPending("languages", "Informe os idiomas e níveis que deseja declarar."))
        if criteria and (criteria.salary_min is not None or criteria.salary_max is not None):
            amounts = [str(value) for value in (criteria.salary_min, criteria.salary_max) if value is not None]
            sources = tuple(f"criteria.{key}" for key, value in (("salary_min", criteria.salary_min), ("salary_max", criteria.salary_max)) if value is not None)
            items.append(DraftItem(DraftItemType.ANSWER, len(items), "Faixa salarial indicada nos critérios", "Faixa salarial buscada: " + " a ".join(amounts), sources))
        else:
            pending.append(DraftPending("salary_expectation", "Informe a pretensão salarial se desejar responder a essa pergunta."))
        pending.append(DraftPending("availability", "Informe sua disponibilidade para início; ela não consta no perfil."))
        pending.append(DraftPending("contact_phone", "Informe um telefone somente se desejar incluí-lo na candidatura."))
        return tuple(items), tuple(pending)


class ApplicationDraftService:
    def __init__(self, validator: FactValidator | None = None) -> None:
        self.validator = validator or FactValidator()
        self.resume_builder = ResumeBuilder()
        self.cover_letter_builder = CoverLetterBuilder()
        self.answer_preparer = AnswerPreparer()

    def generate(
        self,
        user_id: UUID,
        vacancy_id: UUID,
        profile: ProfessionalProfile,
        vacancy: JobVacancy,
        criteria: SearchCriteria | None = None,
        existing: ApplicationDraft | None = None,
    ) -> DraftGeneration:
        generated = list(self.resume_builder.build(profile, vacancy))
        letter = self.cover_letter_builder.build(profile, vacancy)
        if letter:
            generated.append(DraftItem(letter.item_type, len(generated), letter.label, letter.content, letter.sources))
        answers, pendings = self.answer_preparer.build(profile, criteria)
        for answer in answers:
            generated.append(DraftItem(answer.item_type, len(generated), answer.label, answer.content, answer.sources))

        # Na regeneração, preserva os itens editados pelo usuário e acrescenta
        # o novo conteúdo gerado depois deles; nada é descartado silenciosamente.
        preserved = list(existing.items) if existing else []
        edited = [item for item in preserved if item.user_edited]
        for index, item in enumerate(edited):
            edited[index] = DraftItem(item.item_type, index, item.label, item.content, item.sources, True, item.id)
        offset = len(edited)
        generated = [DraftItem(item.item_type, offset + i, item.label, item.content, item.sources) for i, item in enumerate(generated)]
        old_pending = {p.key: p for p in (existing.pending if existing else ())}
        merged_pending = tuple(
            DraftPending(p.key, p.description, old_pending[p.key].resolved, old_pending[p.key].id)
            if p.key in old_pending else p
            for p in pendings
        )
        all_items = tuple(edited + generated)
        self.validator.validate(all_items, profile=profile, vacancy=vacancy, criteria=criteria)
        compatibility = CompatibilityService().evaluate(profile, vacancy)
        draft = ApplicationDraft(
            user_id=user_id,
            vacancy_id=vacancy_id,
            items=all_items,
            pending=merged_pending,
            id=existing.id if existing else uuid4(),
            version=existing.version if existing else 1,
            created_at=existing.created_at if existing else None,
        )
        return DraftGeneration(draft, compatibility.score, compatibility.coverage)

    def patch(
        self,
        draft: ApplicationDraft,
        *,
        edits: dict[UUID, str],
        resolve_pending: set[UUID],
        expected_version: int,
    ) -> ApplicationDraft:
        if draft.version != expected_version:
            raise DraftValidationError("Versão obsoleta do rascunho.")
        known_items = {item.id for item in draft.items}
        known_pending = {item.id for item in draft.pending}
        if not set(edits).issubset(known_items) or not resolve_pending.issubset(known_pending):
            raise DraftValidationError("Item ou pendência não pertence ao rascunho.")
        items = tuple(item.edited(edits[item.id]) if item.id in edits else item for item in draft.items)
        pending = tuple(
            DraftPending(item.key, item.description, True, item.id) if item.id in resolve_pending else item
            for item in draft.pending
        )
        return ApplicationDraft(
            user_id=draft.user_id,
            vacancy_id=draft.vacancy_id,
            items=items,
            pending=pending,
            id=draft.id,
            version=draft.version,
            created_at=draft.created_at,
            updated_at=draft.updated_at,
        )


def _normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in normalized if not unicodedata.combining(char))
