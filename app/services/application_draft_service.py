"""Gera rascunhos determinísticos a partir de dados informados pelo usuário."""

from dataclasses import dataclass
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


def _render_known_template(item: DraftItem, roots: dict[str, object]) -> str:
    """Renderiza somente templates fixos e origens previamente permitidas."""
    paths = item.sources
    raw_values = [_resolve(roots, path) for path in paths]
    if any(value is None for value in raw_values):
        raise DraftFactValidationError("Uma origem do rascunho não contém um valor informado.")
    values = [_plain(value) for value in raw_values]
    kind, label = item.item_type, item.label

    if kind is DraftItemType.RESUME_SECTION:
        if label == "Nome" and paths == ("profile.name",):
            return values[0]
        if label == "Resumo profissional" and paths == ("profile.professional_summary",):
            return values[0]
        if label == "Competências":
            if not paths or any(
                not re.fullmatch(
                    r"profile\.(technical_skills|technologies|behavioral_skills)\[\d+\]", path)
                for path in paths
            ):
                raise DraftFactValidationError("As origens de competências não são válidas.")
            return ", ".join(values)
        if label == "Experiência":
            matched = [
                re.fullmatch(
                    r"profile\.experience\[(\d+)\]\.(role|organization|description)",
                    path) for path in paths]
            if (
                len(paths) not in (2, 3)
                or any(match is None for match in matched)
                or len({match.group(1) for match in matched if match}) != 1
                or [
                    match.group(2) for match in matched if match
                ] not in (
                    ["role", "organization"],
                    ["role", "organization", "description"],
                )
            ):
                raise DraftFactValidationError("As origens da experiência não são válidas.")
            return " — ".join(values)
        if label == "Formação":
            allowed = ["degree", "field_of_study", "institution", "description"]
            matched = [
                re.fullmatch(
                    r"profile\.education\[(\d+)\]\.([a-z_]+)",
                    path) for path in paths]
            fields = [match.group(2) for match in matched if match]
            if (
                not paths or any(match is None for match in matched)
                or len({match.group(1) for match in matched if match}) != 1
                or fields != [field for field in allowed if field in fields]
            ):
                raise DraftFactValidationError("As origens da formação não são válidas.")
            return " — ".join(values)
        if label == "Idioma" and len(paths) == 2:
            names = re.fullmatch(r"profile\.languages\[(\d+)\]\.name", paths[0])
            proficiency = re.fullmatch(r"profile\.languages\[(\d+)\]\.proficiency", paths[1])
            if not names or not proficiency or names.group(1) != proficiency.group(1):
                raise DraftFactValidationError("As origens do idioma não são válidas.")
            return f"{values[0]}: {values[1]}"
        if label == "Projeto":
            allowed = ["name", "description", "url"]
            matched = [re.fullmatch(r"profile\.projects\[(\d+)\]\.([a-z]+)", path)
                       for path in paths]
            fields = [match.group(2) for match in matched if match]
            if (
                not fields or fields[0] != "name" or any(match is None for match in matched)
                or len({match.group(1) for match in matched if match}) != 1
                or fields != [field for field in allowed if field in fields]
            ):
                raise DraftFactValidationError("As origens do projeto não são válidas.")
            return " — ".join(values)
        if label == "Curso ou certificação":
            allowed = ["name", "issuer", "credential_url"]
            matched = [
                re.fullmatch(
                    r"profile\.courses_certifications\[(\d+)\]\.([a-z_]+)",
                    path) for path in paths]
            fields = [match.group(2) for match in matched if match]
            if (
                not fields or fields[0] != "name" or any(match is None for match in matched)
                or len({match.group(1) for match in matched if match}) != 1
                or fields != [field for field in allowed if field in fields]
            ):
                raise DraftFactValidationError("As origens da certificação não são válidas.")
            return " — ".join(values)
        if label == "Link profissional" and len(paths) == 2:
            label_path = re.fullmatch(r"profile\.links\[(\d+)\]\.label", paths[0])
            url_path = re.fullmatch(r"profile\.links\[(\d+)\]\.url", paths[1])
            if not label_path or not url_path or label_path.group(1) != url_path.group(1):
                raise DraftFactValidationError("As origens do link não são válidas.")
            return f"{values[0]}: {values[1]}"
        raise DraftFactValidationError("Seção de currículo sem template autorizado.")

    if kind is DraftItemType.COVER_LETTER and label == "Carta de apresentação":
        if not paths or paths[0] != "vacancy.title":
            raise DraftFactValidationError("A carta não referencia o título da vaga.")
        cursor = 1
        title = values[0]
        company = None
        candidate_name = None
        if cursor < len(paths) and paths[cursor] == "vacancy.company":
            company = values[cursor]
            cursor += 1
        if cursor < len(paths) and paths[cursor] == "profile.name":
            candidate_name = values[cursor]
            cursor += 1
        skill_values: list[str] = []
        skill_pattern = re.compile(
            r"profile\.(technical_skills|technologies|behavioral_skills)\[\d+\]")
        while cursor < len(paths) and skill_pattern.fullmatch(paths[cursor]):
            skill_values.append(values[cursor])
            cursor += 1
        experience_values: list[str] = []
        if cursor < len(paths):
            if cursor + 2 != len(paths):
                raise DraftFactValidationError(
                    "As origens da experiência na carta não são válidas.")
            role = re.fullmatch(r"profile\.experience\[(\d+)\]\.role", paths[cursor])
            organization = re.fullmatch(
                r"profile\.experience\[(\d+)\]\.organization", paths[cursor + 1])
            if not role or not organization or role.group(1) != organization.group(1):
                raise DraftFactValidationError(
                    "As origens da experiência na carta não são válidas.")
            experience_values = [values[cursor], values[cursor + 1]]
        paragraphs = [f"Tenho interesse na vaga de {title}" +
                      (f" na {company}" if company else "") + "."]
        if candidate_name:
            paragraphs.append(f"Meu nome é {candidate_name}.")
        if skill_values:
            paragraphs.append(
                "No meu perfil, constam estas competências relacionadas: " +
                ", ".join(skill_values) +
                ".")
        if experience_values:
            paragraphs.append(
                "O perfil também registra a experiência: " +
                " — ".join(experience_values) +
                ".")
        if len(paragraphs) == 1 and not candidate_name:
            raise DraftFactValidationError("A carta não contém fatos profissionais de origem.")
        paragraphs.extend(["Atenciosamente,"] + ([candidate_name] if candidate_name else []))
        return "\n\n".join(paragraphs)

    if kind is DraftItemType.ANSWER:
        if label == "Localização" and len(paths) == 1 and paths[0] in {
                "profile.location", "criteria.location"}:
            return values[0]
        if label == "Modalidade" and paths == ("criteria.work_mode",):
            return values[0]
        if label == "Idiomas":
            if not paths or len(paths) % 2:
                raise DraftFactValidationError("As origens dos idiomas não são válidas.")
            pairs = []
            for index in range(0, len(paths), 2):
                name = re.fullmatch(r"profile\.languages\[(\d+)\]\.name", paths[index])
                level = re.fullmatch(r"profile\.languages\[(\d+)\]\.proficiency", paths[index + 1])
                if not name or not level or name.group(1) != level.group(1):
                    raise DraftFactValidationError("As origens dos idiomas não são válidas.")
                pairs.append(f"{values[index]}: {values[index + 1]}")
            return ", ".join(pairs)
        if label == "Faixa salarial indicada nos critérios":
            allowed = ["criteria.salary_min", "criteria.salary_max"]
            if not paths or paths != tuple(path for path in allowed if path in paths):
                raise DraftFactValidationError("As origens salariais não são válidas.")
            return "Faixa salarial buscada: " + " a ".join(values)
        raise DraftFactValidationError("Resposta sem template autorizado.")

    raise DraftFactValidationError("Tipo de item sem template autorizado.")


class FactValidator:
    """Aceita itens não editados somente se coincidirem com templates conhecidos."""

    def validate(
        self,
        items: tuple[DraftItem, ...],
        *,
        profile: ProfessionalProfile,
        vacancy: JobVacancy,
        criteria: SearchCriteria | None = None,
    ) -> None:
        roots = {"profile": profile, "vacancy": vacancy, "criteria": criteria}
        for item in items:
            if item.user_edited:
                continue
            if not item.sources:
                raise DraftFactValidationError("Todo item gerado precisa de ao menos uma origem.")
            try:
                expected_content = _render_known_template(item, roots)
            except DraftFactValidationError:
                raise
            except (AttributeError, IndexError, KeyError, TypeError):
                raise DraftFactValidationError(
                    "O rascunho referencia uma origem inexistente.") from None
            if item.content != expected_content:
                raise DraftFactValidationError(
                    "O item contém texto fora do template ou valores que não "
                    "correspondem às origens."
                )
            for source in item.sources:
                try:
                    _resolve(roots, source)
                except (AttributeError, IndexError, KeyError, TypeError):
                    raise DraftFactValidationError(
                        "O rascunho referencia uma origem inexistente.") from None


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
                items.append(
                    DraftItem(
                        DraftItemType.RESUME_SECTION,
                        position,
                        label,
                        content,
                        tuple(sources)))
                position += 1

        if profile.name:
            add("Nome", profile.name, ["profile.name"])
        if profile.professional_summary:
            add("Resumo profissional",
                profile.professional_summary,
                ["profile.professional_summary"])

        result = self.compatibility.evaluate(profile, vacancy)
        matched = {e.casefold() for assessment in result.met for e in assessment.evidence}
        skills = [*profile.technical_skills, *profile.technologies, *profile.behavioral_skills]
        ordered_skills = sorted(
            enumerate(skills), key=lambda pair: (
                pair[1].casefold() not in matched, pair[0]))
        if ordered_skills:
            skill_sources = []
            for index, skill in ordered_skills:
                original_index = index
                if original_index < len(profile.technical_skills):
                    path = f"profile.technical_skills[{original_index}]"
                elif original_index < len(profile.technical_skills) + len(profile.technologies):
                    path = f"profile.technologies[{original_index - len(profile.technical_skills)}]"
                else:
                    offset = len(profile.technical_skills) + len(profile.technologies)
                    path = f"profile.behavioral_skills[{original_index - offset}]"
                skill_sources.append(path)
            add("Competências", ", ".join(skill for _, skill in ordered_skills), skill_sources)

        experience_evidence = {
            _normalize(e)
            for assessment in result.met
            if assessment.requirement.category is RequirementCategory.EXPERIENCE
            for e in assessment.evidence
        }
        experiences = list(enumerate(profile.experience))
        experiences.sort(
            key=lambda pair: (
                _normalize(f"{pair[1].role} — {pair[1].organization}") not in experience_evidence,
                pair[0]))
        for index, experience in experiences:
            values = [experience.role, experience.organization]
            sources = [f"profile.experience[{index}].role",
                       f"profile.experience[{index}].organization"]
            if experience.description:
                values.append(experience.description)
                sources.append(f"profile.experience[{index}].description")
            add("Experiência", " — ".join(values), sources)

        for index, education in enumerate(profile.education):
            values = [
                value for value in (
                    education.degree,
                    education.field_of_study,
                    education.institution,
                    education.description) if value]
            paths = [
                name for name in (
                    "degree",
                    "field_of_study",
                    "institution",
                    "description") if getattr(
                    education,
                    name)]
            add("Formação", " — ".join(values), [
                f"profile.education[{index}].{name}" for name in paths])
        for index, language in enumerate(profile.languages):
            add("Idioma", f"{language.name}: {language.proficiency.value}", [
                f"profile.languages[{index}].name", f"profile.languages[{index}].proficiency"])
        for index, project in enumerate(profile.projects):
            values = [project.name] + ([project.description] if project.description else []
                                       ) + ([project.url] if project.url else [])
            paths = [f"profile.projects[{index}].name"] + (
                [f"profile.projects[{index}].description"] if project.description else []) + (
                [f"profile.projects[{index}].url"] if project.url else [])
            add("Projeto", " — ".join(values), paths)
        for index, certification in enumerate(profile.courses_certifications):
            values = (
                [certification.name]
                + ([certification.issuer] if certification.issuer else [])
                + ([certification.credential_url] if certification.credential_url else [])
            )
            paths = [f"profile.courses_certifications[{index}].name"]
            if certification.issuer:
                paths.append(f"profile.courses_certifications[{index}].issuer")
            if certification.credential_url:
                paths.append(f"profile.courses_certifications[{index}].credential_url")
            add("Curso ou certificação", " — ".join(values), paths)
        for index, link in enumerate(profile.links):
            add("Link profissional", f"{link.label}: {link.url}", [
                f"profile.links[{index}].label", f"profile.links[{index}].url"])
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
        skills = [
            e
            for a in result.met
            if a.requirement.category is RequirementCategory.SKILL
            for e in a.evidence
        ]
        if skills:
            paragraphs.append(
                "No meu perfil, constam estas competências relacionadas: " +
                ", ".join(skills) +
                ".")
            for skill in skills:
                for field in ("technical_skills", "technologies", "behavioral_skills"):
                    try:
                        idx = next(
                            i for i,
                            value in enumerate(
                                getattr(
                                    profile,
                                    field)) if value == skill)
                    except StopIteration:
                        continue
                    sources.append(f"profile.{field}[{idx}]")
                    break
        experience = next(
            (
                e
                for a in result.met
                if a.requirement.category is RequirementCategory.EXPERIENCE
                for e in a.evidence
            ),
            None)
        if experience:
            paragraphs.append(f"O perfil também registra a experiência: {experience}.")
            index = next(i for i, e in enumerate(profile.experience)
                         if f"{e.role} — {e.organization}" == experience)
            sources.extend([f"profile.experience[{index}].role",
                           f"profile.experience[{index}].organization"])
        if len(paragraphs) == 1 and not profile.name:
            return None
        paragraphs.append("Atenciosamente,")
        if profile.name:
            paragraphs.append(profile.name)
        return DraftItem(DraftItemType.COVER_LETTER, 0, "Carta de apresentação",
                         "\n\n".join(paragraphs), tuple(dict.fromkeys(sources)))


class AnswerPreparer:
    """Prepara respostas apenas quando existe um valor explicitamente informado."""

    def build(
        self, profile: ProfessionalProfile, criteria: SearchCriteria | None
    ) -> tuple[tuple[DraftItem, ...], tuple[DraftPending, ...]]:
        items: list[DraftItem] = []
        pending: list[DraftPending] = []

        def answer(label: str, content: str | None, source: str |
                   None, key: str, description: str) -> None:
            if content and source:
                items.append(DraftItem(DraftItemType.ANSWER, len(items), label, content, (source,)))
            else:
                pending.append(DraftPending(key, description))

        location = profile.location or (criteria.location if criteria else None)
        location_source = "profile.location" if profile.location else (
            "criteria.location" if criteria and criteria.location else None)
        answer("Localização", location, location_source, "location",
               "Informe a localização que deseja usar na candidatura.")
        mode = criteria.work_mode if criteria else None
        mode_value = getattr(mode, "value", mode) if mode else None
        answer(
            "Modalidade",
            str(mode_value) if mode_value else None,
            "criteria.work_mode" if mode_value else None,
            "work_mode",
            "Informe a modalidade de trabalho desejada.")
        if profile.languages:
            content = ", ".join(
                f"{language.name}: {language.proficiency.value}" for language in profile.languages)
            items.append(
                DraftItem(
                    DraftItemType.ANSWER,
                    len(items),
                    "Idiomas",
                    content,
                    tuple(
                        f"profile.languages[{i}].{field}" for i in range(
                            len(
                                profile.languages)) for field in (
                            "name",
                            "proficiency"))))
        else:
            pending.append(
                DraftPending(
                    "languages",
                    "Informe os idiomas e níveis que deseja declarar."))
        if criteria and (criteria.salary_min is not None or criteria.salary_max is not None):
            amounts = [
                str(value) for value in (
                    criteria.salary_min,
                    criteria.salary_max) if value is not None]
            sources = tuple(
                f"criteria.{key}"
                for key, value in (
                    ("salary_min", criteria.salary_min),
                    ("salary_max", criteria.salary_max),
                )
                if value is not None
            )
            items.append(
                DraftItem(
                    DraftItemType.ANSWER,
                    len(items),
                    "Faixa salarial indicada nos critérios",
                    "Faixa salarial buscada: " +
                    " a ".join(amounts),
                    sources))
        else:
            pending.append(
                DraftPending(
                    "salary_expectation",
                    "Informe a pretensão salarial se desejar responder a essa pergunta."))
        pending.append(
            DraftPending(
                "availability",
                "Informe sua disponibilidade para início; ela não consta no perfil."))
        pending.append(
            DraftPending(
                "contact_phone",
                "Informe um telefone somente se desejar incluí-lo na candidatura."))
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
            generated.append(
                DraftItem(
                    letter.item_type,
                    len(generated),
                    letter.label,
                    letter.content,
                    letter.sources))
        answers, pendings = self.answer_preparer.build(profile, criteria)
        for answer in answers:
            generated.append(
                DraftItem(
                    answer.item_type,
                    len(generated),
                    answer.label,
                    answer.content,
                    answer.sources))

        edited = sorted(
            (item for item in (existing.items if existing else ()) if item.user_edited),
            key=lambda item: (item.position, str(item.id)),
        )
        edited_positions = {item.position for item in edited}
        retained_generated: list[DraftItem] = []
        conflicts: list[DraftPending] = []
        for item in generated:
            conflicting_edit = next(
                (
                    edit for edit in edited
                    if (
                        (item.position in edited_positions and edit.position == item.position)
                        or (item.item_type, item.label) == (edit.item_type, edit.label)
                    )
                ),
                None,
            )
            if conflicting_edit is not None:
                conflicts.append(
                    DraftPending(
                        f"regeneration_conflict_{conflicting_edit.id.hex}_{item.position}",
                        f"A seção '{item.label}'"
                        + " foi regenerada, mas a edição do usuário foi preservada"
                        + " no lugar; revise-a manualmente.",
                    )
                )
                continue
            retained_generated.append(item)

        combined = sorted(
            [*edited, *retained_generated],
            key=lambda item: (item.position, 0 if item.user_edited else 1, str(item.id)),
        )
        all_items = tuple(
            DraftItem(
                item.item_type,
                index,
                item.label,
                item.content,
                item.sources,
                item.user_edited,
                item.id)
            for index, item in enumerate(combined)
        )
        old_pending = {p.key: p for p in (existing.pending if existing else ())}
        current_pending = [
            DraftPending(p.key, p.description, old_pending[p.key].resolved, old_pending[p.key].id)
            if p.key in old_pending else p
            for p in (*pendings, *conflicts)
        ]
        merged_pending = tuple(current_pending)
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
        items = tuple(item.edited(edits[item.id])
                      if item.id in edits else item for item in draft.items)
        pending = tuple(
            DraftPending(
                item.key,
                item.description,
                True,
                item.id) if item.id in resolve_pending else item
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
