import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react';

import { useLocation, useNavigate } from 'react-router-dom';

import { parsePhoneNumber, type CountryCode } from 'libphonenumber-js';

import { PhoneInput, DEFAULT_COUNTRY } from './components/PhoneInput';

import { ApiError, endpoints, setUnauthorizedHandler } from './api';

import type { User } from './domain';

type SocialProvider = 'google' | 'linkedin';

const SOCIAL_PROVIDER_LABELS: Record<SocialProvider, string> = {
  google: 'Continuar com Google',
  linkedin: 'Continuar com LinkedIn',
};

const SOCIAL_ERROR_MESSAGES: Record<string, string> = {
  email_ja_cadastrado: 'Já existe uma conta com este e-mail. Entre com sua senha ou use “Esqueci minha senha”.',
  falha_no_login_social: 'Não foi possível completar o login com esta conta. Tente novamente.',
  provedor_indisponivel: 'Este provedor não está disponível no momento. Tente outro ou cadastre-se com e-mail e senha.',
  email_nao_verificado_no_provedor: 'O e-mail desta conta não foi verificado no provedor. Tente outro provedor ou cadastre-se com e-mail e senha.',
};




type TransitionOrigin = { left: number; top: number; width: number; height: number };
type LoginTransition = { id: number; origin: TransitionOrigin; phrase: string };
type ConfirmStatus = 'pending' | 'verified' | 'invalid' | 'expired' | 'used';
type RedefinirStatus = 'valido' | 'invalido' | 'expirado' | 'ja-usado';
type AuthMode = 'login' | 'register' | 'confirm' | 'forgot' | 'reset';

// Mesma constante do backend (config/settings.py, variável PASSWORD_MIN_LENGTH),
// documentada junto em README.md e docs/ambiente-local.md.
const PASSWORD_MIN_LENGTH = 6;

type RequisitoSenha = {
  id: string;
  label: string;
  teste: (senha: string) => boolean;
};

const REQUISITOS_SENHA: RequisitoSenha[] = [
  {
    id: 'comprimento',
    label: `Pelo menos ${PASSWORD_MIN_LENGTH} caracteres`,
    teste: (senha) => senha.length >= PASSWORD_MIN_LENGTH,
  },
  {
    id: 'minuscula',
    label: 'Uma letra minúscula',
    teste: (senha) => /[a-z]/.test(senha),
  },
  {
    id: 'maiuscula',
    label: 'Uma letra maiúscula',
    teste: (senha) => /[A-Z]/.test(senha),
  },
  {
    id: 'numero',
    label: 'Um número',
    teste: (senha) => /[0-9]/.test(senha),
  },
  {
    id: 'simbolo',
    label: 'Um símbolo (não letra, número nem espaço)',
    teste: (senha) => /[^a-zA-Z0-9\s]/.test(senha),
  },
];

function RequisitosSenha({ senha }: { senha: string }) {
  const avaliacao = useMemo(
    () =>
      REQUISITOS_SENHA.map((requisito) => ({
        requisito,
        atendido: requisito.teste(senha),
      })),
    [senha],
  );
  const atendidos = avaliacao.filter((item) => item.atendido).length;
  return (
    <>
      <p className="field-help">Requisitos da senha</p>
      <ul
        className="requisitos-senha"
        aria-live="polite"
        aria-label="Requisitos da senha"
      >
        {avaliacao.map((item) => (
          <li
            key={item.requisito.id}
            className={`requisito ${item.atendido ? 'atendido' : 'pendente'}`}
            aria-label={
              item.requisito.label +
              ', ' +
              (item.atendido ? 'atendido' : 'não atendido')
            }
          >
            <span aria-hidden="true">{item.atendido ? '✓' : '✗'}</span>
            {item.requisito.label}
          </li>
        ))}
      </ul>
      <p className="field-help requisitos-resumo" aria-live="polite">
        {atendidos} de {REQUISITOS_SENHA.length} requisitos atendidos
      </p>
    </>
  );
}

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
  const location = useLocation();

  const navigateRef = useRef(navigate);
  const hasFetchedUser = useRef(false);

  navigateRef.current = navigate;



  useEffect(() => {
    setUnauthorizedHandler(() => {

      setUser(null);

      // Não redireciona quando a pessoa já está em uma tela pública de autenticação
      if (location.pathname !== "/login" &&
          location.pathname !== "/confirmar-email" &&
          location.pathname !== "/esqueci-minha-senha" &&
          location.pathname !== "/nova-senha") {
        navigateRef.current('/login', { replace: true });
      }
    });

    if (!hasFetchedUser.current) {
      hasFetchedUser.current = true;
      endpoints.user().then(setUser).catch((error: unknown) => {

      if (!(error instanceof ApiError && error.status === 401)) setUser(null);

    }).finally(() => setReady(true));
    }

    return () => setUnauthorizedHandler(undefined);

  }, [location.pathname]);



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
  const location = useLocation();
  const authArtRef = useRef<HTMLDivElement>(null);
  const loginGlobeFrameRef = useRef<HTMLIFrameElement>(null);
  const [loginGlobeReady, setLoginGlobeReady] = useState(false);

  const [mode, setMode] = useState<AuthMode>('login');

  const [confirmStatus, setConfirmStatus] = useState<ConfirmStatus>('pending');
  const [confirmMessage, setConfirmMessage] = useState('');

  const [redefinirStatus, setRedefinirStatus] = useState<RedefinirStatus | null>(null);
  const [redefinirMensagem, setRedefinirMensagem] = useState('');
  const [resetToken, setResetToken] = useState('');
  const [validacaoTokenStatus, setValidacaoTokenStatus] = useState<
    'validando' | 'valido' | 'invalido' | 'expirado' | 'ja-usado' | null
  >(null);
  const [tokenKind, setTokenKind] = useState<'reset' | 'delete' | null>(null);
  const validacaoFeita = useRef(false);
  const [deleteConfirmStatus, setDeleteConfirmStatus] = useState<'verified' | null>(null);
  const [deleteConfirmError, setDeleteConfirmError] = useState('');

  const [email, setEmail] = useState('');

  const [fullName, setFullName] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [phone, setPhone] = useState('');
  const [country, setCountry] = useState(DEFAULT_COUNTRY);
  const [phoneConsent, setPhoneConsent] = useState(false);
  const [phoneValidationError, setPhoneValidationError] = useState<string | undefined>(undefined);

  const [socialProviders, setSocialProviders] = useState<SocialProvider[]>([]);
  const [socialError, setSocialError] = useState<string | null>(null);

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

  async function validarTokenAoAbrir(token: string) {
    if (validacaoFeita.current) return;
    validacaoFeita.current = true;
    setValidacaoTokenStatus('validando');
    try {
      const resultado = await endpoints.validateResetToken(token);
      setValidacaoTokenStatus(resultado.status as 'valido' | 'invalido' | 'expirado' | 'ja-usado');
    } catch {
      setValidacaoTokenStatus('invalido');
    }
  }

  const confirmToken = useCallback(async (token: string) => {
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
  }, [navigate]);
  useEffect(() => {
    if (location.pathname === '/esqueci-minha-senha') {
      setMode('forgot');
      return;
    }
    if (location.pathname === '/nova-senha') {
      const match = location.search.match(/(?:^|[?& ])token=([^&]+)/);
      const token = match?.[1];
      if (token) {
        setMode('reset');
        setResetToken(token);
        void validarTokenAoAbrir(token);
      } else {
        setValidacaoTokenStatus('invalido');
      }
      return;
    }
    if (location.pathname === '/confirmar-email') {
      const match = location.search.match(/(?:^|[?& ])token=([^&]+)/);
      const token = match?.[1];
      if (token) {
        setMode('confirm');
        void confirmToken(token);
      }
      return;
    }
    setMode('login');
  }, [location.pathname, location.search, confirmToken]);


  useEffect(() => {
    if (location.pathname !== '/nova-senha') return;
    setTokenKind(
      resetToken && validacaoTokenStatus === 'valido' ? 'reset' : null,
    );
  }, [location.pathname, resetToken, validacaoTokenStatus]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const providers = await endpoints.oauthProviders();
        if (!cancelled) setSocialProviders(providers as SocialProvider[]);
      } catch {
        if (!cancelled) setSocialProviders([]);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    const match = location.search.match(/(?:^|[?& ])erro=([^&]+)/);
    const code = match?.[1];
    if (code) {
      setSocialError(SOCIAL_ERROR_MESSAGES[code] ?? 'Não foi possível completar a operação. Tente novamente.');
      // Limpa o parâmetro da URL sem recarregar a página.
      const url = new URL(window.location.href);
      url.searchParams.delete('erro');
      window.history.replaceState({}, '', url.toString());
    }
  }, [location.search]);

  function statusRedefinir(statusRemoto: string): RedefinirStatus {
    if (statusRemoto === 'verified') return 'valido';
    if (statusRemoto === 'expired') return 'expirado';
    if (statusRemoto === 'used') return 'ja-usado';
    return 'invalido';
  }

  async function redefinirSenha(event: FormEvent) {
    event.preventDefault();

    setError(''); setNotice(''); setBusy(true);

    try {
      const resultado = await endpoints.resetPassword(resetToken, password);
      const status = statusRedefinir(resultado.status);
      setRedefinirStatus(status);
      setRedefinirMensagem(resultado.message || 'Senha redefinida com sucesso.');
    } catch (cause) {
      const apiError = cause instanceof ApiError ? cause : null;
      const corpo = (apiError?.body as { status?: string; message?: string } | undefined);
      const servidor = corpo?.message;
      setRedefinirStatus(statusRedefinir(corpo?.status ?? 'invalid'));
      setRedefinirMensagem(
        servidor ||
          'Não foi possível redefinir a senha. Verifique o link e tente novamente.',
      );
    } finally {
      setBusy(false);
    }
  }

  async function tryDeleteConfirm() {
    setDeleteConfirmError(''); setBusy(true);
    try {
      await endpoints.deleteConfirm(resetToken);
      setDeleteConfirmStatus('verified');
      window.setTimeout(() => navigate('/login', { replace: true }), 1000);
    } catch (cause) {
      setDeleteConfirmError(cause instanceof ApiError ? cause.message : 'Não foi possível confirmar a exclusão. Tente novamente.');
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: FormEvent) {

    event.preventDefault();

    setError(''); setNotice(''); setBusy(true);

    try {

      if (mode === 'register') {

        // Telefone preenchido mas inválido → bloqueia o envio (defesa em profundidade).
        if (phone !== '' && phoneValidationError !== undefined) {
          setError('Digite um número de telefone válido para o país selecionado.');
          return;
        }

        const phoneE164 = phone
          ? parsePhoneNumber(phone, country.code as CountryCode)?.format('E.164')
          : undefined;

        await endpoints.register(email, password, fullName, displayName, phoneE164, phoneConsent);

        setNotice('Se você está criando uma nova conta, enviaremos um e-mail de confirmação. Confira sua caixa de entrada e também a pasta Spam ou Lixo eletrônico. Você precisará confirmar seu e-mail antes de entrar no Nexus.');
        setMode('login'); setPassword(''); setFullName(''); setDisplayName(''); setPhone(''); setPhoneConsent(false);

      } else if (mode === 'confirm') {

        const result = await endpoints.resendVerification(email);
        setNotice(result.message + ' Caso não encontre a mensagem na caixa de entrada, verifique também a pasta Spam ou Lixo eletrônico.');

      } else if (mode === 'forgot') {

        await endpoints.forgotPassword(email);
        setNotice(
          'Se existir uma conta com este e-mail, você receberá um link para redefinir a senha. ' +
          'Verifique sua caixa de entrada e também a pasta Spam ou Lixo eletrônico.',
        );
        setEmail('');

      } else if (mode === 'reset') {

        await redefinirSenha(event);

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



  async function handleSocialLogin(provider: SocialProvider, intent: 'login' | 'link' = 'login') {
    setError(''); setNotice(''); setBusy(true);
    try {
      const resultado = await endpoints.oauthStart(provider, intent);
      // Navegação completa para o endpoint de início do fluxo OAuth (não fetch).
      window.location.href = resultado.url;
    } catch (cause) {
      setBusy(false);
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível iniciar o login social. Tente novamente.');
    }
  }

  function senhaAtendeTodosRequisitos(senha: string) {
    return REQUISITOS_SENHA.every((requisito) => requisito.teste(senha));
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

      {mode === 'forgot' && <>
        <h1>Esqueci minha senha</h1>
        <p className="muted">Informe o e-mail da sua conta.</p>

        {notice && <p className="notice" role="status">{notice}</p>}
        {error && <p className="error" role="alert">{error}</p>}

        <form onSubmit={submit} className="stack">
          <label>E-mail<input autoComplete="email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
          <button className="button button-primary" disabled={busy}>{busy ? 'Aguarde…' : 'Enviar link de redefinição'}</button>
        </form>

        <button className="text-button" onClick={() => { setMode('login'); setError(''); setNotice(''); }}>
          Voltar ao login
        </button>
      </>}

      {mode === 'reset' && tokenKind === 'reset' && (
        <>
        <h1>Defina uma nova senha</h1>
        <p className="muted">Use o link enviado para o seu e-mail.</p>

        {validacaoTokenStatus === 'valido' ? (
          <>
            {redefinirStatus === 'valido' ? (
              <>
                <p className="notice" role="status">{redefinirMensagem || 'Senha redefinida com sucesso.'}</p>
                <p className="notice" role="status">Agora entre com a nova senha.</p>
                <button className="text-button" onClick={() => navigate('/login', { replace: true })}>
                  Entrar
                </button>
              </>
            ) : (
              <>
                {redefinirMensagem && <p className="error" role="alert">{redefinirMensagem}</p>}

                <form onSubmit={submit} className="stack">

                  <label>
                    Senha
                    <input
                      autoComplete="new-password"
                      type="password"
                      minLength={PASSWORD_MIN_LENGTH}
                      required
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                    />
                  </label>

                  <RequisitosSenha senha={password} />

                  {error && <p className="error" role="alert">{error}</p>}

                  <button
                    className="button button-primary"
                    disabled={busy || !senhaAtendeTodosRequisitos(password)}
                  >
                    {busy ? 'Aguarde…' : 'Redefinir senha'}
                  </button>

                </form>

                <button className="text-button" onClick={() => { setMode('login'); setError(''); setNotice(''); }}>
                  Voltar ao login
                </button>
              </>
            )}
          </>
        ) : (
          <>
            {validacaoTokenStatus === 'validando' && (
              <p className="notice" role="status">Validando seu link de redefinição…</p>
            )}
            {validacaoTokenStatus === 'expirado' && (
              <>
                <p className="error" role="alert">Este link de redefinição expirou. Solicite um novo link.</p>
                <button className="text-button" onClick={() => { setMode('forgot'); setError(''); setNotice(''); }}>
                  Pedir novo link de redefinição
                </button>
                <button className="text-button" onClick={tryDeleteConfirm}>
                  Este link é para excluir minha conta
                </button>
              </>
            )}
            {validacaoTokenStatus === 'ja-usado' && (
              <>
                <p className="error" role="alert">Este link de redefinição já foi utilizado. Solicite um novo link.</p>
                <button className="text-button" onClick={() => { setMode('forgot'); setError(''); setNotice(''); }}>
                  Pedir novo link de redefinição
                </button>
                <button className="text-button" onClick={tryDeleteConfirm}>
                  Este link é para excluir minha conta
                </button>
              </>
            )}
            {validacaoTokenStatus === 'invalido' && (
              <>
                <p className="error" role="alert">Este link de redefinição é inválido. Solicite um novo link.</p>
                <button className="text-button" onClick={() => { setMode('forgot'); setError(''); setNotice(''); }}>
                  Pedir novo link de redefinição
                </button>
                <button className="text-button" onClick={tryDeleteConfirm}>
                  Este link é para excluir minha conta
                </button>
              </>
            )}

            {deleteConfirmStatus === 'verified' && (
              <p className="notice" role="status">Conta excluída com sucesso.</p>
            )}
            {deleteConfirmError && <p className="error" role="alert">{deleteConfirmError}</p>}
          </>
        )}
      </>)}

      {mode === 'reset' && tokenKind !== 'reset' && (
        <>
          {validacaoTokenStatus === 'validando' && (
            <p className="notice" role="status">Validando seu link de redefinição…</p>
          )}
          {validacaoTokenStatus === 'expirado' && (
            <>
              <p className="error" role="alert">Este link de redefinição expirou. Solicite um novo link.</p>
              <button className="text-button" onClick={() => { setMode('forgot'); setError(''); setNotice(''); }}>
                Pedir novo link de redefinição
              </button>
              <button className="text-button" onClick={tryDeleteConfirm}>
                Este link é para excluir minha conta
              </button>
            </>
          )}
          {validacaoTokenStatus === 'ja-usado' && (
            <>
              <p className="error" role="alert">Este link de redefinição já foi utilizado. Solicite um novo link.</p>
              <button className="text-button" onClick={() => { setMode('forgot'); setError(''); setNotice(''); }}>
                Pedir novo link de redefinição
              </button>
              <button className="text-button" onClick={tryDeleteConfirm}>
                Este link é para excluir minha conta
              </button>
            </>
          )}
          {validacaoTokenStatus === 'invalido' && (
            <>
              <p className="error" role="alert">Este link de redefinição é inválido. Solicite um novo link.</p>
              <button className="text-button" onClick={() => { setMode('forgot'); setError(''); setNotice(''); }}>
                Pedir novo link de redefinição
              </button>
              <button className="text-button" onClick={tryDeleteConfirm}>
                Este link é para excluir minha conta
              </button>
            </>
          )}
          {validacaoTokenStatus === null && (
            <p className="notice" role="status">Validando seu link de redefinição…</p>
          )}
        </>
      )}

      {mode !== 'confirm' && mode !== 'forgot' && mode !== 'reset' && (
        <>
      <h1>{mode === 'login' ? 'Seu próximo passo começa aqui.' : 'Crie seu espaço de trabalho.'}</h1>

      <p className="muted">Acompanhe seu perfil, suas vagas e cada etapa da candidatura.</p>

      <form onSubmit={submit} className="stack">

        <label>E-mail<input autoComplete="email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>

        {socialProviders.length > 0 && <>
          <p className="field-help" style={{ textAlign: 'center', color: 'var(--muted)' }}>Ou continue com</p>
          <div style={{ display: 'flex', gap: '8px', justifyContent: 'center', flexWrap: 'wrap' }}>
            {socialProviders.map((provider) => (
              <button
                key={provider}
                type="button"
                className="button button-quiet"
                disabled={busy}
                onClick={() => void handleSocialLogin(provider)}
              >
                {SOCIAL_PROVIDER_LABELS[provider]}
              </button>
            ))}
          </div>
        </>}

        {mode === 'register' && <>
          <label>Nome completo<input required value={fullName} onChange={(event) => setFullName(event.target.value)} /></label>
          <label>Como prefere ser chamado(a)<input required value={displayName} onChange={(event) => setDisplayName(event.target.value)} /></label>
          <PhoneInput
            label="Telefone (opcional)"
            value={phone}
            onChange={setPhone}
            country={country}
            onCountryChange={setCountry}
            error={phoneValidationError}
            onValidationChange={(isValid) => {
              // Telefone preenchido mas inválido → exibe erro e bloqueia o envio.
              // Telefone vazio ou válido → sem erro de validação de telefone.
              if (phone !== '' && !isValid) {
                setPhoneValidationError(
                  'Digite um número de telefone válido para o país selecionado.',
                );
              } else {
                setPhoneValidationError(undefined);
              }
            }}
          />
          {phone && <>
            <label className="check-row">
              <input type="checkbox" checked={phoneConsent} onChange={(event) => setPhoneConsent(event.target.checked)} required={!phoneConsent} />
              Autorizo o Nexus a usar este número para me avisar sobre o andamento das minhas candidaturas.
            </label>
          </>}
          <p className="field-help privacy-notice">
            Coletamos seu nome, e-mail, telefone opcional e dados do currículo e das candidaturas para ajudar na sua busca de vagas e preparar suas candidaturas.
            Você pode editar e excluir todos esses dados na área de perfil.
          </p>
        </>}

        <label>
          Senha
          <input
            autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
            type="password"
            minLength={mode === 'register' ? PASSWORD_MIN_LENGTH : 1}
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>

        {mode === 'register' && <RequisitosSenha senha={password} />}

        {mode === 'login' && <button type="button" className="text-button forgot-password" onClick={() => { setError(''); setNotice(''); setShowResendNotice(false); setResendNoticeText(''); setMode('forgot'); }}>Esqueci minha senha</button>}

        {notice && <p className="notice" role="status">{notice}</p>}

        {error && <p className="error" role="alert">{error}</p>}

        {socialError && <p className="error" role="alert">{socialError}</p>}

        <button className="button button-primary" disabled={busy || (mode === 'register' && (!senhaAtendeTodosRequisitos(password) || fullName === '' || displayName === '' || Boolean(phone && !phoneConsent) || phoneValidationError !== undefined))}>
          {busy ? 'Aguarde…' : mode === 'login' ? 'Entrar' : 'Criar conta'}
        </button>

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

      </>)}

    </section>

  </main>;

}





