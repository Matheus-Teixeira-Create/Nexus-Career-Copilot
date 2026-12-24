/**
 * Testes end-to-end (E2E) do Nexus Career Copilot — Playwright.
 * Fluxos navegados por um usuário real no navegador. Não usam dados reais.
 * A confirmação de e-mail (sem SMTP) ocorre pelo terminal do backend; por isso
 * o fluxo de dashboard depende de um usuário já confirmado e, caso contrário, é
 * documentado como limitação (não simula aprovação).
 */

import { test, expect } from '@playwright/test';

const TEST_EMAIL = `nexus.e2e.${Date.now()}@gmail.com`;
const TEST_PASSWORD = 'Nexus@2026!';
const TEST_FULL_NAME = 'Usuario E2E Teste';
const TEST_DISPLAY_NAME = 'E2E';

test.describe('Nexus — navegação e autenticação (público)', () => {
  let consoleErrors: string[] = [];

  test.beforeEach(({ page }) => {
    consoleErrors = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });
  });

  test('abre a página de login e exibe elementos de autenticação', async ({ page }) => {
    await page.goto('/login');
    await expect(page).toHaveURL(/.*\/login/);
    await expect(page.locator('h1')).toContainText(/próximo passo começa aqui/);
    await expect(page.getByLabel(/E-mail/)).toBeVisible();
    await expect(page.getByLabel(/Senha/)).toBeVisible();
    await expect(page.getByRole('button', { name: /Entrar/ })).toBeVisible();
    await expect(page.getByText(/Ainda não tem conta/)).toBeVisible();
  });

  test('navega entre páginas públicas (login → esqueci-minha-senha → login)', async ({ page }) => {
    await page.goto('/login');
    // O frontend alterna o estado local (mode) sem mudar a URL; verifica o conteúdo renderizado.
    await page.getByRole('button', { name: /Esqueci minha senha/ }).click();
    await expect(page.locator('h1')).toContainText(/Esqueci minha senha/);
    await page.getByRole('button', { name: /Voltar ao login/ }).click();
    await expect(page).toHaveURL(/.*\/login/);
    await expect(page.locator('h1')).toContainText(/próximo passo começa aqui/);
  });

  test('cadastro com dados de teste exibe mensagem de confirmação de e-mail', async ({ page }) => {
    await page.goto('/login');
    await page.getByRole('button', { name: /Ainda não tem conta\? Crie uma conta\./ }).click();
    await expect(page.locator('h1')).toContainText(/Crie seu espaço de trabalho/);

    await page.getByLabel(/E-mail/).fill(TEST_EMAIL);
    await page.getByLabel(/Nome completo/).fill(TEST_FULL_NAME);
    await page.getByLabel(/Como prefere ser chamado\(a\)/).fill(TEST_DISPLAY_NAME);
    await page.getByLabel(/Senha/).fill(TEST_PASSWORD);

    await page.getByRole('button', { name: /Criar conta/ }).click();
    await expect(
      page.getByText(/enviaremos um e-mail de confirmação|Confira sua caixa de entrada/)
    ).toBeVisible({ timeout: 10000 });
  });

  test('validações de formulário bloqueiam senha fraca no cadastro', async ({ page }) => {
    await page.goto('/login');
    await page.getByRole('button', { name: /Ainda não tem conta\? Crie uma conta\./ }).click();
    await page.getByLabel(/E-mail/).fill(TEST_EMAIL);
    await page.getByLabel(/Nome completo/).fill(TEST_FULL_NAME);
    await page.getByLabel(/Como prefere ser chamado\(a\)/).fill(TEST_DISPLAY_NAME);
    await page.getByLabel(/Senha/).fill('123');

    await expect(page.getByRole('button', { name: /Criar conta/ })).toBeDisabled();
    await expect(page.getByText(/requisitos atendidos/)).toBeVisible();
  });

  test('login com credenciais inválidas exibe mensagem de erro', async ({ page }) => {
    await page.goto('/login');
    await page.getByLabel(/E-mail/).fill('nao-existe.nexus@gmail.com');
    await page.getByLabel(/Senha/).fill('SenhaErrada@1');
    await page.getByRole('button', { name: /Entrar/ }).click();
    await expect(page.getByText(/E-mail ou senha inválidos/)).toBeVisible({ timeout: 10000 });
  });

  test('páginas protegidas redirecionam para o login quando não autenticado', async ({ page }) => {
    await page.goto('/');
    await expect(page).toHaveURL(/.*\/login/);
    await page.goto('/perfil');
    await expect(page).toHaveURL(/.*\/login/);
    await page.goto('/criterios');
    await expect(page).toHaveURL(/.*\/login/);
  });

  test('não exibe erros JavaScript inesperados no console nas páginas públicas', async ({ page }) => {
    await page.goto('/login');
    await page.waitForTimeout(1500);
    const jsErrors = consoleErrors.filter((e) =>
      !e.includes('favicon') && !e.includes('404') && !e.includes('401')
    );
    expect(jsErrors).toEqual([]);
  });
});

test.describe('Nexus — fluxo de usuário autenticado (requer usuário confirmado)', () => {
  let consoleErrors: string[] = [];

  test.beforeEach(({ page }) => {
    consoleErrors = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });
  });

  test('cadastro cria conta não verificada e login informa necessidade de confirmar e-mail', async ({ page }) => {
    // Sem SMTP no ambiente de desenvolvimento, a confirmação de e-mail ocorre
    // apenas pelo terminal do backend. O cadastro cria a conta (202) mas ela
    // fica com e-mail não verificado; o login então retorna 428.
    await page.goto('/login');
    await page.getByRole('button', { name: /Ainda não tem conta\? Crie uma conta\./ }).click();
    await expect(page.locator('h1')).toContainText(/Crie seu espaço de trabalho/);

    await page.getByLabel(/E-mail/).fill(TEST_EMAIL);
    await page.getByLabel(/Nome completo/).fill(TEST_FULL_NAME);
    await page.getByLabel(/Como prefere ser chamado\(a\)/).fill(TEST_DISPLAY_NAME);
    await page.getByLabel(/Senha/).fill(TEST_PASSWORD);

    await page.getByRole('button', { name: /Criar conta/ }).click();
    await expect(
      page.getByText(/enviaremos um e-mail de confirmação|Confira sua caixa de entrada/)
    ).toBeVisible({ timeout: 10000 });

    // Agora tenta logar com a conta recém-criada (não verificada).
    await page.getByRole('button', { name: /Entrar/ }).click();
    await page.getByLabel(/E-mail/).fill(TEST_EMAIL);
    await page.getByLabel(/Senha/).fill(TEST_PASSWORD);
    await page.getByRole('button', { name: /Entrar/ }).click();

    // Espera a página permanecer em /login com o aviso de e-mail não verificado.
    await page.waitForURL(/.*\/login/, { timeout: 10000 });
    await expect(page.locator('text=Confirme seu e-mail antes de entrar').first()).toBeVisible({ timeout: 5000 });

    // Limitação: sem SMTP não é possível confirmar o e-mail via UI, portanto
    // o fluxo de dashboard / perfil / critérios / logout não pode ser
    // exercido pelo navegador neste ambiente. Não se simula aprovação.
    test.skip(true, 'Usuário de teste não confirmado (sem SMTP); fluxo de dashboard pendente de confirmação de e-mail.');
  });

  test('não exibe erros JavaScript inesperados no console nas páginas públicas', async ({ page }) => {
    await page.goto('/login');
    await page.waitForTimeout(1500);
    const jsErrors = consoleErrors.filter((e) =>
      !e.includes('favicon') && !e.includes('404') && !e.includes('401')
    );
    expect(jsErrors).toEqual([]);
  });
});