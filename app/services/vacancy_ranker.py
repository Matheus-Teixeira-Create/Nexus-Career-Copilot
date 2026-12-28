"""Ranking personalizado e explicável de oportunidades com feedback (Issue #59)."""

from dataclasses import dataclass
from typing import Sequence
import unicodedata
from uuid import UUID

from app.models.search_criteria import SearchCriteria
from app.models.search_feedback import FeedbackSentiment, SearchFeedback
from app.models.user_preference import PreferenceStatus, UserPreference
from app.services.vacancy_deduplicator import DeduplicatedOpportunity


def _norm(value: str | None) -> str:
    if not value:
        return ""
    folded = unicodedata.normalize("NFKD", value).casefold()
    return " ".join("".join(c for c in folded if not unicodedata.combining(c)).split())


@dataclass(frozen=True, slots=True)
class RankedResult:
    """Resultado ranqueado com pontuação transparente e explicação determinística."""

    opportunity: DeduplicatedOpportunity
    ranking_score: float
    breakdown: dict[str, float]
    explanation: str
    explanation_source: str  # "deterministico" | "ia"
    feedback: FeedbackSentiment | None


class VacancyRanker:
    """Combina compatibilidade (#3), critérios (#1/#40), preferências (#58) e feedback."""

    def rank(
        self,
        opportunities: Sequence[DeduplicatedOpportunity],
        *,
        criteria: SearchCriteria,
        preferences: Sequence[UserPreference] = (),
        feedback_items: Sequence[SearchFeedback] = (),
    ) -> list[RankedResult]:
        feedback_by_vacancy: dict[UUID, SearchFeedback] = {
            f.vacancy_id: f for f in feedback_items
        }
        liked_companies: set[str] = {
            _norm(f.company)
            for f in feedback_items
            if f.sentiment is FeedbackSentiment.POSITIVE and f.company
        }
        disliked_companies: set[str] = {
            _norm(f.company)
            for f in feedback_items
            if f.sentiment is FeedbackSentiment.NEGATIVE and f.company
        }
        liked_modes: set[str] = {
            _norm(f.work_mode)
            for f in feedback_items
            if f.sentiment is FeedbackSentiment.POSITIVE and f.work_mode
        }
        disliked_modes: set[str] = {
            _norm(f.work_mode)
            for f in feedback_items
            if f.sentiment is FeedbackSentiment.NEGATIVE and f.work_mode
        }

        desired_companies: set[str] = set()
        for pref in preferences:
            if pref.status is not PreferenceStatus.ACTIVE or pref.negated:
                continue
            if pref.category == "desired_companies" and isinstance(pref.value, list):
                desired_companies.update(_norm(c) for c in pref.value if isinstance(c, str))

        results: list[RankedResult] = []
        for opp in opportunities:
            item = opp.opportunity if hasattr(opp, "opportunity") else opp
            vacancy = item.item.vacancy
            comp = item.item.compatibility

            comp_score = float(comp.score) * 0.60
            criteria_bonus = 0.0
            pref_bonus = 0.0
            feedback_adj = 0.0
            reasons: list[str] = []

            if comp.met:
                met_names = ", ".join(m.requirement.description for m in comp.met[:3])
                reasons.append(f"Requisitos atendidos: {met_names}.")
            if comp.not_evaluable:
                reasons.append(
                    f"{len(comp.not_evaluable)} requisito(s) sem informação suficiente no perfil "
                    "(não penalizado como incompatível)."
                )
            if comp.not_met:
                missing_names = ", ".join(m.requirement.description for m in comp.not_met[:2])
                reasons.append(f"Pontos a revisar: {missing_names}.")

            if criteria.desired_title and _norm(criteria.desired_title) in _norm(vacancy.title):
                criteria_bonus += 15.0
                reasons.append("Título alinhado ao cargo desejado.")
            if criteria.work_mode and vacancy.work_mode and criteria.work_mode == vacancy.work_mode:
                criteria_bonus += 10.0
                reasons.append(f"Modalidade {vacancy.work_mode.value} compatível.")
            if criteria.location and vacancy.location:
                if _norm(criteria.location) in _norm(vacancy.location):
                    criteria_bonus += 8.0
                    reasons.append("Localização compatível com os critérios.")
            if criteria.salary_min is not None and vacancy.salary_max is not None:
                if vacancy.salary_max >= criteria.salary_min:
                    criteria_bonus += 7.0
                    reasons.append("Faixa salarial atende ao mínimo informado.")

            company_n = _norm(vacancy.company)
            mode_n = _norm(vacancy.work_mode.value if vacancy.work_mode else None)
            if company_n and any(dc in company_n for dc in desired_companies if dc):
                pref_bonus += 12.0
                reasons.append("Empresa está entre suas preferências.")

            direct_fb = feedback_by_vacancy.get(item.item.vacancy_id)
            if direct_fb is not None:
                if direct_fb.sentiment is FeedbackSentiment.POSITIVE:
                    feedback_adj += 15.0
                    reasons.append("Marcada como positiva por você.")
                else:
                    feedback_adj -= 30.0
                    reasons.append("Marcada como negativa anteriormente.")
            else:
                if company_n and company_n in liked_companies:
                    feedback_adj += 8.0
                    reasons.append("Semelhante a empresas que você avaliou positivamente.")
                if company_n and company_n in disliked_companies:
                    feedback_adj -= 10.0
                if mode_n and mode_n in liked_modes:
                    feedback_adj += 4.0
                if mode_n and mode_n in disliked_modes and mode_n not in liked_modes:
                    feedback_adj -= 4.0

            total = round(comp_score + criteria_bonus + pref_bonus + feedback_adj, 2)
            breakdown: dict[str, float] = {
                "compatibility": round(comp_score, 2),
                "criteria_alignment": round(criteria_bonus, 2),
                "preferences_bonus": round(pref_bonus, 2),
                "feedback_adjustment": round(feedback_adj, 2),
            }
            explanation = " ".join(reasons) if reasons else (
                "Vaga retornada pelos critérios salvos; informações insuficientes "
                "para avaliação detalhada de requisitos."
            )
            results.append(
                RankedResult(
                    opportunity=item,
                    ranking_score=total,
                    breakdown=breakdown,
                    explanation=explanation,
                    explanation_source="deterministico",
                    feedback=direct_fb.sentiment if direct_fb else None,
                )
            )

        results.sort(
            key=lambda r: (r.ranking_score, r.opportunity.item.compatibility.score),
            reverse=True,
        )
        return results
