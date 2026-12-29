import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AgentCenterPage } from './AgentCenterPage';
import { endpoints } from './api';
import type { AgentCenterOverview } from './domain';

const sampleOverview: AgentCenterOverview = {
  counts: {
    conversations: 1,
    tasks: 1,
    search_runs: 1,
    pending_approvals: 1,
    active_automations: 1,
    active_preferences: 2,
    pending_preferences: 0,
  },
  conversations: [
    {
      id: 'c1',
      title: 'Carreira Backend',
      messages_count: 4,
      detected_intent: 'definir_preferencias',
      updated_at: '2026-01-01T00:00:00Z',
    },
  ],
  tasks: [
    {
      id: 't1',
      task_type: 'job_search',
      status: 'pending',
      error_code: null,
      attempt_count: 0,
      max_attempts: 3,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
      completed_at: null,
    },
  ],
  search_runs: [
    {
      id: 's1',
      trigger: 'diaria',
      status: 'concluida',
      total_raw: 10,
      total_unique: 8,
      deduplicated_count: 2,
      started_at: '2026-01-01T00:00:00Z',
      finished_at: '2026-01-01T00:01:00Z',
    },
  ],
  approvals: [
    {
      id: 'a1',
      action_type: 'application_submission',
      status: 'pending',
      summary: 'Enviar candidatura Python',
      metadata: {},
      decision_note: null,
      decided_by_user_id: null,
      decided_at: null,
      executed_at: null,
      version: 1,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    },
  ],
  autonomy: {
    auto_job_search: false,
    auto_compatibility_analysis: true,
    auto_draft_preparation: false,
    require_approval_for_external_actions: true,
    updated_at: '2026-01-01T00:00:00Z',
  },
  automations: [
    {
      id: 'au1',
      task_type: 'job_search',
      timezone: 'America/Sao_Paulo',
      run_hour: 9,
      run_minute: 0,
      enabled: true,
      last_run_at: null,
      next_run_at: null,
    },
  ],
  activities: [],
  memory_summary: {
    mandatory: [],
    flexible: [],
    pending_confirmation: [],
    profile_reused_categories: [],
    total_active: 2,
    total_pending: 0,
  },
  ai_usage: {
    ai_configured: true,
    total_requests: 3,
    total_input_tokens: 150,
    total_output_tokens: 100,
    total_tokens: 250,
    by_provider: [
      { provider: 'openrouter', requests: 3, input_tokens: 150, output_tokens: 100, total_tokens: 250 },
    ],
    quota: {
      daily_messages_used: 3,
      daily_messages_limit: 20,
      daily_evaluations_used: 0,
      daily_evaluations_limit: 1,
      global_used: 3,
      global_limit: 100,
      remaining_messages: 17,
      remaining_evaluations: 1,
      is_available: true,
      reset_at: null,
    },
  },
};

describe('AgentCenterPage', () => {
  beforeEach(() => {
    endpoints.agentCenterOverview = vi.fn().mockResolvedValue(sampleOverview);
    endpoints.approveAction = vi.fn().mockResolvedValue({ ...sampleOverview.approvals[0], status: 'approved' });
    endpoints.rejectAction = vi.fn().mockResolvedValue({ ...sampleOverview.approvals[0], status: 'rejected' });
    endpoints.updateAutonomyConfig = vi.fn().mockResolvedValue({ ...sampleOverview.autonomy, auto_job_search: true });
    endpoints.pauseTask = vi.fn().mockResolvedValue({});
  });

  it('exibe métricas, navega nas abas e aprova ação pendente', async () => {
    render(<MemoryRouter><AgentCenterPage /></MemoryRouter>);
    await screen.findByText('250');

    const user = userEvent.setup();
    await user.click(screen.getByRole('tab', { name: /Aprovações/ }));
    await screen.findByText('Enviar candidatura Python');
    await user.click(screen.getByRole('button', { name: 'Aprovar' }));
    await screen.findByText('Ação aprovada com sucesso.');
    expect(endpoints.approveAction).toHaveBeenCalledWith('a1');
  });

  it('atualiza autonomia mantendo aprovação externa obrigatória bloqueada', async () => {
    render(<MemoryRouter><AgentCenterPage /></MemoryRouter>);
    await screen.findByText('250');

    const user = userEvent.setup();
    await user.click(screen.getByRole('tab', { name: 'Autonomia' }));
    const mandatoryCheckbox = screen.getByLabelText(/Exigir aprovação explícita/) as HTMLInputElement;
    expect(mandatoryCheckbox.checked).toBe(true);
    expect(mandatoryCheckbox.disabled).toBe(true);

    const searchCheckbox = screen.getByLabelText(/Permitir busca diária/);
    await user.click(searchCheckbox);
    expect(endpoints.updateAutonomyConfig).toHaveBeenCalledWith({ auto_job_search: true });
  });

  it('exibe consumo de IA por provedor', async () => {
    render(<MemoryRouter><AgentCenterPage /></MemoryRouter>);
    await screen.findByText('250');

    const user = userEvent.setup();
    await user.click(screen.getByRole('tab', { name: 'Consumo de IA' }));
    await screen.findByText('openrouter');
    expect(screen.getByText(/3 req · 250 tokens/)).toBeTruthy();
  });
});
