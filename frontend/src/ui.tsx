import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { motion, type HTMLMotionProps } from 'motion/react';
import { AlertCircle, Inbox } from 'lucide-react';
import type { NexusActivity } from './domain';

export function usePrefersReducedMotion() {
  const [reduced, setReduced] = useState(
    () =>
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  );
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const query = window.matchMedia('(prefers-reduced-motion: reduce)');
    const update = (event: MediaQueryListEvent) => setReduced(event.matches);
    query.addEventListener?.('change', update);
    return () => query.removeEventListener?.('change', update);
  }, []);
  return reduced;
}

export function PageState({
  kind,
  message,
  action,
}: {
  kind: 'loading' | 'empty' | 'error';
  message: string;
  action?: ReactNode;
}) {
  return (
    <div className={`page-state page-state-${kind} glass-subtle`} role={kind === 'error' ? 'alert' : 'status'}>
      {kind === 'loading' && <span className="spinner" aria-hidden="true" />}
      {kind === 'empty' && (
        <span className="page-state-icon" aria-hidden="true">
          <Inbox size={20} strokeWidth={1.6} />
        </span>
      )}
      {kind === 'error' && (
        <span className="page-state-icon page-state-icon-error" aria-hidden="true">
          <AlertCircle size={20} strokeWidth={1.6} />
        </span>
      )}
      <p>{message}</p>
      {action}
    </div>
  );
}

export function Reveal({
  children,
  className = '',
  revealDelay = 0,
  ...props
}: HTMLMotionProps<'div'> & { revealDelay?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const reduceMotion = usePrefersReducedMotion();
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (reduceMotion || !('IntersectionObserver' in window)) {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { threshold: 0.08 },
    );
    if (ref.current) observer.observe(ref.current);
    return () => observer.disconnect();
  }, [reduceMotion]);

  return (
    <motion.div
      ref={ref}
      className={className}
      {...props}
      initial={reduceMotion ? false : { opacity: 0, y: 18, scale: 0.985, filter: 'blur(6px)' }}
      animate={visible || reduceMotion ? { opacity: 1, y: 0, scale: 1, filter: 'blur(0px)' } : undefined}
      transition={{
        duration: reduceMotion ? 0 : 0.62,
        delay: reduceMotion ? 0 : revealDelay,
        ease: [0.22, 1, 0.36, 1],
      }}
    >
      {children}
    </motion.div>
  );
}

export function AnimatedNumber({ value }: { value: number }) {
  const reduceMotion = usePrefersReducedMotion();
  const [current, setCurrent] = useState(reduceMotion ? value : 0);
  useEffect(() => {
    if (reduceMotion) {
      setCurrent(value);
      return;
    }
    let frame = 0;
    const start = performance.now();
    const from = current;
    const duration = 720;
    const tick = (time: number) => {
      const progress = Math.min(1, (time - start) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      setCurrent(Math.round(from + (value - from) * eased));
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
    // Animation intentionally restarts only when the target changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, reduceMotion]);
  return <span aria-label={String(value)}>{current}</span>;
}

export function TiltCard({ children, className = '' }: { children: ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const reduceMotion = usePrefersReducedMotion();
  function move(event: React.PointerEvent<HTMLDivElement>) {
    if (reduceMotion || event.pointerType !== 'mouse' || !ref.current) return;
    const rect = ref.current.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width - 0.5;
    const y = (event.clientY - rect.top) / rect.height - 0.5;
    ref.current.style.setProperty('--tilt-x', `${-y * 4}deg`);
    ref.current.style.setProperty('--tilt-y', `${x * 4}deg`);
    ref.current.style.setProperty('--glow-x', `${(x + 0.5) * 100}%`);
    ref.current.style.setProperty('--glow-y', `${(y + 0.5) * 100}%`);
  }
  function reset() {
    if (!ref.current) return;
    ref.current.style.setProperty('--tilt-x', '0deg');
    ref.current.style.setProperty('--tilt-y', '0deg');
  }
  return (
    <div ref={ref} className={`tilt-card ${className}`} onPointerMove={move} onPointerLeave={reset}>
      {children}
    </div>
  );
}

export function useRelativeTime(date: string | null) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  if (!date) return 'Sem atividade registrada';
  const seconds = Math.max(0, Math.floor((now - new Date(date).getTime()) / 1000));
  if (seconds < 5) return 'agora mesmo';
  if (seconds < 60) return `há ${seconds} segundos`;
  if (seconds < 3600) return `há ${Math.floor(seconds / 60)} min`;
  if (seconds < 86400) return `há ${Math.floor(seconds / 3600)} h`;
  return `há ${Math.floor(seconds / 86400)} dias`;
}

export function AtmosphericBackground() {
  const reduceMotion = usePrefersReducedMotion();
  const layerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (reduceMotion) return;
    let raf = 0;
    let targetX = 0;
    let targetY = 0;
    let currentX = 0;
    let currentY = 0;

    const onMove = (event: PointerEvent) => {
      if (event.pointerType !== 'mouse') return;
      targetX = (event.clientX / Math.max(1, window.innerWidth) - 0.5) * 16;
      targetY = (event.clientY / Math.max(1, window.innerHeight) - 0.5) * 12;
    };

    const tick = () => {
      currentX += (targetX - currentX) * 0.04;
      currentY += (targetY - currentY) * 0.04;
      if (layerRef.current) {
        layerRef.current.style.setProperty('--parallax-x', `${currentX.toFixed(2)}px`);
        layerRef.current.style.setProperty('--parallax-y', `${currentY.toFixed(2)}px`);
      }
      raf = window.requestAnimationFrame(tick);
    };

    window.addEventListener('pointermove', onMove, { passive: true });
    raf = window.requestAnimationFrame(tick);
    return () => {
      window.removeEventListener('pointermove', onMove);
      window.cancelAnimationFrame(raf);
    };
  }, [reduceMotion]);

  return (
    <div className="ambient-stage" ref={layerRef} aria-hidden="true">
      <div className="ambient-space-base" />
      <div className="ambient-stars ambient-stars-far" />
      <div className="ambient-stars ambient-stars-near" />
      <div className="ambient-orb ambient-orb-violet" />
      <div className="ambient-orb ambient-orb-blue" />
      <div className="ambient-orb ambient-orb-indigo" />
      <div className="ambient-vignette" />
    </div>
  );
}

export function Sparkline({
  values,
  color = 'violet',
}: {
  values: number[];
  color?: 'violet' | 'blue' | 'cyan' | 'emerald';
}) {
  const strokeMap = {
    violet: '#38bdf8',
    blue: '#60a5fa',
    cyan: '#22d3ee',
    emerald: '#2dd4bf',
  };
  const stroke = strokeMap[color];
  const safeValues = values.length >= 2 ? values : [0, 0];
  const max = Math.max(1, ...safeValues);
  const width = 96;
  const height = 28;
  const points = safeValues.map((value, index) => {
    const x = (index / (safeValues.length - 1)) * width;
    const y = height - 4 - (value / max) * (height - 8);
    return { x, y };
  });
  const line = points.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');
  const area = `${line} L ${width} ${height} L 0 ${height} Z`;
  const gradId = `spark-${color}-${safeValues.length}`;

  return (
    <svg className="sparkline" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={stroke} stopOpacity="0.34" />
          <stop offset="100%" stopColor={stroke} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={area} fill={`url(#${gradId})`} />
      <path d={line} fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function ActivityProgressChart({ activities }: { activities: NexusActivity[] }) {
  const [days, setDays] = useState<7 | 14 | 30>(7);
  const [hovered, setHovered] = useState<number | null>(null);
  const reduceMotion = usePrefersReducedMotion();

  const series = useMemo(() => {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const buckets: Array<{ key: string; label: string; total: number; success: number }> = [];
    for (let i = days - 1; i >= 0; i -= 1) {
      const date = new Date(today);
      date.setDate(today.getDate() - i);
      const key = date.toISOString().slice(0, 10);
      const label = date.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
      buckets.push({ key, label, total: 0, success: 0 });
    }
    const map = new Map(buckets.map((bucket) => [bucket.key, bucket]));
    for (const item of activities) {
      const key = new Date(item.occurred_at).toISOString().slice(0, 10);
      const bucket = map.get(key);
      if (bucket) {
        bucket.total += 1;
        if (item.result === 'success') bucket.success += 1;
      }
    }
    return buckets;
  }, [activities, days]);

  const totalInRange = series.reduce((sum, item) => sum + item.total, 0);
  const max = Math.max(2, ...series.map((item) => item.total));
  const width = 620;
  const height = 186;
  const padX = 20;
  const padTop = 18;
  const padBottom = 30;
  const innerW = width - padX * 2;
  const innerH = height - padTop - padBottom;

  const coords = series.map((point, index) => {
    const x = padX + (series.length > 1 ? (index / (series.length - 1)) * innerW : innerW / 2);
    const y = padTop + innerH - (point.total / max) * innerH;
    return { ...point, x, y };
  });

  const linePath = coords.reduce((acc, point, index) => {
    if (index === 0) return `M ${point.x.toFixed(1)} ${point.y.toFixed(1)}`;
    const prev = coords[index - 1];
    const cx = ((prev.x + point.x) / 2).toFixed(1);
    return `${acc} C ${cx} ${prev.y.toFixed(1)}, ${cx} ${point.y.toFixed(1)}, ${point.x.toFixed(1)} ${point.y.toFixed(1)}`;
  }, '');

  const areaPath =
    coords.length > 0
      ? `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(padTop + innerH).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(padTop + innerH).toFixed(1)} Z`
      : '';

  const activePoint = hovered !== null ? coords[hovered] : null;
  const labelStep = days === 7 ? 1 : days === 14 ? 2 : 5;

  return (
    <div className="progress-chart-card">
      <div className="progress-chart-header">
        <div>
          <p className="eyebrow">EVOLUÇÃO REAL</p>
          <h2>Atividades registradas</h2>
        </div>
        <div className="chart-range-tabs" role="tablist" aria-label="Período do gráfico">
          {([7, 14, 30] as const).map((period) => (
            <button
              key={period}
              type="button"
              role="tab"
              aria-selected={days === period}
              className={`range-tab${days === period ? ' is-active' : ''}`}
              onClick={() => {
                setDays(period);
                setHovered(null);
              }}
            >
              {period}d
            </button>
          ))}
        </div>
      </div>

      <div className="progress-chart-summary">
        <span className="chart-pill">
          <i className="chart-dot chart-dot-violet" />
          <strong>{totalInRange}</strong> {totalInRange === 1 ? 'ação no período' : 'ações no período'}
        </span>
        <span className="chart-pill">
          <i className="chart-dot chart-dot-blue" />
          <strong>{series.reduce((sum, item) => sum + item.success, 0)}</strong> concluídas
        </span>
      </div>

      <div className="chart-canvas-wrap">
        <svg className="progress-chart-svg" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`Gráfico de atividades dos últimos ${days} dias`}>
          <defs>
            <linearGradient id="nexusAreaGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#22d3ee" stopOpacity="0.38" />
              <stop offset="55%" stopColor="#0ea5e9" stopOpacity="0.14" />
              <stop offset="100%" stopColor="#0284c7" stopOpacity="0" />
            </linearGradient>
            <linearGradient id="nexusLineGrad" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stopColor="#0ea5e9" />
              <stop offset="52%" stopColor="#22d3ee" />
              <stop offset="100%" stopColor="#2dd4bf" />
            </linearGradient>
          </defs>

          {[0, 0.5, 1].map((step) => {
            const y = padTop + innerH * step;
            return (
              <line
                key={step}
                x1={padX}
                x2={width - padX}
                y1={y}
                y2={y}
                className="chart-grid-line"
              />
            );
          })}

          {areaPath && (
            <motion.path
              d={areaPath}
              fill="url(#nexusAreaGrad)"
              initial={reduceMotion ? false : { opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: reduceMotion ? 0 : 0.7 }}
            />
          )}

          {linePath && (
            <motion.path
              d={linePath}
              fill="none"
              stroke="url(#nexusLineGrad)"
              strokeWidth="2.8"
              strokeLinecap="round"
              initial={reduceMotion ? false : { pathLength: 0, opacity: 0 }}
              animate={{ pathLength: 1, opacity: 1 }}
              transition={{ duration: reduceMotion ? 0 : 1.1, ease: [0.22, 1, 0.36, 1] }}
            />
          )}

          {coords.map((point, index) => (
            <g
              key={point.key}
              className="chart-point-group"
              onMouseEnter={() => setHovered(index)}
              onMouseLeave={() => setHovered(null)}
            >
              <rect
                x={point.x - Math.max(10, innerW / series.length / 2)}
                y={padTop}
                width={Math.max(20, innerW / series.length)}
                height={innerH + 8}
                fill="transparent"
              />
              {(point.total > 0 || hovered === index) && (
                <circle
                  cx={point.x}
                  cy={point.y}
                  r={hovered === index ? 5.5 : 3.5}
                  className="chart-point"
                />
              )}
              {(index % labelStep === 0 || index === coords.length - 1) && (
                <text x={point.x} y={height - 8} textAnchor="middle" className="chart-axis-label">
                  {point.label}
                </text>
              )}
            </g>
          ))}
        </svg>

        {activePoint && (
          <div
            className="chart-tooltip"
            style={{
              left: `${(activePoint.x / width) * 100}%`,
              top: `${Math.max(8, (activePoint.y / height) * 100 - 16)}%`,
            }}
          >
            <strong>{activePoint.label}</strong>
            <span>{activePoint.total} {activePoint.total === 1 ? 'atividade' : 'atividades'}</span>
            {activePoint.success > 0 && <small>{activePoint.success} concluídas</small>}
          </div>
        )}
      </div>

      {totalInRange === 0 && (
        <p className="chart-empty-hint">
          As suas buscas, análises de compatibilidade e rascunhos aparecerão aqui automaticamente.
        </p>
      )}
    </div>
  );
}
