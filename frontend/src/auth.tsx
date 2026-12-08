import { createContext, useContext, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, endpoints, setUnauthorizedHandler } from './api';
import type { User } from './domain';
import { PlanetCanvas } from './PlanetCanvas';

type AuthValue = { user: User | null; ready: boolean; signIn: (user: User) => void; signOut: () => Promise<void> };
const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const navigate = useNavigate();
  const navigateRef = useRef(navigate);
  navigateRef.current = navigate;

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      navigateRef.current('/login', { replace: true });
    });
    endpoints.user().then(setUser).catch((error: unknown) => {
      if (!(error instanceof ApiError && error.status === 401)) setUser(null);
    }).finally(() => setReady(true));
    return () => setUnauthorizedHandler(undefined);
  }, []);

  const value = useMemo<AuthValue>(() => ({
    user,
    ready,
    signIn: (nextUser) => { setUser(nextUser); navigate('/', { replace: true }); },
    signOut: async () => {
      try { await endpoints.logout(); } finally { setUser(null); navigate('/login', { replace: true }); }
    },
  }), [user, ready, navigate]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('AuthProvider ausente');
  return value;
}

export function AuthPage() {
  const { signIn } = useAuth();
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(''); setNotice(''); setBusy(true);
    try {
      if (mode === 'register') {
        const result = await endpoints.register(email, password);
        setNotice(result.message || 'Solicitação processada. Entre com sua conta.');
        setMode('login'); setPassword('');
      } else {
        signIn(await endpoints.login(email, password));
      }
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível concluir. Tente novamente.');
    } finally { setBusy(false); }
  }

  return <main className="auth-screen">
    <div className="auth-art">
      <div className="planet-scene"><PlanetCanvas /></div>
      <div className="auth-brand"><span>LINKEDIN AI AGENTE</span><small>CAREER INTELLIGENCE · 01</small></div>
    </div>
    <section className="auth-card panel">
      <p className="eyebrow">PAINEL DE CARREIRA</p>
      <h1>{mode === 'login' ? 'Seu próximo passo começa aqui.' : 'Crie seu espaço de trabalho.'}</h1>
      <p className="muted">Acompanhe seu perfil, suas vagas e cada etapa da candidatura.</p>
      <form onSubmit={submit} className="stack">
        <label>E-mail<input autoComplete="email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
        <label>Senha<input autoComplete={mode === 'login' ? 'current-password' : 'new-password'} type="password" minLength={mode === 'register' ? 12 : 1} required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
        {mode === 'register' && <p className="field-help">Use pelo menos 12 caracteres.</p>}
        {notice && <p className="notice" role="status">{notice}</p>}
        {error && <p className="error" role="alert">{error}</p>}
        <button className="button button-primary" disabled={busy}>{busy ? 'Aguarde…' : mode === 'login' ? 'Entrar' : 'Solicitar cadastro'}</button>
      </form>
      <button className="text-button" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError(''); setNotice(''); }}>
        {mode === 'login' ? 'Ainda não tem conta? Solicite cadastro' : 'Já tem conta? Voltar ao login'}
      </button>
      <p className="tiny muted">Sessões protegidas por cookies seguros e validação CSRF.</p>
    </section>
  </main>;
}
