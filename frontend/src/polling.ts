import { useEffect, useRef, useState } from 'react';

import { endpoints } from './api';

import type { NexusActivity, NexusStatus } from './domain';



export type DashboardSnapshot = { status: NexusStatus; activities: NexusActivity[] };

export function useDashboardPolling() {

  const [data, setData] = useState<DashboardSnapshot | null>(null);
  const dataRef = useRef(data);

  const [loading, setLoading] = useState(true);

  const [error, setError] = useState('');

  const [updatedAt, setUpdatedAt] = useState<number | null>(null);



  useEffect(() => {

    let stopped = false;

    let timer = 0;

    let failures = 0;

    const base = 15_000;

    const schedule = (delay: number) => { if (!stopped && !document.hidden) timer = window.setTimeout(load, delay); };

    const load = async () => {

      if (stopped || document.hidden) return;

      try {

        const [status, activityPage] = await Promise.all([endpoints.status(), endpoints.activities('?limit=10')]);

        if (stopped) return;

        setData({ status, activities: activityPage.items });
        dataRef.current = { status, activities: activityPage.items };

        setUpdatedAt(Date.now()); setError(''); failures = 0; setLoading(false);

        schedule(base);

      } catch {

        if (stopped) return;

        failures += 1; setError('Não foi possível atualizar o painel agora.'); setLoading(false);

        schedule(Math.min(base * (2 ** failures), 120_000));

      }

    };

    const onVisibility = () => {

      window.clearTimeout(timer);

      if (!document.hidden) { setLoading((current) => current && !dataRef.current); void load(); }

    };

    document.addEventListener('visibilitychange', onVisibility);

    if (!document.hidden) void load();

    return () => { stopped = true; window.clearTimeout(timer); document.removeEventListener('visibilitychange', onVisibility); };

    // The dashboard owns one polling lifecycle; visibility changes trigger its own refresh.

  }, []);

  return { data, loading, error, updatedAt };

}

