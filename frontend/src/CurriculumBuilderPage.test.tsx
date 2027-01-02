import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CurriculumBuilderPage } from './CurriculumBuilderPage';
import { ApiError, endpoints } from './api';
import type { CurriculumConversation } from './domain';

const sampleConversation: CurriculumConversation = {
  id: 'conv-1',
  title: 'Currículo — Pessoa Desenvolvedora',
  version: 1,
  messages: [
    {
      role: 'assistant',
      content: 'Reaproveitei seus dados do perfil. Qual é o seu resumo profissional?',
      created_at: '2026-01-01T10:00:00Z',
    },
  ],
  draft: {
    target_role: 'Pessoa Desenvolvedora',
    name: 'Maria Lima',
    location: 'Recife',
    professional_summary: null,
    technical_skills: ['Python', 'React'],
    behavioral_skills: [],
    technologies: [],
    experiences: [],
    education: [],
    languages: [],
    projects: [],
    certifications: [],
    links: [],
    pending_items: ['Resumo profissional ausente.'],
  },
  questions: [
    {
      field: 'professional_summary',
      question: 'Como você resumiria sua trajetória?',
      reason: 'O resumo profissional está vazio.',
    },
  ],
  summary: 'Rascunho inicial',
  ai_status: null,
  ai_available: true,
  ai_provider_used: null,
  ai_model_used: null,
  created_at: '2026-01-01T10:00:00Z',
  updated_at: '2026-01-01T10:00:00Z',
};

describe('CurriculumBuilderPage', () => {
  beforeEach(() => {
    endpoints.curriculumConversations = vi.fn().mockResolvedValue({
      items: [
        {
          id: 'conv-1',
          title: sampleConversation.title,
          version: 1,
          target_role: 'Pessoa Desenvolvedora',
          pending_count: 1,
          messages_count: 1,
          updated_at: sampleConversation.updated_at,
        },
      ],
    });
    endpoints.curriculumConversation = vi.fn().mockResolvedValue(sampleConversation);
    endpoints.curriculumVersions = vi.fn().mockResolvedValue({ items: [] });
    endpoints.saveCurriculumVersion = vi.fn().mockResolvedValue({
      version: {
        id: 'ver-1',
        conversation_id: 'conv-1',
        document_id: 'doc-1',
        version_number: 1,
        filename: 'curriculo-maria.docx',
        target_role: 'Pessoa Desenvolvedora',
        snapshot: sampleConversation.draft,
        created_at: '2026-01-01T10:05:00Z',
      },
      document_id: 'doc-1',
      document_version: 1,
      filename: 'curriculo-maria.docx',
    });
  });

  it('carrega conversa com dados do perfil, exige confirmação explícita e salva versão', async () => {
    render(
      <MemoryRouter>
        <CurriculumBuilderPage />
      </MemoryRouter>,
    );

    await screen.findByDisplayValue('Maria Lima');
    expect(screen.getByText('Resumo profissional ausente.')).toBeTruthy();

    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Salvar nova versão no Document Center' }));
    await screen.findByRole('dialog', { name: 'Confirmar nova versão' });

    await user.click(screen.getByRole('button', { name: 'Confirmar e salvar versão' }));
    await screen.findByText(/Versão v1 \(curriculo-maria\.docx\) salva com segurança/i);
    expect(endpoints.saveCurriculumVersion).toHaveBeenCalledWith(
      'conv-1',
      expect.objectContaining({ confirm: true, expected_version: 1 }),
    );
  });

  it('preserva o texto digitado pelo usuário quando ocorre erro no envio', async () => {
    endpoints.sendCurriculumMessage = vi
      .fn()
      .mockRejectedValue(new ApiError(503, 'Provedor indisponível'));

    render(
      <MemoryRouter>
        <CurriculumBuilderPage />
      </MemoryRouter>,
    );

    await screen.findByDisplayValue('Maria Lima');
    const textarea = screen.getByLabelText('Responder ou pedir ajuste no currículo') as HTMLTextAreaElement;

    const user = userEvent.setup();
    await user.type(textarea, 'Minha experiência real em FastAPI');
    await user.click(screen.getByRole('button', { name: 'Enviar' }));

    await screen.findByText('Provedor indisponível');
    expect(textarea.value).toBe('Minha experiência real em FastAPI');
  });
});
