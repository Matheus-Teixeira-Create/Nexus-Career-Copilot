import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, endpoints } from './api';
import type {
  Document,
  DocumentConfigResponse,
  DocumentListResponse,
  DocumentTextResponse,
  DocumentType,
} from './domain';
import { PageHeader } from './pages';
import { PageState } from './ui';

const ACCEPTED_TYPES = '.pdf,.docx';

function formatBytes(bytes: number): string {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function documentTypeLabel(type: string): string {
  return type === 'curriculum' ? 'Currículo' : 'Documento';
}

export function DocumentCenterPage() {
  const [config, setConfig] = useState<DocumentConfigResponse | null>(null);
  const [documents, setDocuments] = useState<Document[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [selectedType, setSelectedType] = useState<DocumentType>('curriculum');
  const [showCreateInfo, setShowCreateInfo] = useState(false);
  const [preview, setPreview] = useState<DocumentTextResponse | null>(null);
  const [previewLoadingId, setPreviewLoadingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [noticeMsg, setNotice] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [replacingId, setReplacingId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadConfig = useCallback(async () => {
    try {
      const cfg = await endpoints.documentConfig();
      setConfig(cfg);
    } catch {
      // Configuração padrão usada como fallback informativo.
    }
  }, []);

  const loadDocuments = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data: DocumentListResponse = await endpoints.documents();
      setDocuments(data.items);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Não foi possível carregar os documentos.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadConfig();
    void loadDocuments();
  }, [loadConfig, loadDocuments]);

  const uploadFile = async (file: File) => {
    const allowed = config?.allowed_extensions ?? ['.pdf', '.docx'];
    const maxBytes = config?.max_upload_size_bytes ?? 10 * 1024 * 1024;
    const maxMb = config?.max_upload_size_mb ?? 10;
    const dotIdx = file.name.lastIndexOf('.');
    const ext = dotIdx >= 0 ? file.name.toLowerCase().slice(dotIdx) : '';

    if (!allowed.includes(ext)) {
      setError(`Extensão '${ext || 'sem extensão'}' não permitida. Use: ${allowed.join(', ')}.`);
      return;
    }
    if (file.size > maxBytes) {
      setError(`Arquivo excede o limite de ${maxMb} MB.`);
      return;
    }

    setUploading(true);
    setError(null);
    setNotice(null);
    try {
      await endpoints.uploadDocument(file, selectedType);
      setNotice(
        selectedType === 'curriculum'
          ? 'Currículo enviado com sucesso para sua área privada.'
          : 'Documento enviado com sucesso para sua área privada.',
      );
      if (fileInputRef.current) fileInputRef.current.value = '';
      await loadDocuments();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Falha ao enviar o documento.');
    } finally {
      setUploading(false);
    }
  };

  const handleUpload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    await uploadFile(file);
  };

  const handleDrop = async (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    const file = event.dataTransfer?.files?.[0];
    if (!file) return;
    await uploadFile(file);
  };

  const handlePreview = async (id: string) => {
    setPreviewLoadingId(id);
    setError(null);
    try {
      const data = await endpoints.documentText(id);
      setPreview(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Não foi possível visualizar o documento.');
    } finally {
      setPreviewLoadingId(null);
    }
  };

  const handleDownload = async (id: string) => {
    try {
      const blob = await endpoints.downloadDocument(id);
      const docItem = documents.find((d) => d.id === id);
      const url = URL.createObjectURL(blob);
      const a = window.document.createElement('a');
      a.href = url;
      a.download = docItem?.filename || 'documento';
      window.document.body.appendChild(a);
      a.click();
      window.document.body.removeChild(a);
      URL.revokeObjectURL(url);
      setNotice('Download iniciado.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Falha ao baixar o documento.');
    }
  };

  const handleReplace = async (id: string, file: File) => {
    if (!file) return;
    setReplacingId(id);
    setError(null);
    setNotice(null);
    try {
      await endpoints.replaceDocument(id, file);
      setNotice('Documento substituído com sucesso.');
      if (preview?.id === id) setPreview(null);
      await loadDocuments();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Falha ao substituir o documento.');
    } finally {
      setReplacingId(null);
    }
  };

  const handleDelete = async (id: string) => {
    setDeletingId(id);
    setError(null);
    try {
      await endpoints.deleteDocument(id);
      setNotice('Documento excluído.');
      if (preview?.id === id) setPreview(null);
      await loadDocuments();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Falha ao excluir o documento.');
    } finally {
      setDeletingId(null);
      setConfirmDeleteId(null);
    }
  };

  if (loading) {
    return (
      <>
        <PageHeader
          eyebrow="DOCUMENTOS PRIVADOS"
          title="Currículos e documentos"
          description="Gerencie seu currículo e arquivos profissionais em uma área privada."
        />
        <PageState kind="loading" message="Carregando seus documentos…" />
      </>
    );
  }

  return (
    <>
      <PageHeader
        eyebrow="DOCUMENTOS PRIVADOS"
        title="Currículos e documentos"
        description="Área privada sem URL pública. Apenas sua conta pode visualizar, substituir ou excluir seus arquivos."
      />

      {error && <div className="error" role="alert">{error}</div>}
      {noticeMsg && <div className="notice" role="status" aria-live="polite">{noticeMsg}</div>}

      <section className="panel stack" style={{ marginBottom: 18 }}>
        <p className="eyebrow">COMECE POR AQUI</p>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
          <button
            type="button"
            className="button button-primary"
            onClick={() => {
              setSelectedType('curriculum');
              setShowCreateInfo(false);
              fileInputRef.current?.click();
            }}
          >
            Já tenho currículo
          </button>
          <button
            type="button"
            className="button button-quiet"
            onClick={() => setShowCreateInfo((v) => !v)}
          >
            Criar currículo
          </button>
        </div>

        {showCreateInfo && (
          <div className="criteria-questions" role="status">
            <strong>Criação conversacional de currículo em preparação</strong>
            <p className="muted" style={{ margin: '6px 0 10px' }}>
              Enquanto preparamos o fluxo guiado de criação (Issue #38), você já pode organizar
              suas experiências e habilidades no seu perfil profissional ou conversar com o
              assistente Nexus.
            </p>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <Link className="button button-small button-primary" to="/perfil">
                Atualizar perfil profissional
              </Link>
              <Link className="button button-small button-quiet" to="/assistente">
                Abrir assistente Nexus
              </Link>
            </div>
          </div>
        )}
      </section>

      <section className="panel">
        <div className="upload-zone" onDragOver={(e) => e.preventDefault()} onDrop={handleDrop}>
          <input
            ref={fileInputRef}
            type="file"
            accept={ACCEPTED_TYPES}
            disabled={uploading}
            onChange={handleUpload}
            aria-label="Selecionar arquivo PDF ou DOCX"
            style={{ display: 'none' }}
          />
          <p className="eyebrow">ENVIO PRIVADO</p>
          <h3>Anexar arquivo</h3>
          <p className="muted">
            Formatos: {config?.allowed_extensions.join(', ') || ACCEPTED_TYPES}. Limite:{' '}
            {config?.max_upload_size_mb || 10} MB.
          </p>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', marginTop: 10 }}>
            <label>
              <span className="visually-hidden">Tipo do documento</span>
              <select
                aria-label="Tipo do documento"
                value={selectedType}
                onChange={(e) => setSelectedType(e.target.value as DocumentType)}
              >
                <option value="curriculum">Currículo</option>
                <option value="document">Documento complementar</option>
              </select>
            </label>
            <button
              type="button"
              className="button button-quiet"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
            >
              {uploading ? 'Enviando…' : 'Escolher arquivo'}
            </button>
          </div>
        </div>
      </section>

      {preview && (
        <section className="panel stack" style={{ marginTop: 18 }} aria-label="Visualização do documento">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
            <div>
              <p className="eyebrow">VISUALIZAÇÃO PRIVADA (TEXTO EXTRAÍDO)</p>
              <h3>{preview.filename}</h3>
            </div>
            <button type="button" className="button button-small button-quiet" onClick={() => setPreview(null)}>
              Fechar
            </button>
          </div>
          {preview.extracted_text ? (
            <pre style={{ whiteSpace: 'pre-wrap', maxHeight: 320, overflowY: 'auto', margin: 0, padding: 12, background: 'rgba(0,0,0,.18)', borderRadius: 8 }}>
              {preview.extracted_text}
            </pre>
          ) : (
            <p className="muted">
              Não foi possível extrair texto automaticamente deste arquivo. Use o botão Baixar para abrir o original.
            </p>
          )}
        </section>
      )}

      <section className="panel" style={{ marginTop: 24 }}>
        <p className="eyebrow">SEUS DOCUMENTOS</p>
        {documents.length === 0 ? (
          <PageState
            kind="empty"
            message="Nenhum documento enviado ainda."
            action={
              <button
                type="button"
                className="button button-primary"
                onClick={() => {
                  setSelectedType('curriculum');
                  fileInputRef.current?.click();
                }}
              >
                Enviar primeiro currículo
              </button>
            }
          />
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '.86rem' }}>
              <thead>
                <tr style={{ textAlign: 'left', borderBottom: '1px solid var(--line)' }}>
                  <th style={{ padding: '12px 8px', color: 'var(--muted)' }}>Arquivo</th>
                  <th style={{ padding: '12px 8px', color: 'var(--muted)' }}>Tipo</th>
                  <th style={{ padding: '12px 8px', color: 'var(--muted)' }}>Tamanho</th>
                  <th style={{ padding: '12px 8px', color: 'var(--muted)' }}>Enviado em</th>
                  <th style={{ padding: '12px 8px', color: 'var(--muted)', textAlign: 'right' }}>Versão</th>
                  <th style={{ padding: '12px 8px', color: 'var(--muted)', textAlign: 'right' }}>Ações</th>
                </tr>
              </thead>
              <tbody>
                {documents.map((doc) => (
                  <tr key={doc.id} style={{ borderBottom: '1px solid var(--line)' }}>
                    <td style={{ padding: '10px 8px', color: 'var(--text)' }}>{doc.filename}</td>
                    <td style={{ padding: '10px 8px', color: 'var(--muted)' }}>{documentTypeLabel(doc.document_type)}</td>
                    <td style={{ padding: '10px 8px', color: 'var(--muted)' }}>{formatBytes(doc.file_size)}</td>
                    <td style={{ padding: '10px 8px', color: 'var(--muted)' }}>{formatDate(doc.uploaded_at)}</td>
                    <td style={{ padding: '10px 8px', color: 'var(--muted)', textAlign: 'right' }}>{doc.version}</td>
                    <td style={{ padding: '10px 8px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                      <button
                        type="button"
                        className="button button-quiet button-small"
                        onClick={() => void handlePreview(doc.id)}
                        disabled={previewLoadingId === doc.id}
                      >
                        {previewLoadingId === doc.id ? 'Lendo…' : 'Visualizar'}
                      </button>
                      <button
                        type="button"
                        className="button button-quiet button-small"
                        style={{ marginLeft: 6 }}
                        onClick={() => void handleDownload(doc.id)}
                        disabled={deletingId === doc.id}
                      >
                        Baixar
                      </button>
                      <button
                        type="button"
                        className="button button-quiet button-small"
                        style={{ marginLeft: 6 }}
                        onClick={() => {
                          const input = window.document.createElement('input');
                          input.type = 'file';
                          input.accept = ACCEPTED_TYPES;
                          input.onchange = (e: Event) => {
                            const target = e.target as HTMLInputElement | null;
                            if (target?.files?.[0]) void handleReplace(doc.id, target.files[0]);
                          };
                          input.click();
                        }}
                        disabled={replacingId === doc.id || uploading}
                      >
                        Substituir
                      </button>
                      <button
                        type="button"
                        className="button button-danger button-small"
                        style={{ marginLeft: 6 }}
                        onClick={() => setConfirmDeleteId(doc.id)}
                        disabled={deletingId === doc.id}
                      >
                        Excluir
                      </button>
                      {confirmDeleteId === doc.id && (
                        <div style={{ marginTop: 8, padding: 10, background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 8, whiteSpace: 'normal', textAlign: 'left' }}>
                          <p style={{ margin: '0 0 10px', fontSize: '.82rem', color: 'var(--text)' }}>
                            Tem certeza que deseja excluir &ldquo;{doc.filename}&rdquo;? Esta ação não pode ser desfeita.
                          </p>
                          <button
                            type="button"
                            className="button button-danger button-small"
                            onClick={() => void handleDelete(doc.id)}
                            disabled={deletingId === doc.id}
                          >
                            {deletingId === doc.id ? 'Excluindo…' : 'Confirmar exclusão'}
                          </button>
                          <button
                            type="button"
                            className="button button-quiet button-small"
                            style={{ marginLeft: 6 }}
                            onClick={() => setConfirmDeleteId(null)}
                          >
                            Cancelar
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
