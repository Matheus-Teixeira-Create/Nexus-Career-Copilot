import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react';

import { useNavigate } from 'react-router-dom';

import { ApiError, endpoints, setUnauthorizedHandler } from './api';

import type { User } from './domain';



type TransitionOrigin = { left: number; top: number; width: number; height: number };
type LoginTransition = { id: number; origin: TransitionOrigin; phrase: string };
type ConfirmStatus = 'pending' | 'verified' | 'invalid' | 'expired' | 'used';

const LOGIN_TRANSITION_PHRASES = [
  'Mudar de carreira não é começar do zero, é levar tudo o que você já aprendeu para um lugar onde isso vale ainda mais. Com o Nexus Career Copilot, cada passo da transição tem direção.',
  'Entre o que você foi e o que quer ser existe um caminho, e você não precisa percorrê-lo sozinho. O Nexus conecta sua experiência às oportunidades certas para o seu próximo salto.',
  'Toda grande transição começa com uma decisão e ganha força com a orientação certa. Seu próximo capítulo já está a algumas conexões de distância.',
];
type AuthValue = { user: User | null; ready: boolean; loginTransition: LoginTransition | null; finishLoginTransition: () => void; signIn: (user: User, origin?: TransitionOrigin) => void; signOut: () => Promise<void> };

const AuthContext = createContext<AuthValue | null>(null);



export function AuthProvider({ children }: { children: ReactNode }) {

  const [user, setUser] = useState<User | null>(null);

  const [ready, setReady] = useState(false);
  const [loginTransition, setLoginTransition] = useState<LoginTransition | null>(null);
  const finishLoginTransition = useCallback(() => setLoginTransition(null), []);
  const transitionId = useRef(0);
  const previousPhraseIndex = useRef<number | null>(null);
  const chooseTransitionPhrase = useCallback(() => {
    const options = LOGIN_TRANSITION_PHRASES.map((_, index) => index)
      .filter((index) => index !== previousPhraseIndex.current);
    const index = options[Math.floor(Math.random() * options.length)];
    previousPhraseIndex.current = index;
    return LOGIN_TRANSITION_PHRASES[index];
  }, []);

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
    loginTransition,
    finishLoginTransition,

    signIn: (nextUser, origin) => {
      setUser(nextUser);
      if (origin) {
        const phrase = chooseTransitionPhrase();
        setLoginTransition({ id: ++transitionId.current, origin, phrase });
      }
      navigate('/', { replace: true });
    },

    signOut: async () => {

      try { await endpoints.logout(); } finally { setUser(null); navigate('/login', { replace: true }); }

    },

  }), [user, ready, navigate, loginTransition, finishLoginTransition, chooseTransitionPhrase]);



  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;

}



export function useAuth(): AuthValue {

  const value = useContext(AuthContext);

  if (!value) throw new Error('AuthProvider ausente');

  return value;

}



export function AuthPage() {

  const { signIn } = useAuth();
  const navigate = useNavigate();
  const authArtRef = useRef<HTMLDivElement>(null);
  const loginGlobeFrameRef = useRef<HTMLIFrameElement>(null);
  const [loginGlobeReady, setLoginGlobeReady] = useState(false);

  const [mode, setMode] = useState<'login' | 'register' | 'confirm'>('login');

  const [confirmStatus, setConfirmStatus] = useState<ConfirmStatus>('pending');
  const [confirmMessage, setConfirmMessage] = useState('');

  const [email, setEmail] = useState('');

  const [password, setPassword] = useState('');

  const [notice, setNotice] = useState('');

  const [error, setError] = useState('');

  const [showResendNotice, setShowResendNotice] = useState(false);
  const [resendNoticeText, setResendNoticeText] = useState('');

  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const frame = loginGlobeFrameRef.current;
    if (!frame) return;
    const onReady = (message: MessageEvent) => {
      if (message.source === frame.contentWindow && message.data?.type === 'nexus-globe-ready') {
        setLoginGlobeReady(true);
      }
    };
    const pingFrame = () => frame.contentWindow?.postMessage({ type: 'nexus-globe-ping' }, '*');
    window.addEventListener('message', onReady);
    frame.addEventListener('load', pingFrame);
    pingFrame();
    return () => {
      window.removeEventListener('message', onReady);
      frame.removeEventListener('load', pingFrame);
    };
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const token = params.get('token');
    if (token) {
      setMode('confirm');
      void confirmToken(token);
    }
  }, []);

  const confirmToken = async (token: string) => {
    setBusy(true);
    try {
      const result = await endpoints.verifyEmail(token);
      if (result.status === 'verified') {
        setConfirmStatus('verified');
        setConfirmMessage('E-mail verificado com sucesso!');
        window.setTimeout(() => navigate('/login', { replace: true }), 1500);
      } else {
        setConfirmStatus(result.status as ConfirmStatus);
        setConfirmMessage(result.message || 'Não foi possível confirmar o e-mail.');
      }
    } catch (cause) {
      setConfirmStatus('invalid');
      setConfirmMessage(cause instanceof ApiError ? cause.message : 'Link de confirmação inválido.');
    } finally {
      setBusy(false);
    }
  };

  async function submit(event: FormEvent) {

    event.preventDefault();

    setError(''); setNotice(''); setBusy(true);

    try {

      if (mode === 'register') {

        await endpoints.register(email, password);

        setNotice('Se você está criando uma nova conta, enviaremos um e-mail de confirmação. Confira sua caixa de entrada e também a pasta Spam ou Lixo eletrônico. Você precisará confirmar seu e-mail antes de entrar no Nexus.');
        setMode('login'); setPassword('');

      } else if (mode === 'confirm') {

        const result = await endpoints.resendVerification(email);
        setNotice(result.message + ' Caso não encontre a mensagem na caixa de entrada, verifique também a pasta Spam ou Lixo eletrônico.');

      } else {

        signIn(await endpoints.login(email, password), authArtRef.current?.getBoundingClientRect());

      }

    } catch (cause) {

      if (mode === 'register' && cause instanceof ApiError && cause.status === 409) {
        setMode('login'); setPassword(''); setError('');
        setNotice('Já existe uma conta com esse e-mail. Entre com sua senha ou use “Esqueci minha senha”.');
      } else if (cause instanceof ApiError && cause.status === 428) {
        setError('');
        setNotice('Confirme seu e-mail antes de entrar. Verifique sua caixa de entrada ou solicite um reenvio abaixo.');
        setMode('login');
        setShowResendNotice(true);
        setResendNoticeText('Confirme seu e-mail antes de entrar. Verifique sua caixa de entrada ou solicite um reenvio abaixo.');
      } else {
        setError(cause instanceof ApiError ? cause.message : 'Não foi possível concluir. Tente novamente.');
      }

    } finally { setBusy(false); }

  }



  return <main className="auth-screen">

    <div className="auth-art" ref={authArtRef}>

      <img className={`login-globe-fallback${loginGlobeReady ? ' ready' : ''}`} src="/assets/nexus-globe-backdrop.jpg" alt="" />
      <iframe ref={loginGlobeFrameRef} className={`login-globe${loginGlobeReady ? ' ready' : ''}`} src="/assets/globo-3d-login.html" title="Globo giratório do Nexus" sandbox="allow-scripts" />

      <div className="auth-brand"><span>Nexus Career Copilot</span><small>Inteligência que impulsiona sua carreira.</small></div>

    </div>

    <section className="auth-card panel">

      <p className="eyebrow">PAINEL DE CARREIRA</p>

      {mode === 'confirm' && <>
        <h1>Confirmar seu e-mail</h1>
        <p className="muted">Verifique o link enviado para sua caixa de entrada.</p>

        {confirmStatus === 'verified' && (
          <p className="notice" role="status">{confirmMessage}</p>
        )}
        {confirmStatus === 'invalid' && (
          <p className="error" role="alert">{confirmMessage}</p>
        )}
        {confirmStatus === 'expired' && (
          <p className="error" role="alert">{confirmMessage}</p>
        )}
        {confirmStatus === 'used' && (
          <p className="notice" role="status">{confirmMessage}</p>
        )}

        <form onSubmit={submit} className="stack">
          <label>E-mail<input autoComplete="email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
          <button className="button button-primary" disabled={busy}>{busy ? 'Aguarde…' : 'Reenviar link de confirmação'}</button>
        </form>

        <button className="text-button" onClick={() => { setMode('login'); setError(''); setNotice(''); }}>
          Já tem conta confirmada? Entrar
        </button>
      </>}

      {mode !== 'confirm' && <>
      <h1>{mode === 'login' ? 'Seu próximo passo começa aqui.' : 'Crie seu espaço de trabalho.'}</h1>

      <p className="muted">Acompanhe seu perfil, suas vagas e cada etapa da candidatura.</p>

      <form onSubmit={submit} className="stack">

        <label>E-mail<input autoComplete="email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>

        <label>Senha<input autoComplete={mode === 'login' ? 'current-password' : 'new-password'} type="password" minLength={mode === 'register' ? 6 : 1} required value={password} onChange={(event) => setPassword(event.target.value)} /></label>

        {mode === 'register' && <p className="field-help">Use pelo menos 6 caracteres.</p>}

        {mode === 'login' && <button type="button" className="text-button forgot-password" onClick={() => { setError(''); setNotice('A recuperação de senha ainda não está configurada neste ambiente.'); setShowResendNotice(false); setResendNoticeText(''); }}>Esqueci minha senha</button>}

        {notice && <p className="notice" role="status">{notice}</p>}

        {error && <p className="error" role="alert">{error}</p>}

        <button className="button button-primary" disabled={busy}>{busy ? 'Aguarde…' : mode === 'login' ? 'Entrar' : 'Criar conta'}</button>

      </form>

        {mode === 'login' && showResendNotice && resendNoticeText && (
          <>
            <p className="field-help" style={{ marginTop: '1rem' }}>
              {resendNoticeText}{' '}
              <button className="text-button" type="button" onClick={() => { setMode('confirm'); setError(''); setNotice(''); }}>
                Reenviar link de confirmação
              </button>
            </p>
          </>
        )}

      <button className="text-button" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError(''); setNotice(''); setShowResendNotice(false); setResendNoticeText(''); }}>

        {mode === 'login' ? 'Ainda não tem conta? Crie uma conta.' : 'Já tem conta? Voltar ao login'}

      </button>

      <p className="tiny muted">Sessões protegidas por cookies seguros e validação CSRF.</p>

      </>}

    </section>

  </main>;

}





