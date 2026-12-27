import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AssistantPage } from './AssistantPage';
import { PreferencesPage } from './PreferencesPage';
import { ApiError, endpoints } from './api';
import type { AssistantConversation, UnderstandingSummary, UserPreferenceItem } from './domain';

const sampleSummary: UnderstandingSummary = {
  mandatory: [
    {
      id: 'p1', category: 'work_mode', value: 'remoto', priority: 'obrigatorio',
      source: 'usuario', status: 'ativo', confidence: 0.96, negated: false, version: 1,
      created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
    },
  ],
  flexible: [],
  pending_confirmation: [
    {
      id: 'p2', category: 'company_culture', value: ['autonomia'], priority: 'flexivel',
      source: 'ia_sugerida', status: 'pendente_confirmacao', confidence: 0.65, negated: false, version: 1,
      created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
    },
  ],
  profile_reused_categories: ['location'],
  total_active: 1,
  total_pending: 1,
};

const sampleConv: AssistantConversation = {
  id: 'c1',
  title: 'Carreira Backend',
  version: 1,
  messages: [
    { id: 'm1', role: 'user', content: 'Quero somente remoto', intent: null, created_at: '2026-01-01T00:00:00Z' },
    { id: 'm2', role: 'assistant', content: 'Anotado! Remoto obrigatório.', intent: 'definir_preferencias', created_at: '2026-01-01T00:00:01Z' },
  ],
  summary: 'Busca remota.',
  detected_intent: 'definir_preferencias',
  contradictions: [],
  questions: [],
  synced_criteria_fields: ['work_mode'],
  ai_status: 'ok',
  ai_available: true,
  ai_provider_used: 'fake',
  ai_model_used: 'fake:free',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:01Z',
};

describe('AssistantPage', () => {
  beforeEach(() => {
    endpoints.assistantConversations = vi.fn().mockResolvedValue({ items: [] });
    endpoints.preferences = vi.fn().mockResolvedValue({ items: [], summary: sampleSummary });
  });

  it('envia mensagem e exibe resposta do assistente e resumo', async () => {
    endpoints.startAssistantConversation = vi.fn().mockResolvedValue(sampleConv);
    render(<MemoryRouter><AssistantPage /></MemoryRouter>);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Enviar mensagem para o assistente Nexus'), 'Quero somente remoto');
    await user.click(screen.getByRole('button', { name: 'Enviar mensagem' }));

    await screen.findByText('Anotado! Remoto obrigatório.');
    expect(screen.getByText('Obrigatórias (1)')).toBeTruthy();
    expect(screen.getByText(/Sugestões não confirmadas \(1\)/)).toBeTruthy();
  });

  it('preserva mensagem digitada em caso de erro', async () => {
    endpoints.startAssistantConversation = vi.fn().mockRejectedValue(new ApiError(500, 'Erro no servidor'));
    render(<MemoryRouter><AssistantPage /></MemoryRouter>);
    const user = userEvent.setup();
    const textarea = screen.getByLabelText('Enviar mensagem para o assistente Nexus') as HTMLTextAreaElement;
    await user.type(textarea, 'Texto que nao pode sumir');
    await user.click(screen.getByRole('button', { name: 'Enviar mensagem' }));

    await screen.findByRole('alert');
    expect(textarea.value).toBe('Texto que nao pode sumir');
  });

  it('avisa claramente quando a IA está indisponível', async () => {
    endpoints.startAssistantConversation = vi.fn().mockResolvedValue({
      ...sampleConv, ai_available: false, ai_status: 'indisponivel',
    });
    render(<MemoryRouter><AssistantPage /></MemoryRouter>);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Enviar mensagem para o assistente Nexus'), 'Olá');
    await user.click(screen.getByRole('button', { name: 'Enviar mensagem' }));

    await screen.findByText(/indisponível no momento/i);
  });
});

describe('PreferencesPage', () => {
  const prefActive: UserPreferenceItem = sampleSummary.mandatory[0];
  const prefPending: UserPreferenceItem = sampleSummary.pending_confirmation[0];

  it('confirma sugestão pendente, edita, exclui e sincroniza critérios', async () => {
    endpoints.preferences = vi.fn().mockResolvedValue({
      items: [prefActive, prefPending],
      summary: sampleSummary,
    });
    endpoints.updatePreference = vi.fn().mockResolvedValue({ ...prefPending, status: 'ativo' });
    endpoints.deletePreference = vi.fn().mockResolvedValue(undefined);
    endpoints.syncPreferencesToCriteria = vi.fn().mockResolvedValue({
      synced_fields: ['work_mode'],
      saved_criteria: {
        professional_area: null, desired_title: null, work_mode: 'remoto',
        location: null, seniority: null, salary_min: null, salary_max: null, skills: [],
      },
    });

    render(<MemoryRouter><PreferencesPage /></MemoryRouter>);
    await screen.findByText('Preferências ativas (1)');
    expect(screen.getByText('Sugestões aguardando confirmação (1)')).toBeTruthy();

    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Confirmar' }));
    await screen.findByText(/confirmada/i);

    await user.click(screen.getByRole('button', { name: 'Sincronizar com critérios' }));
    await screen.findByText(/Critérios sincronizados/i);

    const deleteButtons = screen.getAllByRole('button', { name: 'Excluir' });
    await user.click(deleteButtons[0]);
    await screen.findByText(/removida/i);
  });
});
