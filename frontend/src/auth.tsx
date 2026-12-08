import { createContext, useContext, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, endpoints, setUnauthorizedHandler } from './api';
import type { User } from './domain';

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
      <svg className="planet-scene" viewBox="0 0 440 440" role="img" aria-label="Planeta verde com continentes em grade digital">
        <defs>
          <radialGradient id="planetSurface" cx="35%" cy="28%" r="76%"><stop offset="0" stopColor="#273c2a"/><stop offset=".62" stopColor="#111c14"/><stop offset="1" stopColor="#080d09"/></radialGradient>
          <linearGradient id="planetEdge" x1="0" y1="0" x2="1" y2="1"><stop stopColor="#c8ff9d"/><stop offset=".55" stopColor="#71c94c"/><stop offset="1" stopColor="#345d31"/></linearGradient>
          <pattern id="planetGrid" width="12" height="12" patternUnits="userSpaceOnUse"><path d="M12 0H0V12" fill="none" stroke="#b2ff8a" strokeOpacity=".22" strokeWidth=".65"/></pattern>
          <clipPath id="planetClip"><circle cx="220" cy="206" r="151"/></clipPath>
          <filter id="planetGlow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="15"/></filter>
        </defs>
        <circle className="planet-aura" cx="220" cy="206" r="175" fill="#a5f36b" opacity=".13" filter="url(#planetGlow)"/>
        <g className="planet-globe">
          <circle cx="220" cy="206" r="151" fill="url(#planetSurface)" stroke="url(#planetEdge)" strokeOpacity=".8" strokeWidth="1.5"/>
          <g clipPath="url(#planetClip)">
            <path d="M113 128l18-20 23 5 10 14 19 2 8 13-13 11-4 18-16 7-8 23-17 4-9-18-20-7-5-18-16-8 3-17 21-9z M192 213l19 4 14 17-5 19 15 20-8 29-16 17-7 31-16 8-9-24-15-18 6-25-13-20 5-24-12-14 7-17z M256 122l23-13 25 5 13 16 23 4 9 17-10 17-23 4-6 17-20 3-16 15-14-12 4-20-14-12 5-17-16-9z M291 236l18-9 22 7 7 17-14 14-23-3-13-12z" fill="#93df69" fillOpacity=".74"/>
            <rect x="65" y="51" width="310" height="310" fill="url(#planetGrid)"/>
            <path d="M220 55v302M69 206h302M114 99l212 214M326 99 114 313" stroke="#c8ff9d" strokeOpacity=".1" strokeWidth=".7"/>
            <g fill="#d7ffbe" opacity=".85"><rect x="136" y="132" width="3" height="3"/><rect x="157" y="161" width="3" height="3"/><rect x="208" y="243" width="3" height="3"/><rect x="286" y="144" width="3" height="3"/><rect x="306" y="257" width="3" height="3"/><rect x="171" y="282" width="3" height="3"/><rect x="251" y="183" width="3" height="3"/></g>
          </g>
          <ellipse cx="183" cy="137" rx="78" ry="43" fill="#d5ffbd" opacity=".045" transform="rotate(-31 183 137)"/>
        </g>
      </svg>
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
