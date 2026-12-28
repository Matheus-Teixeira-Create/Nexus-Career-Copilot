import { useEffect, useState, type FormEvent } from 'react';

import { Link } from 'react-router-dom';

import { ApiError, endpoints } from './api';

import {

  type DailySchedule,

  type FeedbackItem,

  type FeedbackSentiment,

  type IntelligentSearchRunSummary,

} from './domain';

import { PageHeader } from './pages';
import { PageState } from './ui';



function formatDateTime(iso: string | null): string {

  if (!iso) return '—';

  return new Date(iso).toLocaleString('pt-BR', {

    day: '2-digit',

    month: '2-digit',

    year: 'numeric',

    hour: '2-digit',

    minute: '2-digit',

  });

}



function retryButton(onClick: () => void) {

  return <button className="button button-quiet" onClick={onClick}>Tentar novamente</button>;

}



export function IntelligentSearchPage() {

  const [runs, setRuns] = useState<IntelligentSearchRunSummary[]>([]);

  const [feedback, setFeedback] = useState<FeedbackItem[]>([]);

  const [schedule, setSchedule] = useState<DailySchedule | null>(null);

  const [loading, setLoading] = useState(true);

  const [searching, setSearching] = useState(false);

  const [error, setError] = useState('');

  const [notice, setNotice] = useState('');

  const [reloadKey, setReloadKey] = useState(0);

  const [scheduleLoading, setScheduleLoading] = useState(false);

  const [scheduleForm, setScheduleForm] = useState<{

    timezone: string;

    run_hour: number;

    run_minute: number;

    enabled: boolean;

  }>({ timezone: 'America/Sao_Paulo', run_hour: 9, run_minute: 0, enabled: true });


  useEffect(() => {

    let alive = true;

    Promise.all([

      endpoints.intelligentSearchRuns(),

      endpoints.intelligentSearchFeedback(),

      endpoints.intelligentSearchSchedule(),

    ])

      .then(([runsResult, feedbackResult, scheduleResult]) => {

        if (!alive) return;

        setRuns(runsResult.items);

        setFeedback(feedbackResult.items);

        setSchedule(scheduleResult);

        setScheduleForm({

          timezone: scheduleResult?.timezone ?? 'America/Sao_Paulo',

          run_hour: scheduleResult?.run_hour ?? 9,

          run_minute: scheduleResult?.run_minute ?? 0,

          enabled: scheduleResult?.enabled ?? true,

        });

      })

      .catch((cause: unknown) => {

        if (!alive) return;

        setError(

          cause instanceof ApiError

            ? cause.message

            : 'Não foi possível carregar os dados da busca inteligente.'

        );

      })

      .finally(() => { if (alive) setLoading(false); });

    return () => { alive = false; };

  }, [reloadKey]);


  async function runSearch(event?: FormEvent) {

    if (event) event.preventDefault();

    setSearching(true);

    setError('');

    setNotice('');

    try {

      const run = await endpoints.intelligentSearchRun({

        use_ai_explanations: false,

      });

      setNotice(

        `Busca concluída: ${run.total_unique} vaga(s) única(s) encontrada(s).`

      );

      setReloadKey((n) => n + 1);

    } catch (cause: unknown) {

      setError(

        cause instanceof ApiError

          ? cause.message

          : 'Não foi possível executar a busca.'

      );

    } finally {

      setSearching(false);

    }

  }


  async function upsertFeedback(

    vacancyId: string,

    sentiment: FeedbackSentiment,

    reason: string

  ) {

    setError('');

    try {

      const item = await endpoints.intelligentSearchFeedbackUpsert(vacancyId, {

        sentiment,

        reason,

      });

      setFeedback((items) => {

        const existing = items.findIndex((i) => i.vacancy_id === vacancyId);

        if (existing >= 0) {

          const next = [...items];

          next[existing] = item;

          return next;

        }

        return [item, ...items];

      });

      setNotice(

        sentiment === 'positivo'

          ? 'Feedback positivo registrado.'

          : 'Feedback negativo registrado.'

      );

    } catch (cause: unknown) {

      setError(

        cause instanceof ApiError

          ? cause.message

          : 'Não foi possível registrar o feedback.'

      );

    }

  }



  async function deleteFeedback(vacancyId: string) {

    setError('');

    try {

      await endpoints.intelligentSearchFeedbackDelete(vacancyId);

      setFeedback((items) =>

        items.filter((i) => i.vacancy_id !== vacancyId)

      );

      setNotice('Feedback removido.');

    } catch (cause: unknown) {

      setError(

        cause instanceof ApiError

          ? cause.message

          : 'Não foi possível remover o feedback.'

      );

    }

  }


  async function configureSchedule(event: FormEvent) {

    event.preventDefault();

    setScheduleLoading(true);

    setError('');

    setNotice('');

    try {

      const updated = await endpoints.intelligentSearchScheduleConfigure({

        timezone: scheduleForm.timezone,

        run_hour: scheduleForm.run_hour,

        run_minute: scheduleForm.run_minute,

        enabled: scheduleForm.enabled,

      });

      setSchedule(updated);

      setNotice('Agendamento diário atualizado.');

    } catch (cause: unknown) {

      setError(

        cause instanceof ApiError

          ? cause.message

          : 'Não foi possível configurar o agendamento.'

      );

    } finally {

      setScheduleLoading(false);

    }

  }



  async function deleteSchedule() {

    setScheduleLoading(true);

    setError('');

    setNotice('');

    try {

      await endpoints.intelligentSearchScheduleDelete();

      setSchedule(null);

      setScheduleForm({

        timezone: 'America/Sao_Paulo',

        run_hour: 9,

        run_minute: 0,

        enabled: true,

      });

      setNotice('Agendamento diário removido.');

    } catch (cause: unknown) {

      setError(

        cause instanceof ApiError

          ? cause.message

          : 'Não foi possível remover o agendamento.'

      );

    } finally {

      setScheduleLoading(false);

    }

  }


  function handleTzChange(value: string) {

    setScheduleForm({ ...scheduleForm, timezone: value });

  }



  function handleHourChange(value: string) {

    setScheduleForm({ ...scheduleForm, run_hour: Number(value) || 0 });

  }



  function handleMinuteChange(value: string) {

    setScheduleForm({ ...scheduleForm, run_minute: Number(value) || 0 });

  }



  function handleEnabledChange(checked: boolean) {

    setScheduleForm({ ...scheduleForm, enabled: checked });

  }


  if (loading) return (

    <>

      <PageHeader

        eyebrow="BUSCA INTELIGENTE"

        title="Vagas recomendadas"

        description="Busque oportunidades alinhadas ao seu perfil e critérios."

      />

      <PageState kind="loading" message="Carregando…" />

    </>

  );



  if (error) return (

    <>

      <PageHeader

        eyebrow="BUSCA INTELIGENTE"

        title="Vagas recomendadas"

        description="Busque oportunidades alinhadas ao seu perfil e critérios."

      />

      <PageState

        kind="error"

        message={error}

        action={retryButton(() => setReloadKey((n) => n + 1))}

      />

    </>

  );



  return (

    <>

      <PageHeader

        eyebrow="BUSCA INTELIGENTE"

        title="Vagas recomendadas"

        description="O Nexus busca, normaliza, deduplica e ranqueia vagas para você."

      />

      {notice && (

        <p className="notice" role="status" aria-live="polite">{notice}</p>

      )}

      {error && <p className="error" role="alert">{error}</p>}



      <section className="panel stack" aria-label="Busca sob demanda">

        <div className="section-heading">

          <div>

            <p className="eyebrow">SOB DEMANDA</p>

            <h2>Executar nova busca</h2>

          </div>

          <button

            className="button button-primary"

            onClick={runSearch}

            disabled={searching}

          >

            {searching ? 'Buscando…' : '↗ Buscar vagas agora'}

          </button>

        </div>

        <p className="muted">

          A busca consulta apenas as fontes autorizadas configuradas (Adzuna

          quando credenciais estão presentes) e nunca simula oportunidades.

        </p>

      </section>



      <section className="panel stack" aria-label="Histórico de execuções">

        <div className="section-heading">

          <div>

            <p className="eyebrow">EXECUÇÕES</p>

            <h2>Histórico de buscas</h2>

          </div>

        </div>

        {runs.length === 0 ? (

          <PageState kind="empty" message="Nenhuma execução registrada ainda." />

        ) : (

          <div className="runs-list">

            {runs.map((run) => (

              <article key={run.id} className="run-row panel">

                <div className="run-info">

                  <strong>

                    {run.trigger === 'sob_demanda' ? 'Sob demanda' : 'Diária'}

                  </strong>

                  <span className="muted">

                    {formatDateTime(run.started_at)} →

                    {formatDateTime(run.finished_at)}

                  </span>

                  <br />

                  <span className="muted">

                    {run.total_raw} bruta(s) · {run.total_unique} única(s) ·

                    {run.deduplicated_count} duplicada(s) removida(s)

                  </span>

                </div>

                <Link

                  className="text-link"

                  to={`/busca-inteligente/${run.id}`}

                >

                  Ver detalhes <span aria-hidden="true">→</span>

                </Link>

              </article>

            ))}

          </div>

        )}

      </section>



      <section className="panel stack" aria-label="Feedback">

        <div className="section-heading">

          <div>

            <p className="eyebrow">FEEDBACK</p>

            <h2>Suas avaliações</h2>

          </div>

        </div>

        {feedback.length === 0 ? (

          <PageState kind="empty" message="Você ainda não avaliou nenhuma vaga." />

        ) : (

          <div className="feedback-list">

            {feedback.map((item) => (

              <article key={item.id} className="feedback-row panel">

                <div className="feedback-info">

                  <strong>{item.company ?? 'Empresa não informada'}</strong>

                  <span className="muted">· {item.sentiment}</span>

                  {item.reason && (

                    <p className="muted">{item.reason}</p>

                  )}

                </div>

                <div className="feedback-actions">

                  <button

                    className="button button-small button-quiet"

                    onClick={() =>

                      upsertFeedback(

                        item.vacancy_id,

                        item.sentiment === 'positivo' ? 'negativo' : 'positivo',

                        item.reason ?? ''

                      )

                    }

                  >

                    {

                      item.sentiment === 'positivo'

                        ? 'Marcar como negativa'

                        : 'Marcar como positiva'

                    }

                  </button>

                  <button

                    className="button button-small button-quiet"

                    onClick={() => deleteFeedback(item.vacancy_id)}

                  >

                    Remover

                  </button>

                </div>

              </article>

            ))}

          </div>

        )}

      </section>



      <section className="panel stack" aria-label="Agendamento diário">

        <div className="section-heading">

          <div>

            <p className="eyebrow">BUSCA DIÁRIA</p>

            <h2>Agendamento</h2>

          </div>

        </div>

        {schedule ? (
          <>

            <div className="schedule-info">

              <p><strong>Fuso horário:</strong> {schedule.timezone}</p>

              <p><strong>Horário:</strong> {String(schedule.run_hour).padStart(2, '0')}:{String(schedule.run_minute).padStart(2, '0')}</p>

              <p><strong>Status:</strong> {schedule.enabled ? 'Ativado' : 'Desativado'}</p>

              <p><strong>Próxima execução:</strong> {formatDateTime(schedule.next_run_at)}</p>

              <p><strong>Última execução:</strong> {formatDateTime(schedule.last_run_at)}</p>

            </div>

            <form className="stack" onSubmit={configureSchedule}>

              <div className="form-grid">

                <label>

                  Fuso horário

                  <input

                    required

                    value={scheduleForm.timezone}

                    onChange={(e) => handleTzChange(e.target.value)}

                  />

                </label>

                <label>

                  Hora

                  <input

                    type="number"

                    min="0"

                    max="23"

                    required

                    value={scheduleForm.run_hour}

                    onChange={(e) => handleHourChange(e.target.value)}

                  />

                </label>

                <label>

                  Minuto

                  <input

                    type="number"

                    min="0"

                    max="59"

                    required

                    value={scheduleForm.run_minute}

                    onChange={(e) => handleMinuteChange(e.target.value)}

                  />

                </label>

              </div>

              <label className="check-row">

                <input

                  type="checkbox"

                  checked={scheduleForm.enabled}

                  onChange={(e) => handleEnabledChange(e.target.checked)}

                />

                Busca diária ativada

              </label>

              <div className="form-actions">

                <button

                  className="button button-primary"

                  type="submit"

                  disabled={scheduleLoading}

                >

                  {scheduleLoading ? 'Salvando…' : 'Salvar agendamento'}

                </button>

                <button

                  className="button button-danger"

                  type="button"

                  onClick={deleteSchedule}

                  disabled={scheduleLoading}

                >

                  Remover agendamento

                </button>

              </div>

            </form>

        ) : (

          <form className="stack" onSubmit={configureSchedule}>

            <div className="form-grid">

              <label>

                Fuso horário

                <input

                  required

                  value={scheduleForm.timezone}

                  onChange={(e) => handleTzChange(e.target.value)}

                />

              </label>

              <label>

                Hora

                <input

                  type="number"

                  min="0"

                  max="23"

                  required

                  value={scheduleForm.run_hour}

                    onChange={(e) => handleHourChange(e.target.value)}

                  />

                </label>

              <label>

                Minuto

                <input

                  type="number"

                  min="0"

                  max="59"

                  required

                  value={scheduleForm.run_minute}

                  onChange={(e) => handleMinuteChange(e.target.value)}

                />

              </label>

              <label className="check-row">

                <input

                  type="checkbox"

                  checked={scheduleForm.enabled}

                  onChange={(e) => handleEnabledChange(e.target.checked)}

                />

                Busca diária ativada

              </label>
              </div>

              <div className="form-actions">

                <button

                  className="button button-primary"

                  type="submit"

                  disabled={scheduleLoading}

                >

                  {scheduleLoading ? 'Configurando…' : 'Configurar agendamento'}

                </button>

              </div>

            </form>

          </>
        ) : (

          <form className="stack" onSubmit={configureSchedule}>

            <div className="form-grid">

              <label>

                Fuso horário

                <input

                  required

                  value={scheduleForm.timezone}

                  onChange={(e) => handleTzChange(e.target.value)}

                />

              </label>

              <label>

                Hora

                <input

                  type="number"

                  min="0"

                  max="23"

                  required

                  value={scheduleForm.run_hour}

                  onChange={(e) => handleHourChange(e.target.value)}

                />

              </label>

              <label>

                Minuto

                <input

                  type="number"

                  min="0"

                  max="59"

                  required

                  value={scheduleForm.run_minute}

                  onChange={(e) => handleMinuteChange(e.target.value)}

                />

              </label>

              <label className="check-row">

                <input

                  type="checkbox"

                  checked={scheduleForm.enabled}

                  onChange={(e) => handleEnabledChange(e.target.checked)}

                />

                Busca diária ativada

              </label>

              </div>

              <div className="form-actions">

                <button

                  className="button button-primary"

                  type="submit"

                  disabled={scheduleLoading}

                >

                  {scheduleLoading ? 'Configurando…' : 'Configurar agendamento'}

                </button>

              </div>

            </form>


        )}

      </section>

    </>

  );

}