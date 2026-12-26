// ============================================================================
// NOTIFICAÇÕES - Páginas
// ============================================================================

import { useEffect, useState, useCallback } from 'react';

import { endpoints } from './api';
import type { NotificationListResponse } from './api';
import { useAuth } from './auth';
import { Notification as AppNotification, NOTIFICATION_CATEGORY_LABELS, type NotificationCategory } from './domain';
import { PageState } from './ui';


export function NotificationCenterPage() {

  const { user } = useAuth();

  const [notifications, setNotifications] = useState<AppNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<NotificationCategory | 'all'>('all');
  

  const load = useCallback(async () => {
    if (!user) return;
    try {
      setLoading(true);
      const query = filter === 'all' ? '' : '&category=' + filter;
      const data = await endpoints.notifications('offset=' + offset + '&limit=20' + query);
      setNotifications(data.items);
      setUnreadCount(data.unread_count);
      setError(null);
    } catch {
      setError('Não foi possível carregar as notificações.');
    } finally {
      setLoading(false);
    }
  }, [user, filter, offset]);

  useEffect(() => { load(); }, [load]);

  const markRead = async (id: string) => {
    await endpoints.markNotificationRead(id);
    setNotifications(notifications.map((n) => n.id === id ? { ...n, is_read: true } : n));
    setUnreadCount((prev) => Math.max(0, prev - 1));
  };

  const markAllRead = async () => {
    await endpoints.markAllNotificationsRead();
    setNotifications(notifications.map((n) => ({ ...n, is_read: true })));
    setUnreadCount(0);
  };

  if (loading) return <><div eyebrow="NOTIFICAÇÕES" title="Central de notificações" description="Acompanhe seus avisos e alertas."/><section className="readiness readiness-loading panel"><div className="readiness-copy"><p className="eyebrow">CARREGANDO</p><h2>Buscando notificações…</h2></div></section></>;
  if (error) return <><div eyebrow="NOTIFICAÇÕES" title="Central de notificações" description="Acompanhe seus avisos e alertas."/><PageState kind="error" message={error} action={{ label: 'Tentar novamente', onClick: load }} /></>;

  return <>

    <div className="page-header"><p className="eyebrow">NOTIFICAÇÕES</p><h1>Central de notificações</h1><p className="muted page-description">Acompanhe seus avisos e alertas.</p></div>
      <button className="button" onClick={markAllRead} disabled={unreadCount === 0}>Marcar todas como lidas ({unreadCount})</button>
    

    <section className="panel">

      <div className="filter-chips">
        {['all', 'jobs', 'applications', 'interviews', 'agent', 'automations', 'system'].map((cat) => {
          const label = cat === 'all' ? 'Todas' : NOTIFICATION_CATEGORY_LABELS[cat as NotificationCategory];
          return (
            <button key={cat} className={'filter-chip' + (filter === cat ? ' active' : '')} onClick={() => setFilter(cat === 'all' ? 'all' : (cat as NotificationCategory))}>
              {label}
            </button>
          );
        })}
      </div>

      {notifications.length === 0 ? (
        <PageState kind="empty" title="Sem notificações" message="Não há notificações para exibir." />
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
              {!n.is_read && <button className="mark-read" onClick={() => markRead(n.id)}>Marcar como lida</button>}
              {n.link && <a href={n.link} className="notification-link">Ver detalhes seta</a>}
            </li>
          ))}
        </ul>
      )}

    </section>

  </>;

}


export function NotificationPreferencesPage() {

  const { user } = useAuth();

  const [preferences, setPreferences] = useState<Record<NotificationCategory, boolean>>({} as Record<NotificationCategory, boolean>);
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

  useEffect(() => { load(); }, [load]);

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

  if (loading) return <><div eyebrow="PREFERÊNCIAS" title="Preferências de notificação" description="Escolha quais categorias deseja receber."/><section className="readiness readiness-loading panel"><div className="readiness-copy"><p className="eyebrow">CARREGANDO</p><h2>Ajustando suas preferências…</h2></div></section></>;
  if (error) return <><div eyebrow="PREFERÊNCIAS" title="Preferências de notificação" description="Escolha quais categorias deseja receber."/><PageState kind="error" message={error} action={{ label: 'Tentar novamente', onClick: load }} /></>;

  const categories: NotificationCategory[] = ['jobs', 'applications', 'interviews', 'agent', 'automations', 'system'];

  return <>

    <div eyebrow="PREFERÊNCIAS" title="Preferências de notificação" description="Escolha quais categorias de notificação deseja receber." />

    <section className="panel">

      <p className="muted">Ative ou desative cada categoria de notificação individualmente.</p>

      <div className="preference-list">
        {categories.map((cat) => (
          <div key={cat} className="preference-item">
            <label className="preference-label">
              <span>{NOTIFICATION_CATEGORY_LABELS[cat]}</span>
              <input type="checkbox" checked={preferences[cat] ?? true} onChange={() => toggle(cat)} />
            </label>
          </div>
        ))}
      </div>

    </section>

  </>;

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

  useEffect(() => { load(); }, [load]);

  const remove = async (id: string) => {
    await endpoints.removePushSubscription(id);
    setDevices(devices.filter((d) => d.id !== id));
    setError(null);
  };

  const deactivate = async (id: string) => {
    await endpoints.deactivatePushSubscription(id);
    setDevices(devices.map((d) => d.id === id ? { ...d, is_active: false } : d));
    setError(null);
  };

  if (loading) return <><div eyebrow="DISPOSITIVOS" title="Dispositivos autorizados" description="Gerencie seus dispositivos de notificação push."/><section className="readiness readiness-loading panel"><div className="readiness-copy"><p className="eyebrow">CARREGANDO</p><h2>Buscando dispositivos…</h2></div></section></>;
  if (error) return <><div eyebrow="DISPOSITIVOS" title="Dispositivos autorizados" description="Gerencie seus dispositivos de notificação push."/><PageState kind="error" message={error} action={{ label: 'Tentar novamente', onClick: load }} /></>;

  return <>

    <div className="page-header"><p className="eyebrow">DISPOSITIVOS</p><h1>Dispositivos autorizados</h1><p className="muted page-description">Gerencie seus dispositivos de notificação push.</p></div>

    <section className="panel">

      <p className="muted">Os dispositivos abaixo estão autorizados a receber notificações push do Nexus.</p>

      {devices.length === 0 ? (
        <PageState kind="empty" title="Nenhum dispositivo" message="Não há dispositivos autorizados para notificações push." />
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
                {!d.is_active && <button className="button button-quiet" onClick={() => deactivate(d.id)}>Reativar</button>}
                <button className="button button-quiet" onClick={() => remove(d.id)}>Remover</button>
              </div>
            </li>
          ))}
        </ul>
      )}

    </section>

  </>;

}