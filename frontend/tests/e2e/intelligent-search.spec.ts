/**
 * Testes end-to-end (E2E) — Busca Inteligente de Vagas (Issue #59).
 *
 * Todas as chamadas de API são interceptadas com respostas controladas via
 * page.route(). Não usam credenciais reais, não dependem de SMTP nem de
 * serviços externos, e evitam temporizações fixas (as assertions do
 * Playwright fazem retry automático).
 */

import { test, expect, type Page } from '@playwright/test';

const MOCK_USER = {
  id: 'user-e2e-1',
  email: 'usuario.teste@nexus.local',
  full_name: 'Usuario Teste',
  display_name: 'Usuario',
  phone: null,
  has_phone_consent: false,
  linked_providers: [],
  has_password: true,
};

function iso(d: Date): string {
  return d.toISOString();
}

// Estado compartilhado entre os handlers de rota (lido no momento da requisição).
let currentUser: any = MOCK_USER;
let feedbackData: any[] = [];
let runsData: any[] = [];
let scheduleData: any = null;

function resetSearchState(): void {
  currentUser = MOCK_USER;
  feedbackData = [];
  runsData = [];
  scheduleData = null;
}

test.beforeEach(() => {
  resetSearchState();
});

async function givenAuthenticated(page: Page): Promise<void> {
  await page.route('**/auth/me', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(currentUser),
    });
  });
  await page.route('**/auth/oauth/providers', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([]),
    });
  });
  await page.route('**/me/notifications/unread-count', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ unread_count: 0 }),
    });
  });
  await page.route('**/auth/logout', async (route) => {
    await route.fulfill({ status: 204 });
  });

  await page.route('**/me/intelligent-search/**', async (route) => {
    const url = route.request().url();
    const method = route.request().method();
    const isRuns = url.includes('/intelligent-search/runs');
    const isFeedback = url.includes('/intelligent-search/feedback');
    const isSchedule = url.includes('/intelligent-search/schedule');
    const isRun = url.includes('/intelligent-search/run') && !isRuns;
    if (isRuns && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ items: runsData }),
      });
      return;
    }
    if (isFeedback) {
      if (method === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ items: feedbackData }),
        });
        return;
      }
      if (method === 'PUT') {
        let sentiment = 'positivo';
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            id: 'fb-e2e',
            vacancy_id: 'v-x',
            sentiment,
            reason: null,
            company: null,
            work_mode: null,
            created_at: iso(new Date()),
            updated_at: iso(new Date()),
          }),
        });
        return;
      }
      if (method === 'DELETE') {
        await route.fulfill({ status: 204 });
        return;
      }
    }
    if (isSchedule) {
      if (method === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(scheduleData),
        });
        return;
      }
      if (method === 'PUT') {
        scheduleData = {
          id: 'sched-e2e',
          timezone: 'America/Sao_Paulo',
          run_hour: 14,
          run_minute: 30,
          enabled: true,
          next_run_at: iso(new Date(Date.now() + 86400000)),
          last_run_at: null,
        };
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(scheduleData),
        });
        return;
      }
      if (method === 'DELETE') {
        scheduleData = null;
        await route.fulfill({ status: 204 });
        return;
      }
    }
    if (isRun && method === 'POST') {
      const started = new Date();
      const finished = new Date(started.getTime() + 3000);
      const run = {
        id: 'run-e2e-' + Date.now(),
        trigger: 'sob_demanda',
        status: 'concluido',
        provider_ids: ['adzuna'],
        failures: [],
        total_raw: 12,
        total_unique: 5,
        deduplicated_count: 7,
        items: [
          {
            vacancy_id: 'v-101',
            title: 'Desenvolvedor Frontend',
            company: 'Tech Solutions',
            location: 'São Paulo, SP',
            work_mode: 'Híbrido',
            seniority: 'Pleno',
            salary_min: '6000',
            salary_max: '9000',
            salary_currency: 'BRL',
            original_url: 'https://example.com/vaga/101',
            sources: ['adzuna'],
            compatibility_score: 85,
            compatibility_coverage: 90,
            ranking_score: 92,
            ranking_breakdown: { habilidades: 40, experiencia: 30, localizacao: 22 },
            explanation: 'Boa aderência ao perfil.',
            explanation_source: 'determinístico',
            feedback: null,
          },
        ],
        window_key: null,
        started_at: iso(started),
        finished_at: iso(finished),
        deduplicated_run: true,
      };
      runsData.push({
        id: run.id,
        trigger: run.trigger,
        status: run.status,
        total_raw: run.total_raw,
        total_unique: run.total_unique,
        deduplicated_count: run.deduplicated_count,
        started_at: run.started_at,
        finished_at: run.finished_at,
      });
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(run),
      });
      return;
    }
    await route.continue();
  });
}

test.describe('Busca inteligente de vagas (Issue #59)', () => {

  test('1. acessa a página /busca-inteligente por usuário autenticado', async ({ page }) => {
    await givenAuthenticated(page);
    await page.goto('/busca-inteligente');
    await expect(page).toHaveURL(/.*\/busca-inteligente/);
    await expect(page.getByText(/BUSCA INTELIGENTE/)).toBeVisible();
    await expect(page.getByRole('heading', { name: /Vagas recomendadas/ })).toBeVisible();
    await expect(page.getByRole('button', { name: /Buscar vagas agora/ })).toBeVisible();
  });

  test('2. bloqueia acesso para usuário não autenticado', async ({ page }) => {
    await page.route('**/auth/me', async (route) => {
      await route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Não autenticado' }),
      });
    });
    await page.route('**/auth/oauth/providers', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([]),
      });
    });
    await page.goto('/busca-inteligente');
    await expect(page).toHaveURL(/.*\/login/);
  });

  test('3. executa busca sob demanda', async ({ page }) => {
    await givenAuthenticated(page);
    await page.goto('/busca-inteligente');
    await expect(page.getByRole('button', { name: /Buscar vagas agora/ })).toBeVisible();
    await page.getByRole('button', { name: /Buscar vagas agora/ }).click();
    await expect(page.getByText(/Busca concluída/)).toBeVisible({ timeout: 10000 });
    await expect(page.getByText(/Sob demanda/)).toBeVisible({ timeout: 10000 });
    await expect(page.getByText(/5 única\(s\)/)).toBeVisible({ timeout: 10000 });
  });

  test('4. exibe resultados da busca e trata resultados vazios', async ({ page }) => {
    await givenAuthenticated(page);
    await page.goto('/busca-inteligente');
    await expect(page.getByText(/Nenhuma execução registrada ainda/)).toBeVisible();
    runsData.push({
      id: 'run-1',
      trigger: 'sob_demanda',
      status: 'concluido',
      total_raw: 10,
      total_unique: 4,
      deduplicated_count: 6,
      started_at: iso(new Date()),
      finished_at: iso(new Date()),
    });
    await page.reload();
    await expect(page.getByText(/4 única\(s\)/)).toBeVisible({ timeout: 10000 });
    await expect(page.getByText(/10 bruta\(s\)/)).toBeVisible({ timeout: 10000 });
    await expect(page.getByText(/Sob demanda/)).toBeVisible({ timeout: 10000 });
  });

  test('5. exibe o histórico de buscas', async ({ page }) => {
    await givenAuthenticated(page);
    runsData.push(
      {
        id: 'run-1',
        trigger: 'sob_demanda',
        status: 'concluido',
        total_raw: 10,
        total_unique: 4,
        deduplicated_count: 6,
        started_at: iso(new Date()),
        finished_at: iso(new Date()),
      },
      {
        id: 'run-2',
        trigger: 'diaria',
        status: 'concluido',
        total_raw: 20,
        total_unique: 8,
        deduplicated_count: 12,
        started_at: iso(new Date()),
        finished_at: iso(new Date()),
      }
    );
    await page.goto('/busca-inteligente');
    await expect(page.getByText(/Sob demanda/)).toBeVisible();
    await expect(page.getByText(/Diária/)).toBeVisible();
    await expect(page.getByRole('link', { name: /Ver detalhes/ })).toHaveCount(2);
  });

  test('6. envia feedback positivo e negativo', async ({ page }) => {
    await givenAuthenticated(page);
    feedbackData = [
      {
        id: 'fb-1',
        vacancy_id: 'v-1',
        company: 'Empresa X',
        sentiment: 'negativo',
        reason: 'Não corresponde ao perfil.',
        work_mode: null,
        created_at: iso(new Date()),
        updated_at: iso(new Date()),
      },
    ];
    await page.goto('/busca-inteligente');
    await expect(page.getByText(/Empresa X/)).toBeVisible();
    await expect(page.getByText(/negativo/)).toBeVisible();
    await page.getByRole('button', { name: /Marcar como positiva/ }).click();
    await expect(page.getByText(/Feedback positivo registrado/)).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole('button', { name: /Marcar como negativa/ })).toBeVisible();
    await page.getByRole('button', { name: /Marcar como negativa/ }).click();
    await expect(page.getByText(/Feedback negativo registrado/)).toBeVisible({ timeout: 10000 });
  });

  test('7. configura o agendamento diário', async ({ page }) => {
    await givenAuthenticated(page);
    scheduleData = null;
    await page.goto('/busca-inteligente');
    await expect(page.getByRole('button', { name: /Configurar agendamento/ })).toBeVisible();
    await page.getByLabel('Hora').fill('14');
    await page.getByLabel('Minuto').fill('30');
    await page.getByLabel('Busca diária ativada').check();
    await page.getByRole('button', { name: /Configurar agendamento/ }).click();
    await expect(page.getByText(/Fuso horário: America\/Sao_Paulo/)).toBeVisible({ timeout: 10000 });
    await expect(page.getByText(/14:30/)).toBeVisible({ timeout: 10000 });
    await expect(page.getByText(/Ativado/)).toBeVisible({ timeout: 10000 });
  });

  test('8. remove o agendamento', async ({ page }) => {
    await givenAuthenticated(page);
    scheduleData = {
      id: 'sched-1',
      timezone: 'America/Sao_Paulo',
      run_hour: 9,
      run_minute: 0,
      enabled: true,
      next_run_at: iso(new Date()),
      last_run_at: null,
    };
    await page.goto('/busca-inteligente');
    await expect(page.getByText(/Ativado/)).toBeVisible();
    await expect(page.getByRole('button', { name: /Remover agendamento/ })).toBeVisible();
    await page.getByRole('button', { name: /Remover agendamento/ }).click();
    await expect(page.getByText(/Agendamento diário removido/)).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole('button', { name: /Configurar agendamento/ })).toBeVisible({ timeout: 10000 });
  });

  test('9. isola dados entre usuários', async ({ page }) => {
    await givenAuthenticated(page);
    currentUser = {
      id: 'user-a',
      email: 'a@nexus.local',
      full_name: 'Usuario A',
      display_name: 'A',
      phone: null,
      has_phone_consent: false,
      linked_providers: [],
      has_password: true,
    };
    feedbackData = [
      {
        id: 'fb-a',
        vacancy_id: 'v-a',
        company: 'Empresa A',
        sentiment: 'positivo',
        reason: null,
        work_mode: null,
        created_at: iso(new Date()),
        updated_at: iso(new Date()),
      },
    ];
    runsData = [
      {
        id: 'run-a',
        trigger: 'sob_demanda',
        status: 'concluido',
        total_raw: 5,
        total_unique: 3,
        deduplicated_count: 2,
        started_at: iso(new Date()),
        finished_at: iso(new Date()),
      },
    ];
    await page.goto('/busca-inteligente');
    await expect(page.getByText(/Empresa A/)).toBeVisible();
    await expect(page.getByText(/Empresa B/)).not.toBeVisible();

    currentUser = {
      id: 'user-b',
      email: 'b@nexus.local',
      full_name: 'Usuario B',
      display_name: 'B',
      phone: null,
      has_phone_consent: false,
      linked_providers: [],
      has_password: true,
    };
    feedbackData = [
      {
        id: 'fb-b',
        vacancy_id: 'v-b',
        company: 'Empresa B',
        sentiment: 'negativo',
        reason: null,
        work_mode: null,
        created_at: iso(new Date()),
        updated_at: iso(new Date()),
      },
    ];
    runsData = [
      {
        id: 'run-b',
        trigger: 'diaria',
        status: 'concluido',
        total_raw: 8,
        total_unique: 4,
        deduplicated_count: 4,
        started_at: iso(new Date()),
        finished_at: iso(new Date()),
      },
    ];
    await page.goto('/busca-inteligente');
    await expect(page.getByText(/Empresa B/)).toBeVisible();
    await expect(page.getByText(/Empresa A/)).not.toBeVisible();
  });

});
