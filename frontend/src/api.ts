import type { ActionApprovalItem, AgentCenterOverview, AutonomyConfig, CurriculumConversation, CurriculumConversationSummary, CurriculumDraft, CurriculumVersion, DocumentResponse, DocumentTextResponse, NexusActivity, NexusStatus, Application, ApplicationItem, AssistantConversation, AssistantConversationSummary, Criteria, CriteriaConversationSession, CriteriaConversationSummary, CriteriaPriority, Draft, DocumentConfigResponse, DocumentDeleteResult, DocumentListResponse, DocumentReplaceResult, DocumentUploadResult, PreferenceStatus, Profile, SavedJob, SearchResult, UnderstandingSummary, User, UserPreferenceItem, NotificationListResponse, UnreadCountResponse, NotificationPreference, AllPreferencesResponse, PushSubscription, VapidPublicKeyResponse, MarkAllReadResponse, FeedbackSentiment, SearchTrigger, IntelligentSearchRunSummary, IntelligentSearchRun, FeedbackItem, DailySchedule, SaveCurriculumResult } from './domain';



export class ApiError extends Error {

  constructor(public status: number, message: string, public body?: unknown) {

    super(message);

    this.name = 'ApiError';

  }

}



type RequestOptions = { method?: string; body?: unknown; signal?: AbortSignal };

let onUnauthorized: (() => void) | undefined;

let refreshInFlight: Promise<{ ok: boolean; status: number }> | undefined;



export function setUnauthorizedHandler(handler: (() => void) | undefined): void {

  onUnauthorized = handler;

}



function csrfCookie(): string | undefined {

  const cookie = document.cookie.split('; ').find((part) => part.startsWith('csrf_token='));

  if (!cookie) return undefined;

  try { return decodeURIComponent(cookie.slice('csrf_token='.length)); } catch { return undefined; }

}



function headersFor(method: string, body: unknown): Headers {

  const headers = new Headers({ Accept: 'application/json' });

  if (body !== undefined) headers.set('Content-Type', 'application/json');

  if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) headers.set('X-CSRF-Token', csrfCookie() ?? '');

  return headers;

}



function messageFor(status: number, path?: string): string {

  if (status === 401) return path === '/auth/login' ? 'E-mail ou senha inválidos.' : 'Sua sessão expirou. Entre novamente.';

  if (status === 400 && path === '/auth/verify-email') return 'Este link de confirmação é inválido ou expirou. Solicite um novo cadastro.';

  if (status === 428 && path === '/auth/login') return 'Confirme seu e-mail antes de entrar.';
  if (status === 202 && path === '/auth/register') return 'Cadastro processado. Verifique seu e-mail e confirme antes de entrar.';
  if (status === 202 && path === '/auth/resend-verification') return 'Se a conta existir e não estiver verificada, um novo link de confirmação foi enviado.';
  if (status === 202 && path === '/auth/forgot-password') return 'Se existir uma conta com este e-mail, você receberá um link para redefinir a senha. Verifique sua caixa de entrada.';
  if (status === 400 && path === '/auth/reset-password') return 'Não foi possível redefinir a senha. Verifique o link e tente novamente.';

  if (status === 403) return 'A validação de segurança falhou. Atualize a página e tente novamente.';

  if (status === 404) return 'Este registro não foi encontrado.';

  if (status === 409 && path === '/me/applications') return 'Já existe uma candidatura ativa para esta vaga ou ela foi alterada. Atualize a lista e tente novamente.';

  if (status === 409 && path?.startsWith('/me/application-drafts')) return 'O rascunho mudou durante a atualização. Recarregue antes de tentar novamente.';

  if (status === 409) return 'Este registro mudou em outra sessão. Recarregue os dados antes de tentar novamente.';

  if (status === 422) return 'Confira os campos informados e tente novamente.';

  if (status === 429) return 'Muitas tentativas. Aguarde um pouco e tente novamente.';

  if (status >= 500) return 'A API está temporariamente indisponível. Tente novamente mais tarde.';

  return 'Não foi possível concluir a solicitação.';

}



async function raw(path: string, method: string, body: unknown, signal?: AbortSignal): Promise<Response> {

  try {

    return await fetch(path, {

      method,

      credentials: 'include',

      headers: headersFor(method, body),

      body: body === undefined ? undefined : JSON.stringify(body),

      signal,

    });

  } catch {

    throw new ApiError(0, 'Não foi possível conectar à API. Confira se o servidor está ativo.');

  }

}


async function uploadFile(
  path: string,
  formData: FormData,
  signal?: AbortSignal,
  method: 'POST' | 'PUT' = 'POST',
): Promise<Response> {

  try {

    return await fetch(path, {

      method,

      credentials: 'include',

      headers: {

        Accept: 'application/json',

        'X-CSRF-Token': csrfCookie() ?? '',

      },

      body: formData,

      signal,

    });

  } catch {

    throw new ApiError(0, 'Não foi possível conectar à API. Confira se o servidor está ativo.');

  }

}



async function refreshSession(): Promise<{ ok: boolean; status: number }> {

  if (!refreshInFlight) {

    refreshInFlight = (async () => {

      const response = await raw('/auth/refresh', 'POST', undefined);

      return { ok: response.ok, status: response.status };

    })().finally(() => { refreshInFlight = undefined; });

  }

  return refreshInFlight;

}



export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {

  const method = (options.method ?? 'GET').toUpperCase();

  let response = await raw(path, method, options.body, options.signal);

  const canRefresh = response.status === 401 && !['/auth/login', '/auth/register', '/auth/refresh', '/auth/verify-email', '/auth/resend-verification'].includes(path);

  if (canRefresh) {

    const refresh = await refreshSession();

    if (refresh.ok) response = await raw(path, method, options.body, options.signal);

    else if (refresh.status === 401) { onUnauthorized?.(); throw new ApiError(401, messageFor(401, path)); }

    else throw new ApiError(refresh.status, messageFor(refresh.status, '/auth/refresh'));

  }

  if (!response.ok) {
    let body: unknown;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    throw new ApiError(response.status, messageFor(response.status, path), body);
  }

  if (response.status === 204) return undefined as T;

  return response.json() as Promise<T>;

}



export const endpoints = {

  user: () => api<User>('/auth/me'),

  login: (email: string, password: string) => api<User>('/auth/login', { method: 'POST', body: { email, password } }),

  register: (email: string, password: string, fullName?: string, displayName?: string, phone?: string, phoneConsent?: boolean) =>
    api<{ message: string }>('/auth/register', { method: 'POST', body: { email, password, full_name: fullName, display_name: displayName, phone, phone_consent: phoneConsent } }),

  verifyEmail: (token: string) => api<{ status: string; message: string }>('/auth/verify-email', { method: 'POST', body: { token } }),
  resendVerification: (email: string) => api<{ message: string }>('/auth/resend-verification', { method: 'POST', body: { email } }),
  forgotPassword: (email: string) => api<{ message: string }>('/auth/forgot-password', { method: 'POST', body: { email } }),
  resetPassword: (token: string, password: string) =>
    api<{ status: string; message: string }>('/auth/reset-password', { method: 'POST', body: { token, password } }),
  validateResetToken: (token: string) =>
    api<{ status: string; message: string }>('/auth/validate-reset-token?token=' + encodeURIComponent(token), {
      method: 'GET',
    }),

  logout: () => api<void>('/auth/logout', { method: 'POST' }),

  oauthProviders: () => api<string[]>('/auth/oauth/providers', { method: 'GET' }),

  oauthStart: (provider: string, intent: 'login' | 'link' = 'login') =>
    api<{ url: string }>(`/auth/oauth/${provider}/start?intent=${intent}`, {
      method: 'GET',
    }),

  oauthLinkStart: () =>
    api<{ url: string }>('/auth/oauth/google/start?intent=link', {
      method: 'GET',
    }),

  oauthUnlink: (provider: string) =>
    api<void>(`/auth/oauth/${provider}`, { method: 'DELETE' }),

  oauthDeleteRequest: () =>
    api<{ message: string }>('/auth/me/delete-request', { method: 'POST' }),

  deleteConfirm: (token: string) =>
    api<{ message: string }>('/auth/me/delete-confirm', {
      method: 'POST',
      body: { token },
    }),


  updateProfile: (data: {
    full_name?: string | null;
    display_name?: string | null;
    phone?: string | null;
    phone_consent?: boolean | null;
  }) =>
    api<User>('/auth/me', { method: 'PATCH', body: data }),

  deleteAccount: (password: string) =>
    api<void>('/auth/me', { method: 'DELETE', body: { password } }),

  // Notifications
  notifications: (query = '') =>
    api<NotificationListResponse>('/me/notifications' + (query ? '?' + query : '')),

  unreadCount: () => api<UnreadCountResponse>('/me/notifications/unread-count'),

  markNotificationRead: (notificationId: string) =>
    api<void>('/me/notifications/' + notificationId + '/read', { method: 'POST' }),

  markAllNotificationsRead: () =>
    api<MarkAllReadResponse>('/me/notifications/read-all', { method: 'POST' }),

  notificationPreferences: () =>
    api<AllPreferencesResponse>('/me/notifications/preferences'),

  updateNotificationPreference: (category: string, enabled: boolean) =>
    api<NotificationPreference>('/me/notifications/preferences/' + category, {
      method: 'PATCH',
      body: { enabled },
    }),

  vapidPublicKey: () => api<VapidPublicKeyResponse>('/me/notifications/vapid-public-key'),

  pushSubscriptions: () =>
    api<PushSubscription[]>('/me/notifications/push-subscriptions'),

  registerPushSubscription: (data: {
    endpoint: string;
    p256dh_key: string;
    auth_key: string;
    device_name?: string | null;
  }) =>
    api<PushSubscription>('/me/notifications/push-subscriptions', {
      method: 'POST',
      body: data,
    }),

  removePushSubscription: (subscriptionId: string) =>
    api<void>('/me/notifications/push-subscriptions/' + subscriptionId, {
      method: 'DELETE',
    }),

  deactivatePushSubscription: (subscriptionId: string) =>
    api<void>(
      '/me/notifications/push-subscriptions/' + subscriptionId + '/deactivate',
      { method: 'PATCH' }
    ),

  status: () => api<NexusStatus>('/me/nexus/status'),

  activities: (query = '') => api<{ items: NexusActivity[]; offset: number; limit: number }>(`/me/nexus/activities${query}`),

  criteria: () => api<Criteria>('/me/search-criteria'),

  saveCriteria: (data: Criteria, exists = true) => api<Criteria>('/me/search-criteria', { method: exists ? 'PATCH' : 'PUT', body: data }),

  criteriaConversations: () =>
    api<{ items: CriteriaConversationSummary[] }>('/me/search-criteria/conversations'),

  criteriaConversation: (sessionId: string) =>
    api<CriteriaConversationSession>(`/me/search-criteria/conversations/${sessionId}`),

  startCriteriaConversation: (body: { message?: string; title?: string }) =>
    api<CriteriaConversationSession>('/me/search-criteria/conversations', {
      method: 'POST',
      body,
    }),

  sendCriteriaMessage: (sessionId: string, message: string) =>
    api<CriteriaConversationSession>(`/me/search-criteria/conversations/${sessionId}/messages`, {
      method: 'POST',
      body: { message },
    }),

  editConversationCriterion: (
    sessionId: string,
    payload: {
      key: string;
      value: unknown;
      priority: CriteriaPriority;
      negated?: boolean;
      remove?: boolean;
    },
  ) =>
    api<CriteriaConversationSession>(`/me/search-criteria/conversations/${sessionId}/criteria`, {
      method: 'PATCH',
      body: payload,
    }),

  confirmConversationCriteria: (sessionId: string) =>
    api<{ session: CriteriaConversationSession; saved_criteria: Criteria }>(
      `/me/search-criteria/conversations/${sessionId}/confirm`,
      { method: 'POST' },
    ),

  searchWithConversationCriteria: (sessionId: string) =>
    api<{ session_id: string; used_confirmed_criteria: boolean; search: SearchResult }>(
      `/me/search-criteria/conversations/${sessionId}/search`,
      { method: 'POST' },
    ),

  deleteCriteriaConversation: (sessionId: string) =>
    api<void>(`/me/search-criteria/conversations/${sessionId}`, { method: 'DELETE' }),

  // Assistente conversacional central (Issue #58)
  assistantConversations: () =>
    api<{ items: AssistantConversationSummary[] }>('/me/assistant/conversations'),

  assistantConversation: (conversationId: string) =>
    api<AssistantConversation>(`/me/assistant/conversations/${conversationId}`),

  startAssistantConversation: (body: { message?: string; title?: string }) =>
    api<AssistantConversation>('/me/assistant/conversations', { method: 'POST', body }),

  sendAssistantMessage: (conversationId: string, message: string) =>
    api<AssistantConversation>(`/me/assistant/conversations/${conversationId}/messages`, {
      method: 'POST',
      body: { message },
    }),

  deleteAssistantConversation: (conversationId: string) =>
    api<void>(`/me/assistant/conversations/${conversationId}`, { method: 'DELETE' }),

  // Memória de preferências (Issue #58)
  preferences: (status?: PreferenceStatus) =>
    api<{ items: UserPreferenceItem[]; summary: UnderstandingSummary }>(
      `/me/preferences${status ? `?status=${encodeURIComponent(status)}` : ''}`,
    ),

  createPreference: (body: {
    category: string;
    value: unknown;
    priority: CriteriaPriority;
    negated?: boolean;
  }) => api<UserPreferenceItem>('/me/preferences', { method: 'POST', body }),

  updatePreference: (
    preferenceId: string,
    body: { value?: unknown; priority?: CriteriaPriority; status?: PreferenceStatus },
  ) => api<UserPreferenceItem>(`/me/preferences/${preferenceId}`, { method: 'PATCH', body }),

  deletePreference: (preferenceId: string) =>
    api<void>(`/me/preferences/${preferenceId}`, { method: 'DELETE' }),

  syncPreferencesToCriteria: () =>
    api<{ synced_fields: string[]; saved_criteria: Criteria }>('/me/preferences/sync-criteria', {
      method: 'POST',
    }),

  profile: () => api<Profile>('/me/professional-profile'),

  saveProfile: (data: Partial<Profile>, exists = true) => api<Profile>('/me/professional-profile', { method: exists ? 'PATCH' : 'PUT', body: data }),

  savedJobs: () => api<SavedJob[]>('/me/saved-jobs'),

  saveJob: (vacancy_id: string) => api<SavedJob>('/me/saved-jobs', { method: 'PUT', body: { vacancy_id } }),

  removeSavedJob: (id: string) => api<void>(`/me/saved-jobs/${id}`, { method: 'DELETE' }),

  search: () => api<{ result: string; reason_code: string | null; search: SearchResult | null }>('/me/nexus/search', { method: 'POST' }),

  compatibility: (id: string) => api<{ result: string; reason_code: string | null; compatibility: SearchResult['items'][number]['compatibility'] | null }>(`/me/nexus/vacancies/${id}/compatibility`),

  prepareDraft: (id: string) => api<{ result: string; reason_code: string | null; draft: Draft | null }>(`/me/nexus/vacancies/${id}/draft`, { method: 'POST' }),

  searchResults: () => api<SearchResult>('/me/job-search/results'),

  drafts: () => api<Draft[]>('/me/application-drafts'),

  editDraft: (draft: Draft, edits: Array<{ item_id: string; content: string }>, resolve_pending: string[]) => api<Draft>(`/me/application-drafts/${draft.id}`, { method: 'PATCH', body: { expected_version: draft.version, edits, resolve_pending } }),

  deleteDraft: (id: string) => api<void>(`/me/application-drafts/${id}`, { method: 'DELETE' }),

  regenerateDraft: (vacancy_id: string) => api<Draft>('/me/application-drafts', { method: 'POST', body: { vacancy_id } }),

  createApplication: (data: { vacancy_id: string; draft_id: string | null }) => api<Application>('/me/applications', { method: 'POST', body: data }),

  applications: (status?: string) => api<{ items: ApplicationItem[]; offset: number; limit: number }>(`/me/applications${status ? `?status=${encodeURIComponent(status)}` : ''}`),

  application: (id: string) => api<Application>(`/me/applications/${id}`),

  patchApplication: (item: Application, notes: string) => api<Application>(`/me/applications/${item.id}`, { method: 'PATCH', body: { version: item.version, notes } }),

  changeApplicationStatus: (item: Application, status: string, applied_at?: string) => api<Application>(`/me/applications/${item.id}/status`, { method: 'POST', body: { version: item.version, status, ...(applied_at ? { applied_at } : {}) } }),

  cancelApplication: (item: Application) => api<Application>(`/me/applications/${item.id}/cancel`, { method: 'POST', body: { version: item.version } }),

  // Busca inteligente de vagas (Issue #59)
  intelligentSearchRun: (body?: { use_ai_explanations?: boolean }) =>
    api<IntelligentSearchRun>('/me/intelligent-search/run', {
      method: 'POST',
      body: body ?? { use_ai_explanations: false },
    }),
  intelligentSearchRuns: (limit?: number, offset?: number) =>
    api<{ items: IntelligentSearchRunSummary[] }>(
      `/me/intelligent-search/runs?limit=${limit ?? 20}&offset=${offset ?? 0}`
    ),
  intelligentSearchRunDetail: (runId: string) =>
    api<IntelligentSearchRun>(`/me/intelligent-search/runs/${runId}`),
  intelligentSearchFeedback: () =>
    api<{ items: FeedbackItem[] }>('/me/intelligent-search/feedback'),
  intelligentSearchFeedbackUpsert: (vacancyId: string, body: { sentiment: FeedbackSentiment; reason?: string }) =>
    api<FeedbackItem>(`/me/intelligent-search/feedback/${vacancyId}`, {
      method: 'PUT',
      body,
    }),
  intelligentSearchFeedbackDelete: (vacancyId: string) =>
    api<void>(`/me/intelligent-search/feedback/${vacancyId}`, { method: 'DELETE' }),
  intelligentSearchSchedule: () =>
    api<DailySchedule | null>('/me/intelligent-search/schedule'),
  intelligentSearchScheduleConfigure: (body: { timezone: string; run_hour: number; run_minute: number; enabled: boolean }) =>
    api<DailySchedule>('/me/intelligent-search/schedule', { method: 'PUT', body }),
  intelligentSearchScheduleDelete: () =>
    api<void>('/me/intelligent-search/schedule', { method: 'DELETE' }),

  // Documentos profissionais privados (Issue #37)
  documentConfig: () => api<DocumentConfigResponse>('/me/documents/config'),

  uploadDocument: (file: File, documentType?: string) => {
    const formData = new FormData();
    formData.append('file', file);
    if (documentType) formData.append('document_type', documentType);
    return uploadFile('/me/documents', formData).then(async (response) => {
      if (!response.ok) {
        let body: unknown;
        try { body = await response.json(); } catch { body = null; }
        throw new ApiError(response.status, messageFor(response.status, '/me/documents'), body);
      }
      return response.json() as Promise<DocumentUploadResult>;
    });
  },

  documents: (offset?: number, limit?: number) =>
    api<DocumentListResponse>(
      `/me/documents?offset=${offset ?? 0}&limit=${limit ?? 50}`
    ),

  document: (id: string) => api<DocumentResponse>(`/me/documents/${id}`),

  documentText: (id: string) => api<DocumentTextResponse>(`/me/documents/${id}/text`),

  downloadDocument: (id: string) => {
    const url = `/me/documents/${id}/download`;
    return fetch(url, {
      method: 'GET',
      credentials: 'include',
      headers: {
        'X-CSRF-Token': csrfCookie() ?? '',
      },
    }).then(async (response) => {
      if (!response.ok) {
        throw new ApiError(response.status, messageFor(response.status, url));
      }
      return response.blob();
    });
  },

  replaceDocument: (id: string, file: File) => {
    const formData = new FormData();
    formData.append('file', file);
    return uploadFile(`/me/documents/${id}`, formData, undefined, 'PUT').then(async (response) => {
      if (!response.ok) {
        let body: unknown;
        try { body = await response.json(); } catch { body = null; }
        throw new ApiError(response.status, messageFor(response.status, `/me/documents/${id}`), body);
      }
      return response.json() as Promise<DocumentReplaceResult>;
    });
  },

  deleteDocument: (id: string) =>
    api<DocumentDeleteResult>(`/me/documents/${id}`, { method: 'DELETE' }),

  // Nexus Agent Center (Issue #60)
  agentCenterOverview: () => api<AgentCenterOverview>('/me/agent-center/overview'),

  approvals: () => api<{ items: ActionApprovalItem[] }>('/me/approvals'),

  approveAction: (approvalId: string, note?: string) =>
    api<ActionApprovalItem>(`/me/approvals/${approvalId}/approve`, {
      method: 'POST',
      body: note ? { note } : {},
    }),

  rejectAction: (approvalId: string, note?: string) =>
    api<ActionApprovalItem>(`/me/approvals/${approvalId}/reject`, {
      method: 'POST',
      body: note ? { note } : {},
    }),

  autonomyConfig: () => api<AutonomyConfig>('/me/autonomy'),

  updateAutonomyConfig: (body: Partial<Omit<AutonomyConfig, 'updated_at'>>) =>
    api<AutonomyConfig>('/me/autonomy', { method: 'PUT', body }),

  pauseTask: (taskId: string) =>
    api<unknown>(`/me/tasks/${taskId}/pause`, { method: 'POST' }),

  resumeTask: (taskId: string) =>
    api<unknown>(`/me/tasks/${taskId}/resume`, { method: 'POST' }),

  cancelTask: (taskId: string) =>
    api<unknown>(`/me/tasks/${taskId}/cancel`, { method: 'POST' }),

  upsertTaskSchedule: (
    taskType: string,
    body: { timezone: string; run_hour: number; run_minute: number; enabled: boolean },
  ) => api<unknown>(`/me/tasks/schedules/${taskType}`, { method: 'PUT', body }),

  curriculumConversations: () =>
    api<{ items: CurriculumConversationSummary[] }>('/me/curriculum-builder/conversations'),

  curriculumConversation: (id: string) =>
    api<CurriculumConversation>(`/me/curriculum-builder/conversations/${id}`),

  startCurriculumConversation: (body: {
    title?: string;
    target_role?: string;
    message?: string;
  }) =>
    api<CurriculumConversation>('/me/curriculum-builder/conversations', {
      method: 'POST',
      body,
    }),

  sendCurriculumMessage: (
    id: string,
    body: { message: string; expected_version?: number },
  ) =>
    api<CurriculumConversation>(`/me/curriculum-builder/conversations/${id}/messages`, {
      method: 'POST',
      body,
    }),

  updateCurriculumDraft: (
    id: string,
    body: { draft: CurriculumDraft; expected_version?: number },
  ) =>
    api<CurriculumConversation>(`/me/curriculum-builder/conversations/${id}/draft`, {
      method: 'PATCH',
      body,
    }),

  saveCurriculumVersion: (
    id: string,
    body: {
      confirm: boolean;
      filename?: string;
      target_document_id?: string | null;
      expected_version?: number;
    },
  ) =>
    api<SaveCurriculumResult>(`/me/curriculum-builder/conversations/${id}/save`, {
      method: 'POST',
      body,
    }),

  curriculumVersions: (conversationId?: string) =>
    api<{ items: CurriculumVersion[] }>(
      '/me/curriculum-builder/versions' +
        (conversationId ? `?conversation_id=${encodeURIComponent(conversationId)}` : ''),
    ),
};



// Export types for use in other modules
export type {
  NotificationListResponse,
  UnreadCountResponse,
  NotificationPreference,
  AllPreferencesResponse,
  PushSubscription,
  VapidPublicKeyResponse,
  MarkAllReadResponse,
  FeedbackSentiment,
  SearchTrigger,
  IntelligentSearchRunSummary,
  IntelligentSearchRun,
  FeedbackItem,
  DailySchedule,
  DocumentConfigResponse,
  DocumentListResponse,
  DocumentUploadResult,
  DocumentReplaceResult,
  DocumentDeleteResult,
  DocumentResponse,
};
