import { useEffect, useMemo, useRef, useState, type ChangeEvent, type KeyboardEvent } from 'react';
import { useLayoutEffect } from 'react';
import { gsap } from 'gsap';

import { AnimatePresence, motion } from 'motion/react';

import { BrowserRouter, Link, NavLink, Navigate, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom';

import { AuthPage, AuthProvider, useAuth } from './auth';

import { ActivitiesPage, ApplicationDetailPage, ApplicationsPage, CriteriaPage, DashboardPage, DraftsPage, JobsPage, ProfilePage, VacancyDetailPage } from './pages';

import { DocumentCenterPage } from './DocumentCenterPage';
import { CurriculumBuilderPage } from './CurriculumBuilderPage';
import { AssistantPage } from './AssistantPage';
import { IntelligentSearchPage } from './IntelligentSearchPage';
import { PreferencesPage } from './PreferencesPage';
import { AgentCenterPage } from './AgentCenterPage';
import {
  NotificationCenterPage,
  NotificationDevicesPage,
  NotificationPreferencesPage,
} from './notification-pages';

import { usePrefersReducedMotion } from './ui';
import { endpoints } from './api';



const navItems = [

  { to: '/', label: 'Visão geral', icon: '◉', end: true },

  { to: '/perfil', label: 'Perfil profissional', icon: '◌' },

  { to: '/assistente', label: 'Assistente', icon: '✦' },

  { to: '/agent-center', label: 'Agent Center', icon: '◎' },

  { to: '/preferencias', label: 'Preferências', icon: '◈' },

  { to: '/criterios', label: 'Critérios de busca', icon: '⌕' },

  { to: '/vagas', label: 'Vagas', icon: '▤' },

  { to: '/rascunhos', label: 'Rascunhos', icon: '▧' },

  { to: '/candidaturas', label: 'Candidaturas', icon: '↗' },

  { to: '/documentos', label: 'Documentos', icon: '📄' },
  { to: '/curriculo', label: 'Criar currículo', icon: '✍' },

  { to: '/atividades', label: 'Atividades', icon: '⌁' },
  { to: '/busca-inteligente', label: 'Busca inteligente', icon: '🔍' },
  { to: '/notificacoes', label: 'Notificações', icon: '🔔' },

];



function Protected() {

  const { user, ready } = useAuth();

  if (!ready) return <main className="boot-screen"><span className="spinner" aria-hidden="true"/><p>Preparando seu espaço…</p></main>;

  return user ? <Outlet/> : <Navigate to="/login" replace/>;

}



function CommandPalette({ open, close }: { open: boolean; close: () => void }) {

  const [query, setQuery] = useState('');

  const input = useRef<HTMLInputElement>(null);

  const previousFocus = useRef<HTMLElement | null>(null);

  const navigate = useNavigate();

  const matches = useMemo(() => navItems.filter((item) => item.label.toLocaleLowerCase('pt-BR').includes(query.toLocaleLowerCase('pt-BR'))), [query]);

  useEffect(() => {

    if (open) {

      previousFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;

      setQuery(''); window.setTimeout(() => input.current?.focus(), 0);

    } else if (previousFocus.current?.isConnected) previousFocus.current.focus();

  }, [open]);

  function choose(path: string) { navigate(path); close(); }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {

    if (event.key === 'Escape') { event.preventDefault(); close(); }

    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {

      event.preventDefault();

      const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('.command-option'));

      if (!buttons.length) return;

      const current = buttons.indexOf(document.activeElement as HTMLButtonElement);

      const offset = event.key === 'ArrowDown' ? 1 : -1;

      const next = current < 0 ? (offset > 0 ? 0 : buttons.length - 1) : (current + offset + buttons.length) % buttons.length;

      buttons[next]?.focus();

    }

    if (event.key === 'Tab') {

      const focusable = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('input,button'));

      if (focusable.length === 1) { event.preventDefault(); focusable[0].focus(); return; }

      if (focusable.length < 1) return;

      const first = focusable[0]; const last = focusable[focusable.length - 1];

      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }

      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }

    }

  }

  if (!open) return null;

  return <div className="palette-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) close(); }}>

    <section className="command-palette panel" role="dialog" aria-modal="true" aria-labelledby="palette-title" onKeyDown={onKeyDown}>

      <h2 id="palette-title" className="visually-hidden">Paleta de comandos</h2>

      <label className="palette-search"><span aria-hidden="true">⌕</span><input ref={input} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Para onde vamos?" aria-label="Buscar tela"/><kbd>ESC</kbd></label>

      <p className="eyebrow palette-caption">NAVEGAR PARA</p>

      <div className="command-options">{matches.map((item) => <button className="command-option" key={item.to} onClick={() => choose(item.to)}><span>{item.icon}</span>{item.label}<kbd>↵</kbd></button>)}{!matches.length && <p className="muted palette-empty">Nenhuma tela encontrada.</p>}</div>

      <footer><span>Use ↑ ↓ para navegar</span><span>Ctrl K para abrir</span></footer>

    </section>

  </div>;

}



function LoginArrivalTransition() {
  const { loginTransition, finishLoginTransition } = useAuth();
  const location = useLocation();
  const [globeHandedOff, setGlobeHandedOff] = useState(false);
  const [handoffRect, setHandoffRect] = useState<{ left: number; top: number; width: number; height: number } | null>(null);
  const layerRef = useRef<HTMLDivElement>(null);
  const globeRef = useRef<HTMLDivElement>(null);
  const phraseRef = useRef<HTMLParagraphElement>(null);

  useLayoutEffect(() => {
    if (!loginTransition) return;
    const root = document.documentElement;
    root.dataset.loginArrival = 'true';
    const layer = layerRef.current;
    const globe = globeRef.current;
    const phrase = phraseRef.current;
    if (!layer || !globe || !phrase) {
      delete root.dataset.loginArrival;
      finishLoginTransition();
      return;
    }

    const origin = loginTransition.origin;
    const phraseWords = phrase.querySelectorAll('span');
    const phraseStart = 0.92;
    const phraseExitStart = 3.02;
    const routeDuration = 3.62;
    const centerAt = 0.39;
    const firstLegDuration = routeDuration * centerAt;
    const secondLegDuration = routeDuration * (1 - centerAt);
    const overlayFadeStart = routeDuration;
    const sceneSize = Math.min(origin.width, origin.height);
    const originX = origin.left + (origin.width - sceneSize) / 2;
    const originY = origin.top + (origin.height - sceneSize) / 2;
    const centerScale = Math.min(
      (window.innerWidth * 0.9) / sceneSize,
      (window.innerHeight * 0.62) / sceneSize,
      1.9,
    );
    const centerWidth = sceneSize * centerScale;
    const centerHeight = sceneSize * centerScale;
    const centerX = (window.innerWidth - centerWidth) / 2;
    const centerY = Math.max(0, Math.min(window.innerHeight - centerHeight, window.innerHeight * 0.36 - centerHeight / 2));
    const target = document.querySelector<HTMLElement>('.readiness .dashboard-globe')?.getBoundingClientRect();
    const points = {
      start: { x: originX, y: originY, scale: 1 },
      center: { x: centerX, y: centerY, scale: centerScale },
      end: {
        x: target ? target.left : 32,
        y: target ? target.top : window.innerHeight * 0.34,
        scale: target ? target.width / sceneSize : 0.22,
      },
    };
    const mix = (from: number, to: number, amount: number) => from + (to - from) * amount;
    const centerVelocity = { x: 0, y: Math.max(70, Math.min(140, (points.end.y - points.start.y) / routeDuration)), scale: 0 };
    const controls = {
      first: {
        start: points.start,
        control1: {
          x: mix(points.start.x, points.center.x, 0.72),
          y: mix(points.start.y, points.center.y, 0.72),
          scale: mix(points.start.scale, points.center.scale, 0.72),
        },
        control2: {
          x: points.center.x - centerVelocity.x * firstLegDuration / 3,
          y: points.center.y - centerVelocity.y * firstLegDuration / 3,
          scale: points.center.scale - centerVelocity.scale * firstLegDuration / 3,
        },
        end: points.center,
      },
      second: {
        start: points.center,
        control1: {
          x: points.center.x + centerVelocity.x * secondLegDuration / 3,
          y: points.center.y + centerVelocity.y * secondLegDuration / 3,
          scale: points.center.scale + centerVelocity.scale * secondLegDuration / 3,
        },
        control2: points.end,
        end: points.end,
      },
    };
    const readDestination = () => {
      const destination = document.querySelector<HTMLElement>('.readiness .dashboard-globe');
      if (!destination) return points.end;
      const rect = destination.getBoundingClientRect();
      return { x: rect.left, y: rect.top, scale: rect.width / sceneSize };
    };
    const progress = { value: 0 };
    const bezier = (a: number, b: number, c: number, d: number, t: number) => {
      const inverse = 1 - t;
      return inverse ** 3 * a + 3 * inverse ** 2 * t * b + 3 * inverse * t ** 2 * c + t ** 3 * d;
    };
    const placeGlobe = (value: number) => {
      const firstLeg = value <= centerAt;
      const path = firstLeg ? controls.first : controls.second;
      const amount = firstLeg ? value / centerAt : (value - centerAt) / (1 - centerAt);
      const liveEnd = firstLeg ? path.end : readDestination();
      const control2 = firstLeg ? path.control2 : liveEnd;
      const x = bezier(path.start.x, path.control1.x, control2.x, liveEnd.x, amount);
      const y = bezier(path.start.y, path.control1.y, control2.y, liveEnd.y, amount);
      const scale = bezier(path.start.scale, path.control1.scale, control2.scale, liveEnd.scale, amount);
      gsap.set(globe, {
        x: x - originX,
        y: y - originY,
        scaleX: scale,
        scaleY: scale,
      });
    };

    gsap.set(globe, { x: 0, y: 0, scaleX: 1, scaleY: 1, transformOrigin: 'top left', borderRadius: '50%' });
    const timeline = gsap.timeline({ onComplete: () => {
      const destination = document.querySelector<HTMLElement>('.readiness .dashboard-globe');
      if (!destination) { finishLoginTransition(); return; }
      const rect = destination.getBoundingClientRect();
      gsap.set(globe, { left: rect.left, top: rect.top, width: rect.width, height: rect.height, x: 0, y: 0, scaleX: 1, scaleY: 1, clearProps: 'transform' });
      gsap.set(layer, { clearProps: 'opacity,visibility' });
      setGlobeHandedOff(true);
      document.documentElement.dataset.loginGlobeHandoff = 'true';
      setHandoffRect({ left: rect.left, top: rect.top, width: rect.width, height: rect.height });
      finishLoginTransition();
    } });
    timeline
      .to(progress, { value: 1, duration: routeDuration, ease: 'none', onUpdate: () => placeGlobe(progress.value) }, 0)
      .fromTo(phraseWords, { autoAlpha: 0, y: 14 }, {
        autoAlpha: 1, y: 0, duration: 0.28, stagger: 0.018, ease: 'power2.out',
      }, phraseStart)
      .to(phrase, { autoAlpha: 0, y: -10, duration: 0.22, ease: 'power1.in' }, phraseExitStart)
      .to(layer, { autoAlpha: 0, duration: 0.38, ease: 'power1.out' }, overlayFadeStart);
    return () => {
      timeline.kill();
      delete root.dataset.loginArrival;
    };
  }, [loginTransition, finishLoginTransition]);

  useLayoutEffect(() => {
    if (loginTransition || !globeHandedOff) return;
    const syncPosition = () => {
      const target = document.querySelector<HTMLElement>('.readiness .dashboard-globe');
      if (!target) return;
      const rect = target.getBoundingClientRect();
      setHandoffRect({ left: rect.left, top: rect.top, width: rect.width, height: rect.height });
    };
    window.addEventListener('resize', syncPosition);
    window.addEventListener('scroll', syncPosition, true);
    return () => {
      window.removeEventListener('resize', syncPosition);
      window.removeEventListener('scroll', syncPosition, true);
    };
  }, [loginTransition, globeHandedOff]);

  useLayoutEffect(() => {
    if (location.pathname === '/' || !globeHandedOff) return;
    setGlobeHandedOff(false);
    delete document.documentElement.dataset.loginGlobeHandoff;
    setHandoffRect(null);
  }, [location.pathname, globeHandedOff]);

  if (!loginTransition && !handoffRect) return null;
  const origin = loginTransition?.origin;
  const sceneSize = origin ? Math.min(origin.width, origin.height) : handoffRect?.width ?? 0;
  const left = origin ? origin.left + (origin.width - sceneSize) / 2 : handoffRect?.left ?? 0;
  const top = origin ? origin.top + (origin.height - sceneSize) / 2 : handoffRect?.top ?? 0;
  return <div className={`login-arrival${!loginTransition ? ' login-arrival-handoff' : ''}`} ref={layerRef} aria-live="polite">
    <div className="login-arrival-globe" ref={globeRef} style={{ width: sceneSize, height: sceneSize, left, top }}>
      <iframe
        className="login-arrival-frame"
        src="/assets/globo-3d-login.html"
        title=""
        sandbox="allow-scripts"
        tabIndex={-1}
      />
    </div>
    {loginTransition && <div className="login-arrival-copy">
      <p className="login-arrival-title" ref={phraseRef} aria-label={loginTransition.phrase}>{loginTransition.phrase.split(/\s+/).map((word, index) => <span key={index} aria-hidden="true">{word}</span>)}</p>
    </div>}
  </div>;
}

function Shell() {

  const { user, signOut } = useAuth();

  const [paletteOpen, setPaletteOpen] = useState(false);

  const [light, setLight] = useState(false);

  const [mobileNav, setMobileNav] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);

  const [avatarPhoto, setAvatarPhoto] = useState<string | null>(null);

  const [avatarFeedback, setAvatarFeedback] = useState('');

  const avatarInput = useRef<HTMLInputElement>(null);

  const location = useLocation();

  const reduceMotion = usePrefersReducedMotion();

  const avatarStorageKey = user ? `nexus-career-copilot:avatar:${user.id}` : null;



  useEffect(() => {

    try {

      setAvatarPhoto(avatarStorageKey ? window.localStorage.getItem(avatarStorageKey) : null);

    } catch {

      setAvatarPhoto(null);

    }

    setAvatarFeedback('');

  }, [avatarStorageKey]);



  async function updateAvatar(event: ChangeEvent<HTMLInputElement>) {

    const file = event.currentTarget.files?.[0];

    event.currentTarget.value = '';

    if (!file) return;

    if (!file.type.startsWith('image/')) {

      setAvatarFeedback('Escolha um arquivo de imagem.');

      return;

    }

    if (file.size > 8 * 1024 * 1024) {

      setAvatarFeedback('A imagem precisa ter até 8 MB.');

      return;

    }

    try {

      const bitmap = await createImageBitmap(file);

      const canvas = document.createElement('canvas');

      canvas.width = 256;

      canvas.height = 256;

      const context = canvas.getContext('2d');

      if (!context) throw new Error('Canvas indisponível');

      const cropSize = Math.min(bitmap.width, bitmap.height);

      context.drawImage(bitmap, (bitmap.width - cropSize) / 2, (bitmap.height - cropSize) / 2, cropSize, cropSize, 0, 0, 256, 256);

      bitmap.close();

      const photo = canvas.toDataURL('image/jpeg', 0.84);

      if (!avatarStorageKey) return;

      window.localStorage.setItem(avatarStorageKey, photo);

      setAvatarPhoto(photo);

      setAvatarFeedback('Foto de perfil atualizada.');

    } catch {

      setAvatarFeedback('Não foi possível carregar essa imagem. Tente outro arquivo.');

    }

  }



  useEffect(() => {

    document.documentElement.dataset.theme = light ? 'light' : 'dark';

  }, [light]);

  useEffect(() => {

    const onKey = (event: globalThis.KeyboardEvent) => {

      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); setPaletteOpen((value) => !value); }

      if (event.key === 'Escape') setMobileNav(false);

    };

    window.addEventListener('keydown', onKey);

    return () => window.removeEventListener('keydown', onKey);

  }, []);

  useEffect(() => setMobileNav(false), [location.pathname]);
  useEffect(() => {
    endpoints.unreadCount().then((data) => setUnreadCount(data.unread_count)).catch(() => setUnreadCount(0));
  }, []);



  return <div className="app-frame">

    <a className="skip-link" href="#main-content">Pular para o conteúdo</a>

    <button className="mobile-menu button button-quiet" aria-expanded={mobileNav} aria-controls="side-navigation" onClick={() => setMobileNav((value) => !value)}>{mobileNav ? 'Fechar menu' : 'Menu'}</button>

    <aside id="side-navigation" className={`sidebar ${mobileNav ? 'sidebar-open' : ''}`}>

      <Link to="/" className="brand brand-image"><img src="/assets/nexus-brand-title.png" alt="Nexus Career Copilot" /></Link>

      <div className="nav-caption">ESPAÇO DE TRABALHO</div>

      <nav aria-label="Navegação principal" className="side-links">{navItems.map((item) => <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}><span aria-hidden="true">{item.icon}</span>{item.label}{item.to === '/atividades' && <i className="nav-live" aria-label="Atualizações periódicas"/>}</NavLink>)}</nav>

      <div className="sidebar-bottom"><div className="session-card"><label className="avatar-upload" title="Adicionar ou alterar foto de perfil">

        <input ref={avatarInput} className="visually-hidden" type="file" accept="image/*" aria-label="Escolher foto de perfil" onChange={(event) => void updateAvatar(event)} />

        {avatarPhoto ? <img className="avatar-photo" src={avatarPhoto} alt="" /> : <span className="avatar-initial">{user?.email.slice(0, 1).toUpperCase() ?? 'U'}</span>}

      </label><div className="session-info"><div className="session-details"><strong title={user?.email}>{user?.email ?? 'Conta'}</strong><span>Sessão protegida</span></div>{avatarFeedback && <span className="avatar-feedback" role="status">{avatarFeedback}</span>}</div></div><button className="nav-link theme-toggle" onClick={() => setLight((value) => !value)}><span aria-hidden="true">{light ? '☾' : '☼'}</span>Usar tema {light ? 'escuro' : 'claro'}</button><button className="nav-link logout-link" onClick={() => void signOut()}><span aria-hidden="true">↪</span>Sair da conta</button></div>

    </aside>

    {mobileNav && <button className="mobile-scrim" aria-label="Fechar menu" onClick={() => setMobileNav(false)}/>}

    <main id="main-content" className="main-area"><header className="topbar"><div><span className="topbar-path">Nexus <span>/</span> {navItems.find((item) => item.to === location.pathname)?.label ?? (location.pathname.startsWith('/vagas/') ? 'Detalhe da vaga' : location.pathname.startsWith('/candidaturas/') ? 'Detalhe da candidatura' : 'Espaço de trabalho')}</span></div><div className="topbar-right"><span className="status-indicator"><i/> API · MESMA ORIGEM</span>{unreadCount > 0 && <span className="unread-badge">{unreadCount}</span>}<button className="palette-trigger" onClick={() => setPaletteOpen(true)} aria-label="Abrir paleta de comandos"><span>⌕</span>Ir para… <kbd>Ctrl K</kbd></button></div></header>

      <div className="content-wrap"><AnimatePresence mode="wait" initial={false}><motion.div key={location.pathname} className="route-content" initial={reduceMotion ? false : { opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={reduceMotion ? undefined : { opacity: 0, y: -5 }} transition={{ duration: reduceMotion ? 0 : 0.22 }}><Outlet/></motion.div></AnimatePresence><footer className="app-footer"><span>Nexus Career Copilot · Inteligência que impulsiona sua carreira.</span><span>Dados servidos pela API da sua conta</span></footer></div>

    </main>

    <CommandPalette open={paletteOpen} close={() => setPaletteOpen(false)}/>

  </div>;

}



function AppRoutes() {

  return <BrowserRouter><AuthProvider><><Routes>

    <Route path="/login" element={<AuthPage/>}/>
    <Route path="/confirmar-email" element={<AuthPage/>}/>
    <Route path="/esqueci-minha-senha" element={<AuthPage/>}/>
    <Route path="/nova-senha" element={<AuthPage/>}/>


    <Route element={<Protected/>}><Route element={<Shell/>}>

      <Route index element={<DashboardPage/>}/><Route path="perfil" element={<ProfilePage/>}/><Route path="assistente" element={<AssistantPage/>}/><Route path="agent-center" element={<AgentCenterPage/>}/><Route path="preferencias" element={<PreferencesPage/>}/><Route path="criterios" element={<CriteriaPage/>}/><Route path="vagas" element={<JobsPage/>}/><Route path="vagas/:id" element={<VacancyDetailPage/>}/><Route path="rascunhos" element={<DraftsPage/>}/><Route path="candidaturas" element={<ApplicationsPage/>}/><Route path="candidaturas/:id" element={<ApplicationDetailPage/>}/><Route path="documentos" element={<DocumentCenterPage/>}/><Route path="curriculo" element={<CurriculumBuilderPage/>}/><Route path="atividades" element={<ActivitiesPage/>}/><Route path="busca-inteligente" element={<IntelligentSearchPage/>}/><Route path="notificacoes" element={<NotificationCenterPage/>} /><Route path="notificacoes/preferencias" element={<NotificationPreferencesPage/>} /><Route path="notificacoes/dispositivos" element={<NotificationDevicesPage/>} />

    </Route></Route>

    <Route path="*" element={<Navigate to="/" replace/>}/>

  </Routes><LoginArrivalTransition/></></AuthProvider></BrowserRouter>;

}



export default AppRoutes;



