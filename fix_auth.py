with open('frontend/src/auth.tsx', 'r', encoding='utf-8') as f:
    content = f.read()

start = content.find('export function AuthPage() {')
if start == -1:
    print('AuthPage nao encontrado')
else:
    # Encontrar o fim: procurar por "};\n" no nivel 0 de indentacao depois do start
    # AuthPage e a ultima funcao, entao vamos ate o final do arquivo (menos linhas em branco)
    lines = content[start:].split('\n')
    # Encontrar a linha com "};" que fecha a funcao (sem espacos antes ou com 0 espacos)
    end_rel = None
    for i, line in enumerate(lines):
        stripped = line.rstrip('\r')
        if stripped == '};' or stripped == '}':
            end_rel = i
            break
    
    if end_rel is None:
        print('fim nao encontrado')
    else:
        end = start + sum(len(l) + 1 for l in lines[:end_rel + 1])
        
        new_auth_page = '''export function AuthPage() {

  const { signIn } = useAuth();
  const [searchParams] = useSearchParams();
  const authArtRef = useRef<HTMLDivElement>(null);
  const loginGlobeFrameRef = useRef<HTMLIFrameElement>(null);
  const [loginGlobeReady, setLoginGlobeReady] = useState(false);

  const [mode, setMode] = useState<'login' | 'register' | 'confirm'>('login');

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');

  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  const [confirmStatus, setConfirmStatus] = useState<ConfirmStatus>('pending');
  const [confirmMessage, setConfirmMessage] = useState('');

  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const token = searchParams.get('token');
    if (token) {
      setMode('confirm');
      void confirmToken(token);
    }
  }, [searchParams]);

  async function confirmToken(token: string) {
    setBusy(true);
    try {
      const result = await endpoints.verifyEmail(token);
      if (result.status === 'verified') {
        setConfirmStatus('verified');
        setConfirmMessage(result.message || 'E-mail confirmado com sucesso. Agora você pode entrar.');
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
  }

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

  async function submit(event: FormEvent) {

    event.preventDefault();

    setError(''); setNotice(''); setBusy(true);

    try {

      if (mode === 'register') {

        const result = await endpoints.register(email, password);

        setNotice(result.message);
        setMode('login'); setPassword('');

      } else if (mode === 'confirm') {

        const result = await endpoints.resendVerification(email);
        setNotice(result.message);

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

          {mode === 'login' && confirmStatus !== 'pending' && (
            <p className="notice" role="status">Confirme seu e-mail antes de entrar. Solicite um novo link de confirmação abaixo.</p>
          )}

          <label>Senha<input autoComplete={mode === 'login' ? 'current-password' : 'new-password'} type="password" minLength={mode === 'register' ? 6 : 1} required value={password} onChange={(event) => setPassword(event.target.value)} /></label>

          {mode === 'register' && <p className="field-help">Use pelo menos 6 caracteres.</p>}

          {mode === 'login' && <button type="button" className="text-button forgot-password" onClick={() => { setError(''); setNotice('A recuperação de senha ainda não está configurada neste ambiente.'); }}>Esqueci minha senha</button>}

          {notice && <p className="notice" role="status">{notice}</p>}

          {error && <p className="error" role="alert">{error}</p>}

          <button className="button button-primary" disabled={busy}>{busy ? 'Aguarde…' : mode === 'login' ? 'Entrar' : 'Criar conta'}</button>

        </form>

        <button className="text-button" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError(''); setNotice(''); }}>

          {mode === 'login' ? 'Ainda não tem conta? Crie uma conta.' : 'Já tem conta? Voltar ao login'}

        </button>

        {mode === 'login' && (
          <>
            <p className="field-help" style={{ marginTop: '1rem' }}>
              Ainda não confirmou seu e-mail?{' '}
              <button className="text-button" type="button" onClick={() => { setMode('confirm'); setError(''); setNotice(''); }}>
                Reenviar link de confirmação
              </button>
            </p>
          </>
        )}

        <p className="tiny muted">Sessões protegidas por cookies seguros e validação CSRF.</p>
      </>}

    </section>

  </main>;
};'''

        new_content = content[:start] + new_auth_page + content[end:]
        with open('frontend/src/auth.tsx', 'w', encoding='utf-8') as f:
            f.write(new_content)
        print('AuthPage substituído com sucesso')
