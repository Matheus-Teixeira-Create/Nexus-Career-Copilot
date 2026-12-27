// ============================================================================
// NOTIFICAÇÕES - Páginas
// ============================================================================

import { useCallback, useEffect, useState } from 'react';

import { endpoints } from './api';
import { useAuth } from './auth';
import {
  Notification as AppNotification,
  NOTIFICATION_CATEGORY_LABELS,
  type NotificationCategory,
  type PushSubscription,
} from './domain';
import { PageHeader } from './pages';
import { PageState } from './ui';

const NOTIFICATION_LIMIT = 20;

const CATEGORIES: ReadonlyArray<'all' | NotificationCategory> = [
  'all',
  'jobs',
  'applications',
  'interviews',
  'agent',
  'automations',
  'system',
];

export function NotificationCenterPage() {
  const { user } = useAuth();

  const [notifications, setNotifications] = useState<AppNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<NotificationCategory | 'all'>('all');
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);

  const load = useCallback(
    async (nextOffset: number, append = false) => {
      if (!user) return;
      try {
        setLoading(true);
        const query = filter === 'all' ? '' : '&category=' + filter;
        const data = await endpoints.notifications(
          'offset=' + nextOffset + '&limit=' + NOTIFICATION_LIMIT + query,
        );
        setNotifications((prev) => (append ? [...prev, ...data.items] : data.items));
        setTotal(data.total);
        if (!append) setOffset(nextOffset);
        setError(null);
      } catch {
        setError('Não foi possível carregar as notificações.');
      } finally {
        setLoading(false);
      }
    },
    [user, filter],
  );

  useEffect(() => {
    load(0);
  }, [load]);

  const markRead = async (id: string) => {
    const previousNotifications = notifications;
    const previousUnreadCount = unreadCount;
    setNotifications((items) =>
      items.map((n) => (n.id === id ? { ...n, is_read: true } : n)),
    );
    setUnreadCount((prev) => Math.max(0, prev - 1));
    setError(null);
    try {
      await endpoints.markNotificationRead(id);
    } catch {
      setNotifications(previousNotifications);
      setUnreadCount(previousUnreadCount);
      setError('Não foi possível marcar como lida. Tente novamente.');
    }
  };

  const markAllRead = async () => {
    const previousNotifications = notifications;
    const previousUnreadCount = unreadCount;
    setNotifications((items) => items.map((n) => ({ ...n, is_read: true })));
    setUnreadCount(0);
    setError(null);
    try {
      await endpoints.markAllNotificationsRead();
    } catch {
      setNotifications(previousNotifications);
      setUnreadCount(previousUnreadCount);
      setError('Não foi possível marcar todas como lidas. Tente novamente.');
    }
  };

  if (loading) return (
    <>
      <PageHeader eyebrow="NOTIFICAÇÕES" title="Central de notificações" description="Acompanhe seus avisos e alertas." />
      <section className="readiness readiness-loading panel">
        <div className="readiness-copy">
          <p className="eyebrow">CARREGANDO</p>
          <h2>Buscando notificações…</h2>
        </div>
      </section>
    </>
  );
  if (error) return (
    <>
      <PageHeader eyebrow="NOTIFICAÇÕES" title="Central de notificações" description="Acompanhe seus avisos e alertas." />
      <PageState kind="error" message={error} action={<button onClick={() => load(offset, false)}>Tentar novamente</button>}/>
    </>
  );

  const canLoadMore = offset + NOTIFICATION_LIMIT < total;

  return (
    <>
      <PageHeader eyebrow="NOTIFICAÇÕES" title="Central de notificações" description="Acompanhe seus avisos e alertas." />
      <button className="button" onClick={markAllRead} disabled={unreadCount === 0}>
        Marcar todas como lidas ({unreadCount})
      </button>

      <section className="panel">
        <div className="filter-chips">
          {CATEGORIES.map((cat) => {
            const label = cat === 'all' ? 'Todas' : NOTIFICATION_CATEGORY_LABELS[cat];
            return (
              <button
                key={cat}
                className={'filter-chip' + (filter === cat ? ' active' : '')}
                onClick={() => setFilter(cat === 'all' ? 'all' : cat)}
              >
                {label}
              </button>
            );
          })}
        </div>

        <p className="muted">
          Exibindo {offset + 1} a {Math.min(offset + notifications.length, total)} de {total}
        </p>
        {canLoadMore && (
          <button className="button button-quiet" onClick={() => load(offset + NOTIFICATION_LIMIT, true)}>
            Carregar mais
          </button>
        )}

        {notifications.length === 0 ? (
          <PageState kind="empty" message="Não há notificações para exibir." />
        ) : (
          <ul className="notification-list">
            {notifications.map((n) => (
              <li key={n.id} className={'notification-item' + (n.is_read ? '' : ' unread')}>
                <div className="notification-content">
                  <span className="category-badge">{NOTIFICATION_CATEGORY_LABELS[n.category]}</span>
                  <div>
                    <h3>{n.title}</h3>
                    <p>{n.message}</p>
                  </div>
                  <span className="time">{new Date(n.created_at).toLocaleDateString('pt-BR')}</span>
                </div>
                {!n.is_read && (
                  <button className="mark-read" onClick={() => markRead(n.id)}>
                    Marcar como lida
                  </button>
                )}
                {n.link && <a href={n.link} className="notification-link">Ver detalhes seta</a>}
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

export function NotificationPreferencesPage() {
  const { user } = useAuth();

  const [preferences, setPreferences] = useState<Record<NotificationCategory, boolean>>({
    jobs: true,
    applications: true,
    interviews: true,
    agent: true,
    automations: true,
    system: true,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!user) return;
    try {
      setLoading(true);
      const data = await endpoints.notificationPreferences();
      setPreferences(data.preferences);
      setError(null);
    } catch {
      setError('Não foi possível carregar as preferências.');
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    load();
  }, [load]);

  const toggle = async (category: NotificationCategory) => {
    const next = !preferences[category];
    try {
      await endpoints.updateNotificationPreference(category, next);
      setPreferences((prev) => ({ ...prev, [category]: next }));
      setError(null);
    } catch {
      setError('Não foi possível atualizar a preferência.');
    }
  };

  if (loading) return (
    <>
      <PageHeader
        eyebrow="PREFERÊNCIAS"
        title="Preferências de notificação"
        description="Escolha quais categorias deseja receber."
      />
      <section className="readiness readiness-loading panel">
        <div className="readiness-copy">
          <p className="eyebrow">CARREGANDO</p>
          <h2>Ajustando suas preferências…</h2>
        </div>
      </section>
    </>
  );
  if (error) return (
    <>
      <PageHeader
        eyebrow="PREFERÊNCIAS"
        title="Preferências de notificação"
        description="Escolha quais categorias deseja receber."
      />
      <PageState kind="error" message={error} action={<button onClick={load}>Tentar novamente</button>}/>
    </>
  );

  return (
    <>
      <PageHeader
        eyebrow="PREFERÊNCIAS"
        title="Preferências de notificação"
        description="Escolha quais categorias de notificação deseja receber."
      />
      <section className="panel">
        <p className="muted">Ative ou desative cada categoria de notificação individualmente.</p>
        <div className="preference-list">
          {CATEGORIES.filter((cat) => cat !== 'all').map((cat) => (
            <div key={cat} className="preference-item">
              <label className="preference-label">
                <span>{NOTIFICATION_CATEGORY_LABELS[cat]}</span>
                <input
                  type="checkbox"
                  checked={preferences[cat] ?? true}
                  onChange={() => toggle(cat)}
                />
              </label>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}

export function NotificationDevicesPage() {
  const { user } = useAuth();

  const [devices, setDevices] = useState<PushSubscription[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!user) return;
    try {
      setLoading(true);
      const subs = await endpoints.pushSubscriptions();
      setDevices(subs);
      setError(null);
    } catch {
      setError('Não foi possível carregar os dispositivos.');
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    load();
  }, [load]);

  const remove = async (id: string) => {
    await endpoints.removePushSubscription(id);
    setDevices((devices) => devices.filter((d) => d.id !== id));
    setError(null);
  };

  const deactivate = async (id: string) => {
    await endpoints.deactivatePushSubscription(id);
    setDevices((devices) =>
      devices.map((d) => (d.id === id ? { ...d, is_active: false } : d)),
    );
    setError(null);
  };

  if (loading) return (
    <>
      <PageHeader
        eyebrow="DISPOSITIVOS"
        title="Dispositivos autorizados"
        description="Gerencie seus dispositivos de notificação push."
      />
      <section className="readiness readiness-loading panel">
        <div className="readiness-copy">
          <p className="eyebrow">CARREGANDO</p>
          <h2>Buscando dispositivos…</h2>
        </div>
      </section>
    </>
  );
  if (error) return (
    <>
      <PageHeader
        eyebrow="DISPOSITIVOS"
        title="Dispositivos autorizados"
        description="Gerencie seus dispositivos de notificação push."
      />
      <PageState kind="error" message={error} action={<button onClick={load}>Tentar novamente</button>}/>
    </>
  );

  return (
    <>
      <PageHeader
        eyebrow="DISPOSITIVOS"
        title="Dispositivos autorizados"
        description="Gerencie seus dispositivos de notificação push."
      />
      <section className="panel">
        <p className="muted">
          Os dispositivos abaixo estão autorizados a receber notificações push do Nexus.
        </p>
        {devices.length === 0 ? (
          <PageState kind="empty" message="Não há dispositivos autorizados para notificações push." />
        ) : (
          <ul className="device-list">
            {devices.map((d) => (
              <li key={d.id} className="device-item">
                <div className="device-info">
                  <strong>{d.device_name ?? 'Dispositivo sem nome'}</strong>
                  <span className="device-status" title={d.is_active ? 'Ativo' : 'Inativo'}>
                    {d.is_active ? '● Ativo' : '○ Inativo'}
                  </span>
                </div>
                <div className="device-actions">
                  {!d.is_active && (
                    <button className="button button-quiet" onClick={() => deactivate(d.id)}>
                      Reativar
                    </button>
                  )}
                  <button className="button button-quiet" onClick={() => remove(d.id)}>
                    Remover
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
