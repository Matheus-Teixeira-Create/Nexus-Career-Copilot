import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CriteriaConversation } from './CriteriaConversation';
import { ApiError, endpoints } from './api';
import type { CriteriaConversationSession } from './domain';

const baseSession: CriteriaConversationSession = {
  id: 'sess-1',
  title: 'Python Remoto',
  status: 'pronto_para_confirmar',
  version: 1,
  messages: [
    { id: 'm1', role: 'user', content: 'Quero Python somente remoto', created_at: '2026-01-01T00:00:00Z' },
    { id: 'm2', role: 'assistant', content: 'Organizei seus critérios.', created_at: '2026-01-01T00:00:01Z' },
  ],
  draft: {
    mandatory: { work_mode: 'remoto' },
    flexible: { desired_companies: ['Nubank'] },
    company_preferences: ['Nubank'],
    negations: {},
    profile_reused_fields: ['location'],
    contradictions: [],
    clarification_questions: [],
    items: [
      { key: 'work_mode', value: 'remoto', priority: 'obrigatorio', source: 'ia_inferido', negated: false, original_text: 'somente remoto' },
      { key: 'desired_companies', value: ['Nubank'], priority: 'flexivel', source: 'ia_inferido', negated: false, original_text: 'Nubank' },
    ],
  },
  confirmed_snapshot: null,
  ai_status: 'ok',
  ai_available: true,
  ai_provider_used: 'openrouter-fake',
  ai_model_used: 'fake:free',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:01Z',
  confirmed_at: null,
};

describe('CriteriaConversation', () => {
  beforeEach(() => {
    endpoints.criteriaConversations = vi.fn().mockResolvedValue({ items: [] });
  });

  it('envia mensagem, exibe obrigatório/flexível e confirma critérios', async () => {
    const onConfirmed = vi.fn();
    endpoints.startCriteriaConversation = vi.fn().mockResolvedValue(baseSession);
    endpoints.confirmConversationCriteria = vi.fn().mockResolvedValue({
      session: { ...baseSession, status: 'confirmado', confirmed_at: '2026-01-01T00:05:00Z' },
      saved_criteria: {
        professional_area: null, desired_title: null, work_mode: 'remoto',
        location: null, seniority: null, salary_min: null, salary_max: null, skills: [],
      },
    });

    render(<CriteriaConversation onCriteriaConfirmed={onConfirmed} />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Descreva a vaga desejada'), 'Quero Python somente remoto');
    await user.click(screen.getByRole('button', { name: 'Interpretar critérios' }));

    await screen.findByText('Organizei seus critérios.');
    expect(screen.getByText('Obrigatórios (1)')).toBeTruthy();
    expect(screen.getByText('Flexíveis (1)')).toBeTruthy();

    await user.click(screen.getByRole('button', { name: 'Confirmar e salvar critérios' }));
    await screen.findByText('Critérios confirmados e salvos com sucesso.');
    expect(onConfirmed).toHaveBeenCalledTimes(1);
  });

  it('permite editar critério individualmente', async () => {
    endpoints.startCriteriaConversation = vi.fn().mockResolvedValue(baseSession);
    endpoints.editConversationCriterion = vi.fn().mockResolvedValue({
      ...baseSession,
      draft: {
        ...baseSession.draft,
        items: [
          { key: 'work_mode', value: 'híbrido', priority: 'flexivel', source: 'edicao_manual', negated: false, original_text: null },
        ],
        mandatory: {},
        flexible: { work_mode: 'híbrido' },
      },
    });

    render(<CriteriaConversation />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Descreva a vaga desejada'), 'Quero Python somente remoto');
    await user.click(screen.getByRole('button', { name: 'Interpretar critérios' }));
    await screen.findByText('Organizei seus critérios.');

    const editButtons = screen.getAllByRole('button', { name: 'Editar' });
    await user.click(editButtons[0]);
    const input = screen.getByDisplayValue('remoto');
    await user.clear(input);
    await user.type(input, 'híbrido');
    await user.click(screen.getByRole('button', { name: 'Salvar' }));

    await screen.findByText(/atualizado/i);
    expect(endpoints.editConversationCriterion).toHaveBeenCalled();
  });

  it('preserva o texto digitado em caso de falha da requisição', async () => {
    endpoints.startCriteriaConversation = vi.fn().mockRejectedValue(new ApiError(500, 'Falha temporária'));
    render(<CriteriaConversation />);
    const user = userEvent.setup();
    const textarea = screen.getByLabelText('Descreva a vaga desejada') as HTMLTextAreaElement;
    await user.type(textarea, 'Minha descrição importante');
    await user.click(screen.getByRole('button', { name: 'Interpretar critérios' }));

    await screen.findByRole('alert');
    expect(textarea.value).toBe('Minha descrição importante');
  });

  it('exibe aviso claro quando IA está indisponível', async () => {
    endpoints.startCriteriaConversation = vi.fn().mockResolvedValue({
      ...baseSession,
      ai_available: false,
      ai_status: 'indisponivel',
    });
    render(<CriteriaConversation />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Descreva a vaga desejada'), 'Busco vaga');
    await user.click(screen.getByRole('button', { name: 'Interpretar critérios' }));

    await screen.findByText(/indisponível no momento/i);
  });
});
