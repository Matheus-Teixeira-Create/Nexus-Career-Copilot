"""Schemas de entrada e saída para o AI Gateway."""

from pydantic import BaseModel, Field, confloat


class AICompletionRequest(BaseModel):
    contents: str = Field(..., min_length=1, description="Texto da requisição de IA.")
    task_complexity: str = Field(
        default="simples",
        description="Complexidade da tarefa: simples, media ou complexa.",
    )
    requires_no_training: bool = Field(
        default=False,
        description="Se True, exige provedor que não use conteúdo para treinamento.",
    )
    consent_for_external_processing: bool = Field(
        default=False,
        description="Consentimento explícito para processamento externo.",
    )
    max_tokens: int | None = Field(
        default=None, ge=1, description="Número máximo de tokens de saída."
    )
    temperature: confloat(ge=0.0, le=2.0) | None = Field(
        default=None, description="Temperatura de amostragem (0.0 a 2.0)."
    )
    use_cache: bool = Field(
        default=True, description="Se deve usar cache de resposta."
    )


class AICompletionResponse(BaseModel):
    content: str
    model_used: str
    provider_used: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    cached: bool = False


class QuotaStatusResponse(BaseModel):
    user_id: str
    daily_messages_used: int
    daily_messages_limit: int
    daily_evaluations_used: int
    daily_evaluations_limit: int
    global_used: int
    global_limit: int
    remaining_messages: int
    remaining_evaluations: int
    is_available: bool
    reset_at: str
