"""Serviço de memória persistente de preferências do usuário (Issue #58)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import SearchCriteria
from app.models.user_preference import (
    ALLOWED_PREFERENCE_CATEGORIES,
    LIST_PREFERENCE_CATEGORIES,
    AssistantContradiction,
    PreferencePriority,
    PreferenceSource,
    PreferenceStatus,
    UserPreference,
    normalize_preference_value,
)
from app.repositories.search_criteria_repository import SearchCriteriaRepository
from app.repositories.user_preference_repository import UserPreferenceRepository


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class ExtractedPreference:
    """Preferência candidata extraída pelo assistente antes de persistir."""

    category: str
    value: Any
    priority: PreferencePriority
    source: PreferenceSource
    confidence: float
    negated: bool = False


class PreferenceMemoryService:
    """Gerencia memória persistente, detecção de contradições e sync com Issue #40."""

    def __init__(
        self,
        preference_repo: UserPreferenceRepository | None = None,
        criteria_repo: SearchCriteriaRepository | None = None,
    ) -> None:
        self._preferences = preference_repo or UserPreferenceRepository()
        self._criteria = criteria_repo or SearchCriteriaRepository()

    def seed_from_existing_context(
        self,
        session: Session,
        user_id: UUID,
        profile: ProfessionalProfile | None,
        criteria: SearchCriteria | None,
    ) -> list[UserPreference]:
        """Reaproveita perfil (#2) e critérios (#1/#40) sem sobrescrever memória do usuário."""
        existing = self._preferences.list_by_user(session, user_id, include_removed=True)
        known_categories = {(p.category, p.negated) for p in existing}
        now = _utc_now()

        def _maybe_seed(
            category: str,
            value: Any,
            source: PreferenceSource,
            priority: PreferencePriority,
        ) -> None:
            if value is None or (isinstance(value, (list, tuple)) and not value):
                return
            if (category, False) in known_categories:
                return
            pref = UserPreference(
                id=uuid4(),
                user_id=user_id,
                category=category,
                value=value,
                priority=priority,
                source=source,
                status=PreferenceStatus.ACTIVE,
                confidence=1.0,
                negated=False,
                change_history=(
                    {"event": "seeded", "source": source.value, "at": now.isoformat()},
                ),
                created_at=now,
                updated_at=now,
            )
            self._preferences.upsert(session, pref)
            known_categories.add((category, False))

        if criteria is not None:
            _maybe_seed(
                "professional_area", criteria.professional_area,
                PreferenceSource.CRITERIA_SYNC, PreferencePriority.FLEXIBLE,
            )
            _maybe_seed(
                "desired_title", criteria.desired_title,
                PreferenceSource.CRITERIA_SYNC, PreferencePriority.FLEXIBLE,
            )
            _maybe_seed(
                "work_mode", criteria.work_mode.value if criteria.work_mode else None,
                PreferenceSource.CRITERIA_SYNC, PreferencePriority.FLEXIBLE,
            )
            _maybe_seed(
                "location", criteria.location,
                PreferenceSource.CRITERIA_SYNC, PreferencePriority.FLEXIBLE,
            )
            _maybe_seed(
                "seniority", criteria.seniority,
                PreferenceSource.CRITERIA_SYNC, PreferencePriority.FLEXIBLE,
            )
            _maybe_seed(
                "salary_min", str(criteria.salary_min) if criteria.salary_min is not None else None,
                PreferenceSource.CRITERIA_SYNC, PreferencePriority.FLEXIBLE,
            )
            _maybe_seed(
                "salary_max", str(criteria.salary_max) if criteria.salary_max is not None else None,
                PreferenceSource.CRITERIA_SYNC, PreferencePriority.FLEXIBLE,
            )
            _maybe_seed(
                "skills", list(criteria.skills),
                PreferenceSource.CRITERIA_SYNC, PreferencePriority.FLEXIBLE,
            )

        if profile is not None:
            _maybe_seed(
                "location", profile.location,
                PreferenceSource.PROFILE_REUSED, PreferencePriority.FLEXIBLE,
            )
            profile_skills: list[str] = []
            seen: set[str] = set()
            for group in (profile.technical_skills, profile.technologies):
                for skill in group:
                    norm = skill.strip()
                    if norm and norm.casefold() not in seen:
                        profile_skills.append(norm)
                        seen.add(norm.casefold())
            _maybe_seed(
                "skills", profile_skills[:20],
                PreferenceSource.PROFILE_REUSED, PreferencePriority.FLEXIBLE,
            )

        return self._preferences.list_by_user(session, user_id)

    @staticmethod
    def build_known_context(
        preferences: list[UserPreference],
        profile: ProfessionalProfile | None,
        criteria: SearchCriteria | None,
    ) -> dict[str, Any]:
        """Monta contexto compacto de informações já conhecidas para evitar repetição."""
        context: dict[str, Any] = {
            "preferencias_ativas": {},
            "preferencias_pendentes": {},
            "restricoes_negadas": {},
        }
        for pref in preferences:
            if pref.status is PreferenceStatus.REMOVED or pref.value is None:
                continue
            if pref.negated:
                context["restricoes_negadas"][pref.category] = pref.value
            elif pref.status is PreferenceStatus.ACTIVE:
                context["preferencias_ativas"][pref.category] = {
                    "value": pref.value,
                    "priority": pref.priority.value,
                    "source": pref.source.value,
                }
            elif pref.status is PreferenceStatus.PENDING_CONFIRMATION:
                context["preferencias_pendentes"][pref.category] = pref.value

        if profile is not None:
            profile_info: dict[str, Any] = {}
            if profile.location:
                profile_info["location"] = profile.location
            if profile.experience:
                profile_info["current_or_last_role"] = profile.experience[0].role
            if profile_info:
                context["perfil"] = profile_info

        if criteria is not None:
            context["criterios_salvos"] = criteria.to_dict()

        return context

    @staticmethod
    def detect_contradictions(
        existing: list[UserPreference],
        incoming: list[ExtractedPreference],
    ) -> list[AssistantContradiction]:
        """Detecta conflitos entre novas preferências e memória ativa existente."""
        active_by_category: dict[str, UserPreference] = {
            p.category: p
            for p in existing
            if p.status is PreferenceStatus.ACTIVE and not p.negated and p.value is not None
        }
        contradictions: list[AssistantContradiction] = []
        seen: set[tuple[str, str]] = set()

        for item in incoming:
            if item.category in LIST_PREFERENCE_CATEGORIES or item.value is None:
                continue
            prev = active_by_category.get(item.category)
            if prev is None:
                continue
            prev_val = str(prev.value)
            new_val = str(item.value)
            if item.negated and prev_val.casefold() == new_val.casefold():
                marker = (item.category, f"nao:{new_val.casefold()}")
                if marker not in seen:
                    seen.add(marker)
                    contradictions.append(
                        AssistantContradiction(
                            category=item.category,
                            previous_value=prev_val,
                            new_value=f"não {new_val}",
                            message=(
                                f"Você tinha '{prev_val}' em {item.category}, mas agora "
                                f"excluiu '{new_val}'. Qual preferência deve prevalecer?"
                            ),
                        )
                    )
            elif not item.negated and prev_val.casefold() != new_val.casefold():
                marker = (item.category, new_val.casefold())
                if marker not in seen:
                    seen.add(marker)
                    contradictions.append(
                        AssistantContradiction(
                            category=item.category,
                            previous_value=prev_val,
                            new_value=new_val,
                            message=(
                                f"Encontrei divergência em {item.category}: antes estava "
                                f"'{prev_val}' e agora você mencionou '{new_val}'. "
                                "Deseja atualizar essa preferência?"
                            ),
                        )
                    )
        return contradictions

    def apply_extracted_preferences(
        self,
        session: Session,
        user_id: UUID,
        extracted: list[ExtractedPreference],
        *,
        contradictions: list[AssistantContradiction],
    ) -> list[str]:
        """Persiste preferências sem sobrescrever conflitos nem confirmar inferências incertas."""
        conflicting_categories = {c.category for c in contradictions}
        now = _utc_now()
        updated_categories: list[str] = []

        for item in extracted:
            if item.category not in ALLOWED_PREFERENCE_CATEGORIES:
                continue
            if item.category in conflicting_categories:
                # Não descarta nem sobrescreve silenciosamente preferência em conflito.
                continue

            existing = self._preferences.get_by_category_for_user(
                session, user_id, item.category, negated=item.negated
            )
            # Inferências com confiança abaixo de 0.85 ficam pendentes de confirmação.
            is_certain = (
                item.source is PreferenceSource.USER_DECLARED and item.confidence >= 0.85
            )
            status = (
                PreferenceStatus.ACTIVE
                if is_certain
                else PreferenceStatus.PENDING_CONFIRMATION
            )

            merged_value = item.value
            if (
                existing is not None
                and existing.status is not PreferenceStatus.REMOVED
                and item.category in LIST_PREFERENCE_CATEGORIES
                and isinstance(existing.value, list)
                and isinstance(item.value, list)
            ):
                combined = list(existing.value)
                seen = {str(v).casefold() for v in combined}
                for val in item.value:
                    if str(val).casefold() not in seen:
                        combined.append(val)
                        seen.add(str(val).casefold())
                merged_value = normalize_preference_value(item.category, combined)

            history = list(existing.change_history) if existing else []
            history.append(
                {
                    "event": "extracted",
                    "source": item.source.value,
                    "status": status.value,
                    "at": now.isoformat(),
                }
            )
            pref = UserPreference(
                id=existing.id if existing else uuid4(),
                user_id=user_id,
                category=item.category,
                value=merged_value,
                priority=item.priority,
                source=item.source,
                status=status,
                confidence=item.confidence,
                negated=item.negated,
                change_history=tuple(history[-50:]),
                created_at=existing.created_at if existing else now,
                updated_at=now,
            )
            self._preferences.upsert(session, pref)
            if item.category not in updated_categories:
                updated_categories.append(item.category)

        return updated_categories

    def sync_to_search_criteria(
        self,
        session: Session,
        user_id: UUID,
    ) -> tuple[SearchCriteria, list[str]]:
        """Atualiza SearchCriteria (#1/#40) com base apenas em preferências ativas."""
        prefs = self._preferences.list_by_user(
            session, user_id, status=PreferenceStatus.ACTIVE
        )
        current = self._criteria.get_by_user_id(session, user_id)
        values: dict[str, Any] = current.to_dict() if current else {}
        supported = set(SearchCriteria.__dataclass_fields__)
        synced: list[str] = []

        for pref in prefs:
            if pref.negated or pref.category not in supported or pref.value is None:
                continue
            if pref.category == "skills":
                cur_skills = list(values.get("skills") or [])
                seen = {s.casefold() for s in cur_skills}
                for skill in pref.value if isinstance(pref.value, list) else []:
                    if skill.casefold() not in seen:
                        cur_skills.append(skill)
                        seen.add(skill.casefold())
                values["skills"] = cur_skills
            else:
                values[pref.category] = pref.value
            if pref.category not in synced:
                synced.append(pref.category)

        sal_min = values.get("salary_min")
        sal_max = values.get("salary_max")
        if sal_min is not None and sal_max is not None:
            if Decimal(str(sal_min)) > Decimal(str(sal_max)):
                values.pop("salary_max", None)

        criteria = SearchCriteria.from_dict(values)
        saved = self._criteria.save(session, user_id, criteria)
        return saved, synced

    @staticmethod
    def build_understanding_summary(
        preferences: list[UserPreference],
    ) -> dict[str, Any]:
        """Gera resumo estruturado explicando o que o assistente entendeu."""
        mandatory: list[dict[str, Any]] = []
        flexible: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        profile_reused: list[str] = []

        for pref in preferences:
            if pref.status is PreferenceStatus.REMOVED:
                continue
            entry = pref.to_dict()
            if pref.source is PreferenceSource.PROFILE_REUSED:
                profile_reused.append(pref.category)
            if pref.status is PreferenceStatus.PENDING_CONFIRMATION:
                pending.append(entry)
            elif pref.priority is PreferencePriority.MANDATORY:
                mandatory.append(entry)
            else:
                flexible.append(entry)

        return {
            "mandatory": mandatory,
            "flexible": flexible,
            "pending_confirmation": pending,
            "profile_reused_categories": sorted(set(profile_reused)),
            "total_active": len(mandatory) + len(flexible),
            "total_pending": len(pending),
        }
