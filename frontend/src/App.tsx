import { useEffect, useMemo, useRef, useState, type ChangeEvent, type KeyboardEvent } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { BrowserRouter, Link, NavLink, Navigate, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { AuthPage, AuthProvider, useAuth, VerifyEmailPage } from './auth';
import { ActivitiesPage, ApplicationDetailPage, ApplicationsPage, CriteriaPage, DashboardPage, DraftsPage, JobsPage, ProfilePage, VacancyDetailPage } from './pages';
import { usePrefersReducedMotion } from './ui';

const navItems = [
  { to: '/', label: 'Visão geral', icon: '◉', end: true },
  { to: '/perfil', label: 'Perfil profissional', icon: '◌' },
  { to: '/criterios', label: 'Critérios de busca', icon: '⌕' },
  { to: '/vagas', label: 'Vagas', icon: '▤' },
  { to: '/rascunhos', label: 'Rascunhos', icon: '▧' },
  { to: '/candidaturas', label: 'Candidaturas', icon: '↗' },
  { to: '/atividades', label: 'Atividades', icon: '⌁' },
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

function Shell() {
  const { user, signOut } = useAuth();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [light, setLight] = useState(false);
  const [mobileNav, setMobileNav] = useState(false);
  const [avatarPhoto, setAvatarPhoto] = useState<string | null>(null);
  const [avatarFeedback, setAvatarFeedback] = useState('');
  const avatarInput = useRef<HTMLInputElement>(null);
  const location = useLocation();
  const reduceMotion = usePrefersReducedMotion();
  const avatarStorageKey = user ? `linkedin-ai-agent:avatar:${user.id}` : null;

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

  return <div className="app-frame">
    <a className="skip-link" href="#main-content">Pular para o conteúdo</a>
    <button className="mobile-menu button button-quiet" aria-expanded={mobileNav} aria-controls="side-navigation" onClick={() => setMobileNav((value) => !value)}>{mobileNav ? 'Fechar menu' : 'Menu'}</button>
    <aside id="side-navigation" className={`sidebar ${mobileNav ? 'sidebar-open' : ''}`}>
      <Link to="/" className="brand"><span className="brand-symbol">◉</span><span>Nexus<small>CAREER COPILOT</small></span></Link>
      <div className="nav-caption">ESPAÇO DE TRABALHO</div>
      <nav aria-label="Navegação principal" className="side-links">{navItems.map((item) => <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}><span aria-hidden="true">{item.icon}</span>{item.label}{item.to === '/atividades' && <i className="nav-live" aria-label="Atualizações periódicas"/>}</NavLink>)}</nav>
      <div className="sidebar-bottom"><div className="session-card"><label className="avatar-upload" title="Adicionar ou alterar foto de perfil">
        <input ref={avatarInput} className="visually-hidden" type="file" accept="image/*" aria-label="Escolher foto de perfil" onChange={(event) => void updateAvatar(event)} />
        {avatarPhoto ? <img className="avatar-photo" src={avatarPhoto} alt="" /> : <span className="avatar-initial">{user?.email.slice(0, 1).toUpperCase() ?? 'U'}</span>}
      </label><div className="session-info"><div className="session-details"><strong title={user?.email}>{user?.email ?? 'Conta'}</strong><span>Sessão protegida</span></div>{avatarFeedback && <span className="avatar-feedback" role="status">{avatarFeedback}</span>}</div></div><button className="nav-link theme-toggle" onClick={() => setLight((value) => !value)}><span aria-hidden="true">{light ? '☾' : '☼'}</span>Usar tema {light ? 'escuro' : 'claro'}</button><button className="nav-link logout-link" onClick={() => void signOut()}><span aria-hidden="true">↪</span>Sair da conta</button></div>
    </aside>
    {mobileNav && <button className="mobile-scrim" aria-label="Fechar menu" onClick={() => setMobileNav(false)}/>}
    <main id="main-content" className="main-area"><header className="topbar"><div><span className="topbar-path">NEXUS <span>/</span> {navItems.find((item) => item.to === location.pathname)?.label ?? (location.pathname.startsWith('/vagas/') ? 'Detalhe da vaga' : location.pathname.startsWith('/candidaturas/') ? 'Detalhe da candidatura' : 'Workspace')}</span></div><div className="topbar-right"><span className="status-indicator"><i/> API · MESMA ORIGEM</span><button className="palette-trigger" onClick={() => setPaletteOpen(true)} aria-label="Abrir paleta de comandos"><span>⌕</span>Ir para… <kbd>Ctrl K</kbd></button></div></header>
      <div className="content-wrap"><AnimatePresence mode="wait" initial={false}><motion.div key={location.pathname} className="route-content" initial={reduceMotion ? false : { opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={reduceMotion ? undefined : { opacity: 0, y: -5 }} transition={{ duration: reduceMotion ? 0 : 0.22 }}><Outlet/></motion.div></AnimatePresence><footer className="app-footer"><span>NEXUS CAREER COPILOT · PAINEL DE CARREIRA</span><span>Dados servidos pela API da sua conta</span></footer></div>
    </main>
    <CommandPalette open={paletteOpen} close={() => setPaletteOpen(false)}/>
  </div>;
}

function AppRoutes() {
  return <BrowserRouter><AuthProvider><Routes>
    <Route path="/login" element={<AuthPage/>}/>
    <Route path="/verificar-email" element={<VerifyEmailPage/>}/>
    <Route element={<Protected/>}><Route element={<Shell/>}>
      <Route index element={<DashboardPage/>}/><Route path="perfil" element={<ProfilePage/>}/><Route path="criterios" element={<CriteriaPage/>}/><Route path="vagas" element={<JobsPage/>}/><Route path="vagas/:id" element={<VacancyDetailPage/>}/><Route path="rascunhos" element={<DraftsPage/>}/><Route path="candidaturas" element={<ApplicationsPage/>}/><Route path="candidaturas/:id" element={<ApplicationDetailPage/>}/><Route path="atividades" element={<ActivitiesPage/>}/>
    </Route></Route>
    <Route path="*" element={<Navigate to="/" replace/>}/>
  </Routes></AuthProvider></BrowserRouter>;
}

export default AppRoutes;
