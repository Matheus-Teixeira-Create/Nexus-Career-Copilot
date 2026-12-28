"""Deduplicação de vagas entre múltiplos provedores mantendo rastreabilidade (Issue #59)."""

from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Sequence
import unicodedata

from app.models.job_vacancy import canonicalize_job_url
from app.services.job_search_service import JobSearchItem


def _norm(value: str | None) -> str:
    if not value:
        return ""
    folded = unicodedata.normalize("NFKD", value).casefold()
    return " ".join("".join(c for c in folded if not unicodedata.combining(c)).split())


@dataclass(frozen=True, slots=True)
class DeduplicatedOpportunity:
    """Vaga única com registro das fontes mescladas."""

    item: JobSearchItem
    sources: tuple[str, ...]


class VacancyDeduplicator:
    """Elimina duplicatas entre provedores sem agrupar vagas distintas legítimas.

    Critérios em ordem de prioridade:
    1. Mesmo (provider_id, external_id).
    2. Mesma URL canônica (sem fragmentos ou parâmetros de rastreamento).
    3. Mesma tripla normalizada (company, title, location) quando company existe.
    4. Similaridade textual alta (>= 0.88) de título quando company é idêntica e
       localização é compatível.
    """

    def __init__(self, title_similarity_threshold: float = 0.88) -> None:
        self._threshold = title_similarity_threshold

    def deduplicate(
        self, items: Sequence[JobSearchItem]
    ) -> tuple[list[DeduplicatedOpportunity], int]:
        kept: list[tuple[JobSearchItem, list[str]]] = []
        by_ext_id: dict[tuple[str, str], int] = {}
        by_url: dict[str, int] = {}
        by_fingerprint: dict[tuple[str, str, str], int] = {}
        duplicates = 0

        for item in items:
            vacancy = item.vacancy
            provider = _norm(vacancy.provider_id) or "desconhecido"
            ext_key = (provider, _norm(vacancy.external_id)) if vacancy.external_id else None
            url_key = None
            if vacancy.original_url:
                try:
                    url_key = canonicalize_job_url(vacancy.original_url)
                except ValueError:
                    url_key = None
            company_n = _norm(vacancy.company)
            title_n = _norm(vacancy.title)
            location_n = _norm(vacancy.location)
            fp_key = (company_n, title_n, location_n) if company_n and title_n else None

            match_idx: int | None = None
            if ext_key and ext_key in by_ext_id:
                match_idx = by_ext_id[ext_key]
            elif url_key and url_key in by_url:
                match_idx = by_url[url_key]
            elif fp_key and fp_key in by_fingerprint:
                match_idx = by_fingerprint[fp_key]
            elif company_n and title_n:
                for idx, (existing_item, _srcs) in enumerate(kept):
                    ex_v = existing_item.vacancy
                    if _norm(ex_v.company) != company_n:
                        continue
                    ex_loc = _norm(ex_v.location)
                    if ex_loc and location_n and ex_loc != location_n:
                        continue
                    ratio = SequenceMatcher(None, _norm(ex_v.title), title_n).ratio()
                    if ratio >= self._threshold:
                        match_idx = idx
                        break

            if match_idx is not None:
                duplicates += 1
                existing_item, srcs = kept[match_idx]
                if provider not in srcs:
                    srcs.append(provider)
                # Mantém a versão com descrição mais rica quando a nova é mais completa.
                new_desc_len = len(vacancy.description or "")
                old_desc_len = len(existing_item.vacancy.description or "")
                if new_desc_len > old_desc_len:
                    kept[match_idx] = (item, srcs)
                continue

            new_idx = len(kept)
            kept.append((item, [provider]))
            if ext_key:
                by_ext_id[ext_key] = new_idx
            if url_key:
                by_url[url_key] = new_idx
            if fp_key:
                by_fingerprint[fp_key] = new_idx

        return (
            [DeduplicatedOpportunity(item=item, sources=tuple(srcs)) for item, srcs in kept],
            duplicates,
        )
