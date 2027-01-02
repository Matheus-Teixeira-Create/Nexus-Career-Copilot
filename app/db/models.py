"""Mapeamentos ORM separados dos modelos de domínio."""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class UserORM(Base):
    """Conta de usuário; campos de autenticação aceitam nulos na migração legada."""

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now)
    email: Mapped[str | None] = mapped_column(String(320))
    email_normalized: Mapped[str | None] = mapped_column(String(320))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true())
    email_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false())
    search_criteria: Mapped["SearchCriteriaORM | None"] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )
    professional_profile: Mapped["ProfessionalProfileORM | None"] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )
    auth_sessions: Mapped[list["AuthSessionORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    saved_vacancies: Mapped[list["SavedJobORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    application_drafts: Mapped[list["ApplicationDraftORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    applications: Mapped[list["ApplicationORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    nexus_activities: Mapped[list["NexusActivityORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    social_identities: Mapped[list["SocialIdentityORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    account_delete_requests: Mapped[list["AccountDeleteRequestORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    agent_tasks: Mapped[list["AgentTaskORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    task_schedules: Mapped[list["TaskScheduleORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    notifications: Mapped[list["NotificationORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    notification_preferences: Mapped[list["NotificationPreferenceORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    push_subscriptions: Mapped[list["PushSubscriptionORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    search_criteria_sessions: Mapped[list["SearchCriteriaSessionORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    user_preferences: Mapped[list["UserPreferenceORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    assistant_conversations: Mapped[list["AssistantConversationORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    search_feedback: Mapped[list["SearchFeedbackORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    intelligent_search_runs: Mapped[list["IntelligentSearchRunORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    action_approvals: Mapped[list["ActionApprovalORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    autonomy_config: Mapped["AutonomyConfigORM | None"] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True, uselist=False,
    )
    documents: Mapped[list["DocumentORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    curriculum_conversations: Mapped[list["CurriculumConversationORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    curriculum_versions: Mapped[list["CurriculumVersionORM"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True,
    )
    full_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    phone_e164: Mapped[str | None] = mapped_column(String(32), nullable=True)
    phone_consent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    phone_consent_version: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )


class EmailVerificationTokenORM(Base):
    """Token de uso único para confirmar o endereço de e-mail da conta."""

    __tablename__ = "email_verification_tokens"
    __table_args__ = (
        Index("uq_email_verification_token_hash", "token_hash", unique=True),
        Index("ix_email_verification_tokens_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


Index("uq_users_email_normalized", UserORM.email_normalized, unique=True)


class PasswordResetTokenORM(Base):
    """Token de uso único para redefinição de senha (esqueci minha senha)."""

    __tablename__ = "password_reset_tokens"
    __table_args__ = (
        Index("uq_password_reset_token_hash", "token_hash", unique=True),
        Index("ix_password_reset_tokens_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthSessionORM(Base):
    """Sessão revogável associada a um usuário autenticado."""

    __tablename__ = "auth_sessions"
    __table_args__ = (Index("ix_auth_sessions_user_id", "user_id"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    csrf_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    user: Mapped[UserORM] = relationship(back_populates="auth_sessions")
    refresh_tokens: Mapped[list["RefreshTokenORM"]] = relationship(
        back_populates="auth_session", cascade="all, delete-orphan", passive_deletes=True
    )


class RefreshTokenORM(Base):
    """Histórico de hashes de refresh token para rotação e detecção de replay."""

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        Index("uq_refresh_tokens_token_hash", "token_hash", unique=True),
        Index("ix_refresh_tokens_session_id", "session_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("auth_sessions.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("refresh_tokens.id", ondelete="SET NULL")
    )

    auth_session: Mapped[AuthSessionORM] = relationship(back_populates="refresh_tokens")


class SearchCriteriaORM(Base):
    """Critérios de busca persistidos, um conjunto por usuário."""

    __tablename__ = "search_criteria"
    __table_args__ = (UniqueConstraint("user_id", name="uq_search_criteria_user"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(nullable=False, default=1, server_default=text("1"))
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    professional_area: Mapped[str | None] = mapped_column(String(200))
    desired_title: Mapped[str | None] = mapped_column(String(200))
    work_mode: Mapped[str | None] = mapped_column(String(30))
    location: Mapped[str | None] = mapped_column(String(200))
    seniority: Mapped[str | None] = mapped_column(String(100))
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))

    user: Mapped[UserORM] = relationship(back_populates="search_criteria")
    skills: Mapped[list["SearchCriteriaSkillORM"]] = relationship(
        back_populates="criteria",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SearchCriteriaSkillORM.position",
    )

    __mapper_args__ = {"version_id_col": version}


class SearchCriteriaSkillORM(Base):
    """Competência pertencente aos critérios de busca."""

    __tablename__ = "search_criteria_skills"
    __table_args__ = (UniqueConstraint("criteria_id", "name", name="uq_search_skill_name"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    criteria_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("search_criteria.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    position: Mapped[int] = mapped_column(nullable=False, default=0)

    criteria: Mapped[SearchCriteriaORM] = relationship(back_populates="skills")


class SearchCriteriaSessionORM(Base):
    """Sessão conversacional de critérios de busca, isolada por usuário."""

    __tablename__ = "search_criteria_sessions"
    __table_args__ = (
        Index("ix_search_criteria_sessions_user_updated", "user_id", "updated_at"),
        CheckConstraint(
            "status IN ('rascunho', 'aguardando_esclarecimento', "
            "'pronto_para_confirmar', 'confirmado')",
            name="ck_search_criteria_sessions_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="rascunho", server_default="rascunho"
    )
    messages_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    draft_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    confirmed_snapshot_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    change_history_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    ai_provider_used: Mapped[str | None] = mapped_column(String(80), nullable=True)
    ai_model_used: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[UserORM] = relationship(back_populates="search_criteria_sessions")

    __mapper_args__ = {"version_id_col": version}


class UserPreferenceORM(Base):
    """Preferência persistente do usuário na memória do assistente central."""

    __tablename__ = "user_preferences"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "category", "negated",
            name="uq_user_preferences_user_category_negated",
        ),
        Index("ix_user_preferences_user_status_updated", "user_id", "status", "updated_at"),
        CheckConstraint(
            "priority IN ('obrigatorio', 'flexivel')",
            name="ck_user_preferences_priority",
        ),
        CheckConstraint(
            "source IN ('usuario', 'perfil', 'ia_sugerida', 'criterios', 'edicao_manual')",
            name="ck_user_preferences_source",
        ),
        CheckConstraint(
            "status IN ('ativo', 'pendente_confirmacao', 'removido')",
            name="ck_user_preferences_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    value_json: Mapped[object] = mapped_column(JSON, nullable=True)
    priority: Mapped[str] = mapped_column(
        String(20), nullable=False, default="flexivel", server_default="flexivel"
    )
    source: Mapped[str] = mapped_column(
        String(30), nullable=False, default="usuario", server_default="usuario"
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="ativo", server_default="ativo"
    )
    confidence: Mapped[float] = mapped_column(
        Numeric(4, 2), nullable=False, default=1.0, server_default=text("1.00")
    )
    negated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    change_history_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="user_preferences")

    __mapper_args__ = {"version_id_col": version}


class AssistantConversationORM(Base):
    """Conversa persistente com o assistente central do Nexus (Issue #58)."""

    __tablename__ = "assistant_conversations"
    __table_args__ = (
        Index("ix_assistant_conversations_user_updated", "user_id", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(
        String(200), nullable=False, default="Nova conversa", server_default="Nova conversa"
    )
    messages_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_intent: Mapped[str | None] = mapped_column(String(120), nullable=True)
    contradictions_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    questions_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    synced_criteria_fields_json: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list
    )
    ai_provider_used: Mapped[str | None] = mapped_column(String(80), nullable=True)
    ai_model_used: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="assistant_conversations")

    __mapper_args__ = {"version_id_col": version}


class SearchFeedbackORM(Base):
    """Feedback positivo ou negativo de recomendações, isolado por usuário."""

    __tablename__ = "search_feedback"
    __table_args__ = (
        UniqueConstraint("user_id", "vacancy_id", name="uq_search_feedback_user_vacancy"),
        Index("ix_search_feedback_user_updated", "user_id", "updated_at"),
        CheckConstraint(
            "sentiment IN ('positivo', 'negativo')",
            name="ck_search_feedback_sentiment",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    vacancy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_vacancies.id", ondelete="CASCADE"), nullable=False
    )
    sentiment: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    company: Mapped[str | None] = mapped_column(String(200), nullable=True)
    work_mode: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="search_feedback")


class IntelligentSearchRunORM(Base):
    """Histórico persistente de buscas inteligentes (diárias e sob demanda)."""

    __tablename__ = "intelligent_search_runs"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "window_key", name="uq_intelligent_search_runs_user_window"
        ),
        Index("ix_intelligent_search_runs_user_started", "user_id", "started_at"),
        CheckConstraint(
            "trigger IN ('sob_demanda', 'diaria')",
            name="ck_intelligent_search_runs_trigger",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    trigger: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    provider_ids_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    failures_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    total_raw: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_unique: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deduplicated_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    window_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    finished_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="intelligent_search_runs")


class ActionApprovalORM(Base):
    """Solicitação auditável de aprovação para ação externa sensível (Issue #60)."""

    __tablename__ = "agent_action_approvals"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "idempotency_key", name="uq_agent_action_approvals_user_idempotency"
        ),
        Index("ix_agent_action_approvals_user_status", "user_id", "status", "created_at"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'executed')",
            name="ck_agent_action_approvals_status",
        ),
        CheckConstraint(
            "action_type IN ('application_submission', 'document_sharing', "
            "'external_message', 'ai_external_processing')",
            name="ck_agent_action_approvals_action_type",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    action_type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    summary: Mapped[str] = mapped_column(String(240), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    decision_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    decided_by_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="action_approvals")

    __mapper_args__ = {"version_id_col": version}


class AutonomyConfigORM(Base):
    """Configuração de autonomia do Nexus Agent, uma por usuário (Issue #60)."""

    __tablename__ = "agent_autonomy_configs"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_agent_autonomy_configs_user"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    auto_job_search: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    auto_compatibility_analysis: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    auto_draft_preparation: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    require_approval_for_external_actions: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="autonomy_config")

    __mapper_args__ = {"version_id_col": version}


class ProfessionalProfileORM(Base):
    """Dados escalares do perfil profissional, um por usuário."""

    __tablename__ = "professional_profiles"
    __table_args__ = (UniqueConstraint("user_id", name="uq_professional_profile_user"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(nullable=False, default=1, server_default=text("1"))
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str | None] = mapped_column(String(200))
    professional_summary: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(200))

    user: Mapped[UserORM] = relationship(back_populates="professional_profile")
    skills: Mapped[list["ProfessionalSkillORM"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ProfessionalSkillORM.position",
    )
    education: Mapped[list["EducationORM"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", passive_deletes=True,
        order_by="EducationORM.position",
    )
    experiences: Mapped[list["ExperienceORM"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ExperienceORM.position",
    )
    languages: Mapped[list["LanguageORM"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", passive_deletes=True,
        order_by="LanguageORM.position",
    )
    projects: Mapped[list["ProjectORM"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ProjectORM.position",
    )
    certifications: Mapped[list["CourseCertificationORM"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", passive_deletes=True,
        order_by="CourseCertificationORM.position",
    )
    links: Mapped[list["ProfessionalLinkORM"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ProfessionalLinkORM.position",
    )

    __mapper_args__ = {"version_id_col": version}


class ProfessionalSkillORM(Base):
    """Competência técnica, comportamental ou tecnologia do perfil."""

    __tablename__ = "professional_skills"
    __table_args__ = (UniqueConstraint("profile_id", "category", "name", name="uq_profile_skill"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("professional_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    position: Mapped[int] = mapped_column(nullable=False, default=0)

    profile: Mapped[ProfessionalProfileORM] = relationship(back_populates="skills")


class EducationORM(Base):
    __tablename__ = "educations"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("professional_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    institution: Mapped[str] = mapped_column(String(200), nullable=False)
    degree: Mapped[str | None] = mapped_column(String(200))
    field_of_study: Mapped[str | None] = mapped_column(String(200))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    description: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int] = mapped_column(nullable=False, default=0)

    profile: Mapped[ProfessionalProfileORM] = relationship(back_populates="education")


class ExperienceORM(Base):
    __tablename__ = "experiences"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("professional_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    organization: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(200), nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    description: Mapped[str | None] = mapped_column(Text)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    position: Mapped[int] = mapped_column(nullable=False, default=0)

    profile: Mapped[ProfessionalProfileORM] = relationship(back_populates="experiences")


class LanguageORM(Base):
    __tablename__ = "profile_languages"
    __table_args__ = (UniqueConstraint("profile_id", "name", name="uq_profile_language"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("professional_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    proficiency: Mapped[str] = mapped_column(String(30), nullable=False)
    position: Mapped[int] = mapped_column(nullable=False, default=0)

    profile: Mapped[ProfessionalProfileORM] = relationship(back_populates="languages")


class ProjectORM(Base):
    __tablename__ = "profile_projects"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("professional_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(1000))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    position: Mapped[int] = mapped_column(nullable=False, default=0)

    profile: Mapped[ProfessionalProfileORM] = relationship(back_populates="projects")


class CourseCertificationORM(Base):
    __tablename__ = "course_certifications"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("professional_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    issuer: Mapped[str | None] = mapped_column(String(200))
    issue_date: Mapped[date | None] = mapped_column(Date)
    expiration_date: Mapped[date | None] = mapped_column(Date)
    credential_url: Mapped[str | None] = mapped_column(String(1000))
    position: Mapped[int] = mapped_column(nullable=False, default=0)

    profile: Mapped[ProfessionalProfileORM] = relationship(back_populates="certifications")


class ProfessionalLinkORM(Base):
    __tablename__ = "professional_links"
    __table_args__ = (UniqueConstraint("profile_id", "url", name="uq_profile_link_url"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("professional_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    position: Mapped[int] = mapped_column(nullable=False, default=0)

    profile: Mapped[ProfessionalProfileORM] = relationship(back_populates="links")


class JobVacancyORM(Base):
    """Catálogo compartilhado de vagas, sem owner user_id."""

    __tablename__ = "job_vacancies"
    __table_args__ = (
        Index("uq_job_vacancy_provider_external_id", "provider_id", "external_id", unique=True),
        Index("ix_job_vacancies_company", "company"),
        Index(
            "uq_job_vacancy_provider_canonical_without_external_id",
            "provider_id",
            "canonical_url",
            unique=True,
            postgresql_where=text("provider_id IS NOT NULL AND external_id IS NULL"),
            sqlite_where=text("provider_id IS NOT NULL AND external_id IS NULL"),
        ),
        Index(
            "uq_job_vacancy_canonical_url_without_provider",
            "canonical_url",
            unique=True,
            postgresql_where=text("provider_id IS NULL"),
            sqlite_where=text("provider_id IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    professional_area: Mapped[str | None] = mapped_column(String(200))
    provider_id: Mapped[str | None] = mapped_column(String(80))
    external_id: Mapped[str | None] = mapped_column(String(300))
    company: Mapped[str | None] = mapped_column(String(200))
    original_url: Mapped[str | None] = mapped_column(String(2048))
    canonical_url: Mapped[str | None] = mapped_column(String(2048))
    description: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(300))
    work_mode: Mapped[str | None] = mapped_column(String(30))
    seniority: Mapped[str | None] = mapped_column(String(100))
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    published_at: Mapped[date | None] = mapped_column(Date)
    expires_at: Mapped[date | None] = mapped_column(Date)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    requirements: Mapped[list["JobRequirementORM"]] = relationship(
        back_populates="vacancy", cascade="all, delete-orphan", passive_deletes=True,
        order_by="JobRequirementORM.position",
    )
    saved_by_users: Mapped[list["SavedJobORM"]] = relationship(
        back_populates="vacancy", cascade="all, delete-orphan", passive_deletes=True
    )
    application_drafts: Mapped[list["ApplicationDraftORM"]] = relationship(
        back_populates="vacancy", passive_deletes="all"
    )
    applications: Mapped[list["ApplicationORM"]] = relationship(
        back_populates="vacancy", passive_deletes="all"
    )


class JobRequirementORM(Base):
    __tablename__ = "job_requirements"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    vacancy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_vacancies.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    importance: Mapped[str] = mapped_column(String(30), nullable=False)
    minimum_proficiency: Mapped[str | None] = mapped_column(String(30))
    minimum_years: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    position: Mapped[int] = mapped_column(nullable=False, default=0)

    vacancy: Mapped[JobVacancyORM] = relationship(back_populates="requirements")


class SavedJobORM(Base):
    """Associação pessoal entre um usuário e uma vaga do catálogo compartilhado."""

    __tablename__ = "saved_job_vacancies"
    __table_args__ = (
        UniqueConstraint("user_id", "vacancy_id", name="uq_saved_job_user_vacancy"),
        Index("ix_saved_job_user_saved_at", "user_id", "saved_at"),
        Index("ix_saved_job_vacancy_id", "vacancy_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    vacancy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_vacancies.id", ondelete="CASCADE"), nullable=False
    )
    saved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now)

    user: Mapped[UserORM] = relationship(back_populates="saved_vacancies")
    vacancy: Mapped[JobVacancyORM] = relationship(back_populates="saved_by_users")


class ApplicationDraftORM(Base):
    """Rascunho pessoal; a vaga usa RESTRICT para impedir exclusão silenciosa."""

    __tablename__ = "application_drafts"
    __table_args__ = (
        UniqueConstraint("user_id", "vacancy_id", name="uq_application_draft_user_vacancy"),
        Index("ix_application_drafts_user_updated", "user_id", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    vacancy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_vacancies.id", ondelete="RESTRICT"), nullable=False
    )
    version: Mapped[int] = mapped_column(nullable=False, default=1, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(
            timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now)

    user: Mapped[UserORM] = relationship(back_populates="application_drafts")
    vacancy: Mapped[JobVacancyORM] = relationship(back_populates="application_drafts")
    items: Mapped[list["ApplicationDraftItemORM"]] = relationship(
        back_populates="draft", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ApplicationDraftItemORM.position",
    )
    pending: Mapped[list["ApplicationDraftPendingORM"]] = relationship(
        back_populates="draft", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ApplicationDraftPendingORM.key",
    )

    __mapper_args__ = {"version_id_col": version}


class ApplicationDraftItemORM(Base):
    __tablename__ = "application_draft_items"
    __table_args__ = (Index("ix_application_draft_items_draft_id", "draft_id"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    draft_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("application_drafts.id", ondelete="CASCADE"), nullable=False
    )
    item_type: Mapped[str] = mapped_column(String(30), nullable=False)
    position: Mapped[int] = mapped_column(nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sources: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    user_edited: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"))

    draft: Mapped[ApplicationDraftORM] = relationship(back_populates="items")


class ApplicationDraftPendingORM(Base):
    __tablename__ = "application_draft_pending"
    __table_args__ = (
        UniqueConstraint("draft_id", "key", name="uq_application_draft_pending_key"),
        Index("ix_application_draft_pending_draft_id", "draft_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    draft_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("application_drafts.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    resolved: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"))

    draft: Mapped[ApplicationDraftORM] = relationship(back_populates="pending")


class ApplicationORM(Base):
    """Registro pessoal de candidatura; não realiza envio a plataformas."""

    __tablename__ = "applications"
    __table_args__ = (
        CheckConstraint(
            "status IN ('preparing', 'ready_to_submit', 'submitted', 'under_review', "
            "'interview', 'rejected', 'cancelled', 'submission_error')",
            name="ck_applications_status",
        ),
        CheckConstraint("version >= 1", name="ck_applications_version_positive"),
        CheckConstraint(
            "status != 'submitted' OR applied_at IS NOT NULL",
            name="ck_applications_submitted_has_applied_at",
        ),
        Index("ix_applications_user_created", "user_id", "created_at"),
        Index(
            "uq_applications_active_user_vacancy",
            "user_id",
            "vacancy_id",
            unique=True,
            postgresql_where=text("status NOT IN ('rejected', 'cancelled')"),
            sqlite_where=text("status NOT IN ('rejected', 'cancelled')"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    vacancy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_vacancies.id", ondelete="RESTRICT"), nullable=False
    )
    draft_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("application_drafts.id", ondelete="SET NULL")
    )
    vacancy_title: Mapped[str] = mapped_column(String(200), nullable=False)
    company_name: Mapped[str | None] = mapped_column(String(200))
    platform: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="preparing")
    applied_at: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(String(2000))
    version: Mapped[int] = mapped_column(nullable=False, default=1, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(
            timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now)

    user: Mapped[UserORM] = relationship(back_populates="applications")
    vacancy: Mapped[JobVacancyORM] = relationship(back_populates="applications")
    draft: Mapped[ApplicationDraftORM | None] = relationship()
    snapshot: Mapped[list["ApplicationSnapshotORM"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ApplicationSnapshotORM.position",
    )
    history: Mapped[list["ApplicationHistoryORM"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ApplicationHistoryORM.occurred_at",
    )
    __mapper_args__ = {"version_id_col": version}


class ApplicationSnapshotORM(Base):
    """Cópia criada uma vez junto à candidatura, sem operações de edição."""

    __tablename__ = "application_snapshots"
    __table_args__ = (Index("ix_application_snapshots_application", "application_id"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    item_type: Mapped[str] = mapped_column(String(30), nullable=False)
    position: Mapped[int] = mapped_column(nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    application: Mapped[ApplicationORM] = relationship(back_populates="snapshot")


class ApplicationHistoryORM(Base):
    """Evento append-only produzido pelos serviços da aplicação."""

    __tablename__ = "application_history"
    __table_args__ = (
        CheckConstraint("origin = 'user'", name="ck_application_history_origin_user"),
        Index("ix_application_history_application_time", "application_id", "occurred_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now)
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(30))
    new_status: Mapped[str | None] = mapped_column(String(30))
    changed_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    origin: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="user",
        server_default="user")
    application: Mapped[ApplicationORM] = relationship(back_populates="history")


class NexusActivityORM(Base):
    """Auditoria sem texto livre nem conteúdo pessoal do usuário."""

    __tablename__ = "nexus_activities"
    __table_args__ = (
        Index("ix_nexus_activities_user_occurred", "user_id", "occurred_at"),
        CheckConstraint(
            "items_count IS NULL OR items_count >= 0",
            name="ck_nexus_activity_items_count_nonnegative"),
        CheckConstraint(
            "activity_type IN ('job_search', 'compatibility_analysis', 'draft_prepared')",
            name="ck_nexus_activity_type",
        ),
        CheckConstraint(
            "result IN ('success', 'failed', 'blocked')",
            name="ck_nexus_activity_result"),
        CheckConstraint(
            "reason_code IS NULL OR reason_code IN "
            "('no_providers_configured', 'profile_missing', 'criteria_missing', "
            "'vacancy_not_found', "
            "'providers_unavailable', 'partial_provider_failure', "
            "'draft_preparation_failed', 'draft_conflict')",
            name="ck_nexus_activity_reason_code",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now)
    activity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    result: Mapped[str] = mapped_column(String(20), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(50))
    vacancy_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_vacancies.id", ondelete="SET NULL")
    )
    draft_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("application_drafts.id", ondelete="SET NULL")
    )
    items_count: Mapped[int | None] = mapped_column()

    user: Mapped[UserORM] = relationship(back_populates="nexus_activities")


class SocialIdentityORM(Base):
    """Vínculo entre uma conta Nexus e um provedor social externo.

    O par (provider, subject) identifica de forma estável a conta no provedor
    e nunca é reutilizado como e-mail da conta Nexus.
    """

    __tablename__ = "social_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="uq_social_identity_provider_subject"),
        UniqueConstraint("user_id", "provider", name="uq_social_identity_user_provider"),
        Index("ix_social_identities_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    subject: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="social_identities")


class AccountDeleteRequestORM(Base):
    """Link de uso único para exclusão de conta sem senha (login social)."""

    __tablename__ = "account_delete_requests"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_account_delete_request_token_hash"),
        Index("ix_account_delete_requests_user_id", "user_id"),
        Index("ix_account_delete_requests_expires_at", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[UserORM] = relationship(back_populates="account_delete_requests")


class RateLimitEventORM(Base):
    """Contagem atômica de eventos de rate limiting por chave e janela."""

    __tablename__ = "rate_limit_events"
    __table_args__ = (
        UniqueConstraint("key", "window_end", name="uq_rate_limit_events_key_window"),
        Index("ix_rate_limit_events_key", "key"),
        Index("ix_rate_limit_events_window_end", "window_end"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(512), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    hits: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )


class AgentTaskORM(Base):
    """Tarefa persistente executada pelo Nexus Agent, isolada por usuário."""

    __tablename__ = "agent_tasks"
    __table_args__ = (
        CheckConstraint(
            "task_type IN ('job_search', 'compatibility_check', 'draft_preparation', "
            "'ai_summary', 'maintenance')",
            name="ck_agent_tasks_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'paused', 'cancelled')",
            name="ck_agent_tasks_status",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_agent_tasks_attempt_nonnegative"),
        CheckConstraint(
            "max_attempts >= 1 AND max_attempts <= 10",
            name="ck_agent_tasks_max_attempts_range",
        ),
        CheckConstraint("ai_calls_count >= 0", name="ck_agent_tasks_ai_calls_nonnegative"),
        CheckConstraint("version >= 1", name="ck_agent_tasks_version_positive"),
        Index("ix_agent_tasks_user_created", "user_id", "created_at"),
        Index("ix_agent_tasks_status_next_run", "status", "next_run_at"),
        Index("ix_agent_tasks_status_lease", "status", "lease_expires_at"),
        Index(
            "uq_agent_tasks_user_idempotency_key",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
            sqlite_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    task_type: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(160))
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    result_summary: Mapped[dict | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(60))
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, server_default=text("3")
    )
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_id: Mapped[str | None] = mapped_column(String(80))
    approved_by_user: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    requires_ai: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    ai_calls_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="agent_tasks")
    activities: Mapped[list["TaskActivityORM"]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="TaskActivityORM.occurred_at",
    )

    __mapper_args__ = {"version_id_col": version}


class TaskActivityORM(Base):
    """Histórico append-only das atividades técnicas de execução das tarefas."""

    __tablename__ = "task_activities"
    __table_args__ = (
        CheckConstraint(
            "activity_type IN ('created', 'queued', 'started', 'completed', 'failed', "
            "'retry_scheduled', 'paused', 'resumed', 'cancelled', 'recovered', "
            "'ai_skipped', 'ai_called', 'ai_failed', 'rate_limited', 'deduplicated')",
            name="ck_task_activities_type",
        ),
        CheckConstraint("attempt_number >= 0", name="ck_task_activities_attempt_nonnegative"),
        Index("ix_task_activities_task_occurred", "task_id", "occurred_at"),
        Index("ix_task_activities_user_occurred", "user_id", "occurred_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_tasks.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    activity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(20))
    new_status: Mapped[str | None] = mapped_column(String(20))
    result_code: Mapped[str | None] = mapped_column(String(40))
    error_code: Mapped[str | None] = mapped_column(String(60))
    attempt_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    task: Mapped[AgentTaskORM] = relationship(back_populates="activities")


class TaskScheduleORM(Base):
    """Agendamento recorrente diário por usuário e tipo de tarefa."""

    __tablename__ = "task_schedules"
    __table_args__ = (
        UniqueConstraint("user_id", "task_type", name="uq_task_schedules_user_type"),
        CheckConstraint(
            "task_type IN ('job_search', 'compatibility_check', 'draft_preparation', "
            "'ai_summary', 'maintenance')",
            name="ck_task_schedules_type",
        ),
        CheckConstraint("run_hour >= 0 AND run_hour <= 23", name="ck_task_schedules_hour"),
        CheckConstraint(
            "run_minute >= 0 AND run_minute <= 59", name="ck_task_schedules_minute"
        ),
        Index("ix_task_schedules_enabled_next_run", "enabled", "next_run_at"),
        Index("ix_task_schedules_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    task_type: Mapped[str] = mapped_column(String(40), nullable=False)
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="UTC", server_default="UTC"
    )
    run_hour: Mapped[int] = mapped_column(
        Integer, nullable=False, default=9, server_default=text("9")
    )
    run_minute: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    last_window_key: Mapped[str | None] = mapped_column(String(120))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="task_schedules")


class NotificationORM(Base):
    """Notificação persistente destinada a um usuário específico."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "idempotency_key", name="uq_notifications_user_idempotency_key",
        ),
        Index("ix_notifications_user_created", "user_id", "created_at"),
        Index("ix_notifications_user_read_created", "user_id", "is_read", "created_at"),
        CheckConstraint(
            "category IN ('jobs', 'applications', 'interviews', 'agent', "
            "'automations', 'system')",
            name="ck_notifications_category",
        ),
        CheckConstraint(
            "status IN ('pending', 'delivered', 'failed', 'superseded')",
            name="ck_notifications_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    link: Mapped[str | None] = mapped_column(String(500), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    is_read: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="delivered", server_default="delivered"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="notifications")
    outbox_entry: Mapped["NotificationOutboxORM"] = relationship(
        back_populates="notification", cascade="all, delete-orphan",
        passive_deletes=True, uselist=False,
    )


class NotificationPreferenceORM(Base):
    """Preferência individual de notificação por categoria e usuário."""

    __tablename__ = "notification_preferences"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "category", name="uq_notification_preferences_user_category",
        ),
        Index("ix_notification_preferences_user_id", "user_id"),
        CheckConstraint(
            "category IN ('jobs', 'applications', 'interviews', 'agent', "
            "'automations', 'system')",
            name="ck_notification_preferences_category",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[UserORM] = relationship(back_populates="notification_preferences")


class PushSubscriptionORM(Base):
    """Inscrição de Web Push de um dispositivo autorizado por um usuário."""

    __tablename__ = "push_subscriptions"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "endpoint", name="uq_push_subscriptions_user_endpoint",
        ),
        Index("ix_push_subscriptions_user_id", "user_id"),
        Index("ix_push_subscriptions_user_active", "user_id", "is_active"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    p256dh_key: Mapped[str] = mapped_column(String(500), nullable=False)
    auth_key: Mapped[str] = mapped_column(String(500), nullable=False)
    device_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[UserORM] = relationship(back_populates="push_subscriptions")


class NotificationOutboxORM(Base):
    """Entrada de outbox para entrega confiável de notificações push."""

    __tablename__ = "notification_outbox"
    __table_args__ = (
        Index("ix_notification_outbox_status_created", "status", "created_at"),
        Index("ix_notification_outbox_next_attempt", "next_attempt_at"),
        CheckConstraint(
            "status IN ('pending', 'sent', 'failed', 'superseded')",
            name="ck_notification_outbox_status",
        ),
        CheckConstraint(
            "attempt_count >= 0", name="ck_notification_outbox_attempt_nonnegative"
        ),
        CheckConstraint(
            "max_attempts >= 1 AND max_attempts <= 10",
            name="ck_notification_outbox_max_attempts_range",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    notification_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("notifications.id", ondelete="CASCADE"),
        nullable=False, unique=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=5, server_default=text("5")
    )
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    last_error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    notification: Mapped[NotificationORM] = relationship(back_populates="outbox_entry")
    delivery_attempts: Mapped[list["NotificationDeliveryAttemptORM"]] = relationship(
        back_populates="outbox", cascade="all, delete-orphan", passive_deletes=True,
    )


class NotificationDeliveryAttemptORM(Base):
    """Registro de cada tentativa de entrega de notificação push."""

    __tablename__ = "notification_delivery_attempts"
    __table_args__ = (
        Index(
            "ix_notification_delivery_attempts_outbox_created",
            "outbox_id",
            "attempted_at",
        ),
        Index("ix_notification_delivery_attempts_status", "status"),
        CheckConstraint(
            "status IN ('sent', 'failed', 'superseded')",
            name="ck_notification_delivery_attempts_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    outbox_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("notification_outbox.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    outbox: Mapped[NotificationOutboxORM] = relationship(back_populates="delivery_attempts")


class DocumentORM(Base):
    """Armazenamento de metadados de documentos profissionais privados."""

    __tablename__ = "user_documents"
    __table_args__ = (
        Index("ix_user_documents_user_id", "user_id"),
        Index("ix_user_documents_uploaded_at", "uploaded_at"),
        CheckConstraint(
            "document_type IN ('curriculum', 'document')",
            name="ck_user_documents_document_type",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    document_type: Mapped[str] = mapped_column(String(30), nullable=False, default="document")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped["UserORM"] = relationship(back_populates="documents")


class DocumentVersionORM(Base):
    """Histórico de versões de substituição de documentos."""

    __tablename__ = "document_versions"
    __table_args__ = (
        Index("ix_document_versions_document_id", "document_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("user_documents.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    replaced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )


class CurriculumConversationORM(Base):
    """Conversa dedicada para criação e edição assistida de currículo (Issue #38)."""

    __tablename__ = "curriculum_conversations"
    __table_args__ = (
        Index("ix_curriculum_conversations_user_id", "user_id"),
        Index("ix_curriculum_conversations_updated_at", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    messages_json: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False, default=list)
    draft_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    questions_json: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False, default=list)
    summary: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    ai_provider_used: Mapped[str | None] = mapped_column(String(60), nullable=True)
    ai_model_used: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped["UserORM"] = relationship(back_populates="curriculum_conversations")
    versions: Mapped[list["CurriculumVersionORM"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", passive_deletes=True
    )


class CurriculumVersionORM(Base):
    """Histórico identificável de versões de currículo salvas no Document Center (Issue #38)."""

    __tablename__ = "curriculum_versions"
    __table_args__ = (
        Index("ix_curriculum_versions_user_id", "user_id"),
        Index("ix_curriculum_versions_conversation_id", "conversation_id"),
        Index("ix_curriculum_versions_document_id", "document_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("curriculum_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    document_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    target_role: Mapped[str | None] = mapped_column(String(160), nullable=True)
    snapshot_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    user: Mapped["UserORM"] = relationship(back_populates="curriculum_versions")
    conversation: Mapped["CurriculumConversationORM"] = relationship(back_populates="versions")
