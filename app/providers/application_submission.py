"""Contrato separado para provedores futuros de envio de candidaturas."""

from typing import Protocol, TypeVar


SubmissionRequest = TypeVar("SubmissionRequest")
SubmissionResult = TypeVar("SubmissionResult")


class ApplicationSubmissionProvider(Protocol[SubmissionRequest, SubmissionResult]):
    """Porta tipada para envio futuro; não é usada nem implementada nesta Issue."""

    @property
    def provider_id(self) -> str: ...

    async def submit(self, request: SubmissionRequest) -> SubmissionResult: ...
