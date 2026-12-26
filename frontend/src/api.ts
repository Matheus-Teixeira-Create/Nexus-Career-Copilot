import type { NexusActivity, NexusStatus, Application, ApplicationItem, Criteria, Draft, Profile, SavedJob, SearchResult, User, NotificationListResponse, UnreadCountResponse, NotificationPreference, AllPreferencesResponse, PushSubscription, VapidPublicKeyResponse, MarkAllReadResponse } from './domain';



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

  if (status === 401) return path === '/auth/login' ? 'E-mail ou senha inv├ílidos.' : 'Sua sess├úo expirou. Entre novamente.';

  if (status === 400 && path === '/auth/verify-email') return 'Este link de confirma├º├úo ├® inv├ílido ou expirou. Solicite um novo cadastro.';

  if (status === 428 && path === '/auth/login') return 'Confirme seu e-mail antes de entrar.';
  if (status === 202 && path === '/auth/register') return 'Cadastro processado. Verifique seu e-mail e confirme antes de entrar.';
  if (status === 202 && path === '/auth/resend-verification') return 'Se a conta existir e n├úo estiver verificada, um novo link de confirma├º├úo foi enviado.';
  if (status === 202 && path === '/auth/forgot-password') return 'Se existir uma conta com este e-mail, voc├¬ receber├í um link para redefinir a senha. Verifique sua caixa de entrada.';
  if (status === 400 && path === '/auth/reset-password') return 'N├úo foi poss├¡vel redefinir a senha. Verifique o link e tente novamente.';

  if (status === 403) return 'A valida├º├úo de seguran├ºa falhou. Atualize a p├ígina e tente novamente.';

  if (status === 404) return 'Este registro n├úo foi encontrado.';

  if (status === 409 && path === '/me/applications') return 'J├í existe uma candidatura ativa para esta vaga ou ela foi alterada. Atualize a lista e tente novamente.';

  if (status === 409 && path?.startsWith('/me/application-drafts')) return 'O rascunho mudou durante a atualiza├º├úo. Recarregue antes de tentar novamente.';

  if (status === 409) return 'Este registro mudou em outra sess├úo. Recarregue os dados antes de tentar novamente.';

  if (status === 422) return 'Confira os campos informados e tente novamente.';

  if (status === 429) return 'Muitas tentativas. Aguarde um pouco e tente novamente.';

  if (status >= 500) return 'A API est├í temporariamente indispon├¡vel. Tente novamente mais tarde.';

  return 'N├úo foi poss├¡vel concluir a solicita├º├úo.';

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

    throw new ApiError(0, 'N├úo foi poss├¡vel conectar ├á API. Confira se o servidor est├í ativo.');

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

};



// Export types for use in other modules
export type { NotificationListResponse, UnreadCountResponse, NotificationPreference, AllPreferencesResponse, PushSubscription, VapidPublicKeyResponse, MarkAllReadResponse };
