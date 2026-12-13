import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api, setUnauthorizedHandler } from './api';

function response(status: number, data?: unknown) {
  return new Response(data === undefined ? null : JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
}

describe('cliente HTTP', () => {
  beforeEach(() => {
    document.cookie = 'csrf_token=csrf-value; path=/';
    setUnauthorizedHandler(undefined);
  });

  it('envia CSRF em todas as mutações e não em GET', async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(response(200, {})));
    vi.stubGlobal('fetch', fetchMock);
    await api('/me/resource');
    await api('/me/resource', { method: 'POST', body: {} });
    await api('/me/resource', { method: 'PUT', body: {} });
    await api('/me/resource', { method: 'PATCH', body: {} });
    await api('/me/resource/1', { method: 'DELETE' });
    const calls = fetchMock.mock.calls as Array<[string, RequestInit]>;
    expect(new Headers(calls[0][1].headers).has('X-CSRF-Token')).toBe(false);
    for (const [, init] of calls.slice(1)) expect(new Headers(init.headers).get('X-CSRF-Token')).toBe('csrf-value');
    expect(calls.every(([, init]) => init.credentials === 'include')).toBe(true);
  });

  it('renova uma sessão após 401 e repete a chamada original', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response(401))
      .mockResolvedValueOnce(response(200, { message: 'Sessão renovada.' }))
      .mockResolvedValueOnce(response(200, { items: [] }));
    vi.stubGlobal('fetch', fetchMock);
    await expect(api('/me/applications')).resolves.toEqual({ items: [] });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1][0]).toBe('/auth/refresh');
    expect(new Headers(fetchMock.mock.calls[1][1].headers).get('X-CSRF-Token')).toBe('csrf-value');
  });

  it('informa claramente quando o servidor rejeita o CSRF durante o refresh', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(response(401))
      .mockResolvedValueOnce(response(403)));
    await expect(api('/me/applications')).rejects.toMatchObject({
      status: 403,
      message: 'A validação de segurança falhou. Atualize a página e tente novamente.',
    });
  });

  it('não grava tokens em armazenamento do navegador', async () => {
    const local = vi.spyOn(window.localStorage, 'setItem');
    const session = vi.spyOn(window.sessionStorage, 'setItem');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(200, { ok: true })));
    await api('/auth/login', { method: 'POST', body: { email: 'pessoa@example.com', password: 'senha-de-teste' } });
    expect(local).not.toHaveBeenCalled();
    expect(session).not.toHaveBeenCalled();
  });

  it('informa claramente o limite excedido (429) e não tenta novamente em loop', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      response(429, { detail: 'Limite de buscas por hora atingido. Tente novamente mais tarde.' }),
    );
    vi.stubGlobal('fetch', fetchMock);
    await expect(api('/me/nexus/search', { method: 'POST' })).rejects.toMatchObject({
      status: 429,
      message: 'Muitas tentativas. Aguarde um pouco e tente novamente.',
    });
    // Sem tentativa automática de repetição: fetch é chamado apenas uma vez.
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
