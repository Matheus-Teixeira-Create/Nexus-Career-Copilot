import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DocumentCenterPage } from './DocumentCenterPage';
import { endpoints } from './api';
import type { Document } from './domain';

const sampleDoc: Document = {
  id: 'doc-1',
  user_id: 'u1',
  filename: 'meu_curriculo.docx',
  content_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  file_size: 2048,
  document_type: 'curriculum',
  version: 1,
  uploaded_at: '2026-01-01T12:00:00Z',
  updated_at: '2026-01-01T12:00:00Z',
};

describe('DocumentCenterPage', () => {
  beforeEach(() => {
    endpoints.documentConfig = vi.fn().mockResolvedValue({
      max_upload_size_bytes: 10 * 1024 * 1024,
      max_upload_size_mb: 10,
      allowed_extensions: ['.pdf', '.docx'],
    });
    endpoints.documents = vi.fn().mockResolvedValue({
      items: [sampleDoc],
      offset: 0,
      limit: 50,
      total: 1,
    });
    endpoints.documentText = vi.fn().mockResolvedValue({
      id: 'doc-1',
      filename: 'meu_curriculo.docx',
      content_type: sampleDoc.content_type,
      extracted_text: 'Experiência com Python e FastAPI',
      char_count: 32,
    });
    endpoints.deleteDocument = vi.fn().mockResolvedValue({
      id: 'doc-1',
      filename: 'meu_curriculo.docx',
      deleted_at: '2026-01-01T13:00:00Z',
    });
  });

  it('exibe opções Já tenho currículo e Criar currículo e visualiza texto extraído', async () => {
    render(<MemoryRouter><DocumentCenterPage /></MemoryRouter>);
    await screen.findByText('meu_curriculo.docx');
    expect(screen.getByRole('button', { name: 'Já tenho currículo' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Criar currículo' })).toBeTruthy();

    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Criar currículo' }));
    await screen.findByText(/Criação conversacional de currículo em preparação/i);

    await user.click(screen.getByRole('button', { name: 'Visualizar' }));
    await screen.findByText('Experiência com Python e FastAPI');
  });

  it('confirma e exclui documento privado', async () => {
    render(<MemoryRouter><DocumentCenterPage /></MemoryRouter>);
    await screen.findByText('meu_curriculo.docx');

    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Excluir' }));
    await user.click(screen.getByRole('button', { name: 'Confirmar exclusão' }));
    await screen.findByText('Documento excluído.');
    expect(endpoints.deleteDocument).toHaveBeenCalledWith('doc-1');
  });
});
