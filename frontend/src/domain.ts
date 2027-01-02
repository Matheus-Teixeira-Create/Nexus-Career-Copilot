export type User = {
  id: string;
  email: string;
  created_at: string;
  full_name: string | null;
  display_name: string | null;
  phone: string | null;
  has_phone_consent: boolean;
  linked_providers: string[];
  has_password: boolean;
};

export type NexusStatus = {
  profile_exists: boolean;
  criteria_exists: boolean;
  providers_enabled_count: number;
  saved_vacancies_count: number;
  drafts_count: number;
  active_applications_count: number;
  last_activity_at: string | null;
  missing_codes: string[];
};

export type NexusActivity = {
  id: string;
  occurred_at: string;
  activity_type: 'job_search' | 'compatibility_analysis' | 'draft_prepared';
  result: 'success' | 'failed' | 'blocked';
  reason_code: string | null;
  vacancy_id: string | null;
  draft_id: string | null;
  items_count: number | null;
};

export type Vacancy = {
  title: string;
  professional_area: string | null;
  requirements: Array<{ category: string; description: string; importance: string; minimum_proficiency: string | null; minimum_years: number | null }>;
  provider_id: string | null;
  external_id: string | null;
  company: string | null;
  original_url: string | null;
  description: string | null;
  location: string | null;
  work_mode: string | null;
  seniority: string | null;
  salary_min: string | null;
  salary_max: string | null;
  salary_currency: string | null;
  published_at: string | null;
  expires_at: string | null;
  collected_at: string | null;
  updated_at: string | null;
};

export type SearchResult = {
  status: string;
  message: string;
  provider_ids: string[];
  failures: Array<{ provider_id: string; code: string }>;
  items: Array<{ vacancy_id: string; vacancy: Vacancy; compatibility: Compatibility }>;
};

export type Compatibility = {
  score: number;
  coverage: number;
  assessments: Array<{ category: string; description: string; importance: string; status: string; explanation: string; evidence: string[] }>;
};

export type SavedJob = { vacancy_id: string; saved_at: string; vacancy: Vacancy };

export type Profile = {
  name: string | null;
  professional_summary: string | null;
  location: string | null;
  technical_skills: string[];
  behavioral_skills: string[];
  technologies: string[];
  education: Array<{ institution: string; degree: string | null; field_of_study: string | null; start_date: string | null; end_date: string | null; description: string | null }>;
  experience: Array<{ organization: string; role: string; start_date: string | null; end_date: string | null; description: string | null; is_current: boolean }>;
  languages: Array<{ name: string; proficiency: string }>;
  projects: Array<{ name: string; description: string | null; url: string | null; start_date: string | null; end_date: string | null }>;
  courses_certifications: Array<{ name: string; issuer: string | null; issue_date: string | null; expiration_date: string | null; credential_url: string | null }>;
  links: Array<{ label: string; url: string }>;
};

export type Criteria = {
  professional_area: string | null;
  desired_title: string | null;
  work_mode: string | null;
  location: string | null;
  seniority: string | null;
  salary_min: string | null;
  salary_max: string | null;
  skills: string[];
};

export type DraftItem = { id: string; item_type: string; position: number; label: string; content: string; sources: string[]; user_edited: boolean };
export type DraftPending = { id: string; key: string; description: string; resolved: boolean };
export type Draft = { id: string; vacancy_id: string; version: number; created_at: string; updated_at: string; items: DraftItem[]; pending: DraftPending[] };

export type ApplicationStatus = 'preparing' | 'ready_to_submit' | 'submitted' | 'under_review' | 'interview' | 'rejected' | 'cancelled' | 'submission_error';
export type ApplicationItem = { id: string; vacancy_id: string; draft_id: string | null; vacancy_title: string; company_name: string | null; platform: string | null; status: ApplicationStatus; applied_at: string | null; notes: string | null; outcome: string | null; version: number; created_at: string; updated_at: string };
export type Application = ApplicationItem & {
  snapshot: Array<{ item_type: string; position: number; label: string; content: string }>;
  history: Array<{ id: string; occurred_at: string; event_type: string; previous_status: ApplicationStatus | null; new_status: ApplicationStatus | null; changed_fields: string[]; origin: string }>;
};

export const MISSING_LABELS: Record<string, string> = {
  profile_missing: 'Complete seu perfil profissional',
  criteria_missing: 'Defina seus critérios de busca',
  no_providers_configured: 'Nenhum provedor de vagas configurado',
  providers_unavailable: 'Provedores de vagas indisponíveis',
  partial_provider_failure: 'Alguns provedores falharam',
  vacancy_not_found: 'Vaga não encontrada',
  draft_preparation_failed: 'Não foi possível preparar o rascunho',
  draft_conflict: 'O rascunho mudou durante a atualização',
};

export const STATUS_LABELS: Record<ApplicationStatus, string> = {
  preparing: 'Em preparação', ready_to_submit: 'Pronta para envio', submitted: 'Enviada',
  under_review: 'Em análise', interview: 'Entrevista', rejected: 'Não selecionada',
  cancelled: 'Cancelada', submission_error: 'Erro no envio',
};

export const TRANSITIONS: Record<ApplicationStatus, ApplicationStatus[]> = {
  preparing: ['ready_to_submit', 'cancelled'],
  ready_to_submit: ['submitted', 'preparing', 'cancelled', 'submission_error'],
  submission_error: ['ready_to_submit', 'cancelled'],
  submitted: ['under_review', 'interview', 'rejected', 'cancelled'],
  under_review: ['interview', 'rejected', 'cancelled'],
  interview: ['under_review', 'rejected', 'cancelled'],
  rejected: [], cancelled: [],
};

export function activityLabel(activity: NexusActivity): string {
  const kind = { job_search: 'Busca de vagas', compatibility_analysis: 'Análise de compatibilidade', draft_prepared: 'Rascunho preparado' }[activity.activity_type];
  const result = { success: 'concluída', failed: 'com falha', blocked: 'em espera' }[activity.result];
  const reason = activity.reason_code ? MISSING_LABELS[activity.reason_code] : undefined;
  return `${kind} ${result}${reason ? ` · ${reason}` : ''}`;
}



export type NotificationCategory = 'jobs' | 'applications' | 'interviews' | 'agent' | 'automations' | 'system';

export type Notification = {

  id: string;

  user_id: string;

  category: NotificationCategory;

  title: string;

  message: string;

  link: string | null;

  metadata: Record<string, unknown>;

  idempotency_key: string | null;

  is_read: boolean;

  read_at: string | null;

  status: string;

  created_at: string;

  updated_at: string;

};

export type NotificationListResponse = {

  items: Notification[];

  offset: number;

  limit: number;

  total: number;

  unread_count: number;

};

export type UnreadCountResponse = {

  unread_count: number;

};

export type NotificationPreference = {

  category: NotificationCategory;

  enabled: boolean;

};

export type AllPreferencesResponse = {

  preferences: Record<NotificationCategory, boolean>;

};

export type PushSubscription = {

  id: string;

  endpoint: string;

  device_name: string | null;

  user_agent: string | null;

  is_active: boolean;

  created_at: string;

  updated_at: string;

  last_used_at: string | null;

};

export type VapidPublicKeyResponse = {

  public_key: string;

};

export type MarkAllReadResponse = {

  marked_count: number;

};

export const NOTIFICATION_CATEGORY_LABELS: Record<NotificationCategory, string> = {

  jobs: 'Vagas',

  applications: 'Candidaturas',

  interviews: 'Entrevistas',

  agent: 'Agente',

  automations: 'Automações',

  system: 'Sistema',

};

export type CriteriaPriority = 'obrigatorio' | 'flexivel';

export type CriteriaSessionStatus =
  | 'rascunho'
  | 'aguardando_esclarecimento'
  | 'pronto_para_confirmar'
  | 'confirmado';

export type ConversationMessage = {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  created_at: string;
};

export type CriterionItem = {
  key: string;
  value: string | string[] | number | null;
  priority: CriteriaPriority;
  source: string;
  negated: boolean;
  original_text: string | null;
};

export type CriteriaContradiction = {
  field: string;
  previous_value: string;
  new_value: string;
  message: string;
};

export type ClarificationQuestion = {
  field: string;
  question: string;
  reason: string;
};

export type StructuredCriteriaDraft = {
  mandatory: Record<string, unknown>;
  flexible: Record<string, unknown>;
  company_preferences: string[];
  negations: Record<string, string[]>;
  profile_reused_fields: string[];
  contradictions: CriteriaContradiction[];
  clarification_questions: ClarificationQuestion[];
  items: CriterionItem[];
};

export type CriteriaConversationSession = {
  id: string;
  title: string | null;
  status: CriteriaSessionStatus;
  version: number;
  messages: ConversationMessage[];
  draft: StructuredCriteriaDraft;
  confirmed_snapshot: Record<string, unknown> | null;
  ai_status: string | null;
  ai_available: boolean;
  ai_provider_used: string | null;
  ai_model_used: string | null;
  created_at: string;
  updated_at: string;
  confirmed_at: string | null;
};

export type CriteriaConversationSummary = {
  id: string;
  title: string | null;
  status: CriteriaSessionStatus;
  version: number;
  messages_count: number;
  mandatory_count: number;
  flexible_count: number;
  updated_at: string;
  confirmed_at: string | null;
};

export const CRITERIA_FIELD_LABELS: Record<string, string> = {
  professional_area: 'Área profissional',
  desired_title: 'Cargo desejado',
  work_mode: 'Modalidade',
  location: 'Localização',
  seniority: 'Senioridade',
  contract_type: 'Tipo de contrato',
  salary_min: 'Salário mínimo',
  salary_max: 'Salário máximo',
  skills: 'Competências',
  desired_companies: 'Empresas desejadas',
  benefits: 'Benefícios',
  additional_preferences: 'Preferências adicionais',
};

export const CRITERIA_SESSION_STATUS_LABELS: Record<CriteriaSessionStatus, string> = {
  rascunho: 'Rascunho (não confirmado)',
  aguardando_esclarecimento: 'Aguardando esclarecimento',
  pronto_para_confirmar: 'Pronto para confirmar',
  confirmado: 'Confirmado',
};

export type PreferenceSource = 'usuario' | 'perfil' | 'ia_sugerida' | 'criterios' | 'edicao_manual';
export type PreferenceStatus = 'ativo' | 'pendente_confirmacao' | 'removido';

export type UserPreferenceItem = {
  id: string;
  category: string;
  value: string | string[] | number | null;
  priority: CriteriaPriority;
  source: PreferenceSource;
  status: PreferenceStatus;
  confidence: number;
  negated: boolean;
  version: number;
  created_at: string;
  updated_at: string;
};

export type UnderstandingSummary = {
  mandatory: UserPreferenceItem[];
  flexible: UserPreferenceItem[];
  pending_confirmation: UserPreferenceItem[];
  profile_reused_categories: string[];
  total_active: number;
  total_pending: number;
};

export type AssistantMessage = {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  intent: string | null;
  created_at: string;
};

export type AssistantContradiction = {
  category: string;
  previous_value: string;
  new_value: string;
  message: string;
};

export type AssistantQuestion = {
  category: string;
  question: string;
  reason: string;
};

export type AssistantConversation = {
  id: string;
  title: string;
  version: number;
  messages: AssistantMessage[];
  summary: string | null;
  detected_intent: string | null;
  contradictions: AssistantContradiction[];
  questions: AssistantQuestion[];
  synced_criteria_fields: string[];
  ai_status: string | null;
  ai_available: boolean;
  ai_provider_used: string | null;
  ai_model_used: string | null;
  created_at: string;
  updated_at: string;
};

export type AssistantConversationSummary = {
  id: string;
  title: string;
  version: number;
  messages_count: number;
  detected_intent: string | null;
  updated_at: string;
};

export const PREFERENCE_CATEGORY_LABELS: Record<string, string> = {
  ...CRITERIA_FIELD_LABELS,
  career_goal: 'Objetivo de carreira',
  company_culture: 'Cultura da empresa',
  industry: 'Setor / indústria',
};

export const PREFERENCE_SOURCE_LABELS: Record<PreferenceSource, string> = {
  usuario: 'Declarado por você',
  perfil: 'Perfil profissional',
  ia_sugerida: 'Sugestão da IA',
  criterios: 'Critérios de busca',
  edicao_manual: 'Edição manual',
};

export type ApprovalStatus = 'pending' | 'approved' | 'rejected' | 'executed';

export type ActionApprovalItem = {
  id: string;
  action_type: string;
  status: ApprovalStatus;
  summary: string;
  metadata: Record<string, unknown>;
  decision_note: string | null;
  decided_by_user_id: string | null;
  decided_at: string | null;
  executed_at: string | null;
  version: number;
  created_at: string;
  updated_at: string;
};

export type AutonomyConfig = {
  auto_job_search: boolean;
  auto_compatibility_analysis: boolean;
  auto_draft_preparation: boolean;
  require_approval_for_external_actions: boolean;
  updated_at: string;
};

export type AIUsageSummary = {
  ai_configured: boolean;
  total_requests: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens: number;
  by_provider: Array<{
    provider: string;
    requests: number;
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
  }>;
  quota: {
    daily_messages_used: number;
    daily_messages_limit: number;
    daily_evaluations_used: number;
    daily_evaluations_limit: number;
    global_used: number;
    global_limit: number;
    remaining_messages: number;
    remaining_evaluations: number;
    is_available: boolean;
    reset_at: string | null;
  };
};

export type AgentCenterOverview = {
  counts: {
    conversations: number;
    tasks: number;
    search_runs: number;
    pending_approvals: number;
    active_automations: number;
    active_preferences: number;
    pending_preferences: number;
  };
  conversations: Array<{
    id: string;
    title: string;
    messages_count: number;
    detected_intent: string | null;
    updated_at: string;
  }>;
  tasks: Array<{
    id: string;
    task_type: string;
    status: string;
    error_code: string | null;
    attempt_count: number;
    max_attempts: number;
    created_at: string;
    updated_at: string;
    completed_at: string | null;
  }>;
  search_runs: Array<{
    id: string;
    trigger: string;
    status: string;
    total_raw: number;
    total_unique: number;
    deduplicated_count: number;
    started_at: string;
    finished_at: string;
  }>;
  approvals: ActionApprovalItem[];
  autonomy: AutonomyConfig;
  automations: Array<{
    id: string;
    task_type: string;
    timezone: string;
    run_hour: number;
    run_minute: number;
    enabled: boolean;
    last_run_at: string | null;
    next_run_at: string | null;
  }>;
  activities: Array<{
    id: string;
    task_id: string;
    activity_type: string;
    previous_status: string | null;
    new_status: string | null;
    result_code: string | null;
    error_code: string | null;
    occurred_at: string;
  }>;
  memory_summary: UnderstandingSummary;
  ai_usage: AIUsageSummary;
};

export const TASK_STATUS_LABELS: Record<string, string> = {
  pending: 'Pendente',
  running: 'Em execução',
  completed: 'Concluída',
  failed: 'Falha',
  paused: 'Pausada',
  cancelled: 'Cancelada',
};

export const APPROVAL_STATUS_LABELS: Record<ApprovalStatus, string> = {
  pending: 'Pendente',
  approved: 'Aprovada',
  rejected: 'Rejeitada',
  executed: 'Executada',
};

export const SENSITIVE_ACTION_LABELS: Record<string, string> = {
  application_submission: 'Envio de candidatura',
  document_sharing: 'Compartilhamento de documento',
  external_message: 'Mensagem externa',
  ai_external_processing: 'Processamento externo por IA',
};


// ---------------------------------------------------------------------------
// Busca inteligente de vagas (Issue #59)
// ---------------------------------------------------------------------------

export type FeedbackSentiment = 'positivo' | 'negativo';

export type SearchTrigger = 'sob_demanda' | 'diaria';

export type IntelligentSearchRunSummary = {
  id: string;
  trigger: SearchTrigger;
  status: string;
  total_raw: number;
  total_unique: number;
  deduplicated_count: number;
  started_at: string;
  finished_at: string;
};

export type IntelligentSearchRun = {
  id: string;
  trigger: SearchTrigger;
  status: string;
  provider_ids: string[];
  failures: Array<{ provider_id: string; code: string }>;
  total_raw: number;
  total_unique: number;
  deduplicated_count: number;
  items: Array<{
    vacancy_id: string;
    title: string;
    company: string | null;
    location: string | null;
    work_mode: string | null;
    seniority: string | null;
    salary_min: string | null;
    salary_max: string | null;
    salary_currency: string | null;
    original_url: string | null;
    sources: string[];
    compatibility_score: number;
    compatibility_coverage: number;
    ranking_score: number;
    ranking_breakdown: Record<string, number>;
    explanation: string;
    explanation_source: string;
    feedback: FeedbackSentiment | null;
  }>;
  window_key: string | null;
  started_at: string;
  finished_at: string;
  deduplicated_run: boolean;
};

export type FeedbackItem = {
  id: string;
  vacancy_id: string;
  sentiment: FeedbackSentiment;
  reason: string | null;
  company: string | null;
  work_mode: string | null;
  created_at: string;
  updated_at: string;
};

export type DailySchedule = {
  id: string;
  timezone: string;
  run_hour: number;
  run_minute: number;
  enabled: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
};


// ---------------------------------------------------------------------------
// Documentos profissionais privados (Issue #37)
// ---------------------------------------------------------------------------

export type DocumentType = 'curriculum' | 'document';

export type Document = {
  id: string;
  user_id: string;
  filename: string;
  content_type: string;
  file_size: number;
  document_type: DocumentType;
  version: number;
  uploaded_at: string;
  updated_at: string;
};

export type DocumentListResponse = {
  items: Document[];
  offset: number;
  limit: number;
  total: number;
};

export type DocumentResponse = {
  id: string;
  user_id: string;
  filename: string;
  content_type: string;
  file_size: number;
  document_type: DocumentType;
  version: number;
  uploaded_at: string;
  updated_at: string;
};

export type DocumentUploadResult = {
  id: string;
  filename: string;
  content_type: string;
  file_size: number;
  document_type: DocumentType;
  version: number;
  uploaded_at: string;
};

export type DocumentReplaceResult = {
  id: string;
  filename: string;
  content_type: string;
  file_size: number;
  version: number;
  updated_at: string;
};

export type DocumentDeleteResult = {
  id: string;
  filename: string;
  deleted_at: string;
};

export type DocumentConfigResponse = {
  max_upload_size_bytes: number;
  allowed_extensions: string[];
  max_upload_size_mb: number;
};

export type DocumentTextResponse = {
  id: string;
  filename: string;
  content_type: string;
  extracted_text: string;
  char_count: number;
};

export type CurriculumDraft = {
  target_role: string | null;
  name: string | null;
  location: string | null;
  professional_summary: string | null;
  technical_skills: string[];
  behavioral_skills: string[];
  technologies: string[];
  experiences: Array<{
    organization: string;
    role: string;
    start_date?: string | null;
    end_date?: string | null;
    description?: string | null;
    is_current?: boolean;
  }>;
  education: Array<{
    institution: string;
    degree?: string | null;
    field_of_study?: string | null;
    start_date?: string | null;
    end_date?: string | null;
    description?: string | null;
  }>;
  languages: Array<{ name: string; proficiency?: string | null }>;
  projects: Array<{
    name: string;
    description?: string | null;
    url?: string | null;
    start_date?: string | null;
    end_date?: string | null;
  }>;
  certifications: Array<{
    name: string;
    issuer?: string | null;
    issued_at?: string | null;
    credential_url?: string | null;
  }>;
  links: Array<{ label?: string | null; url: string }>;
  pending_items: string[];
};

export type CurriculumGapQuestion = {
  field: string;
  question: string;
  reason: string;
};

export type CurriculumMessage = {
  role: 'user' | 'assistant';
  content: string;
  created_at: string;
};

export type CurriculumConversation = {
  id: string;
  title: string;
  version: number;
  messages: CurriculumMessage[];
  draft: CurriculumDraft;
  questions: CurriculumGapQuestion[];
  summary: string | null;
  ai_status: string | null;
  ai_available: boolean;
  ai_provider_used: string | null;
  ai_model_used: string | null;
  created_at: string;
  updated_at: string;
};

export type CurriculumConversationSummary = {
  id: string;
  title: string;
  version: number;
  target_role: string | null;
  pending_count: number;
  messages_count: number;
  updated_at: string;
};

export type CurriculumVersion = {
  id: string;
  conversation_id: string;
  document_id: string;
  version_number: number;
  filename: string;
  target_role: string | null;
  snapshot: CurriculumDraft;
  created_at: string;
};

export type SaveCurriculumResult = {
  version: CurriculumVersion;
  document_id: string;
  document_version: number;
  filename: string;
};
