<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { onDestroy, untrack } from 'svelte';
  import { sessionStore } from '$lib/stores/session';
  import { monitoringApi } from '$lib/api/monitoring';
  import { METRICS_RASTER_MS } from '$lib/charts';

  interface Props {
    checkId: string;
    status?: string;
    width?: number;
    height?: number;
    period?: '1h' | '6h' | '24h' | '7d';
  }
  let { checkId, status = 'ok', width = 120, height = 40, period = '1h' }: Props = $props();

  let host: HTMLDivElement | null = $state(null);
  let points = $state<number[]>([]);
  let loaded = $state(false);
  let observer: IntersectionObserver | null = null;
  // Same as MonHeartbeatBar (R-1977): deriveds only pass a changed check or period on, the
  // points stay until the answer unless they belong to another check, and a generation drops
  // an answer for the check or period before.
  const shownId = $derived(checkId);
  const shownPeriod = $derived(period);
  let pointsOf: string | null = null;
  let gen = 0;

  const STROKE: Record<string, string> = {
    ok: 'var(--success)',
    warning: 'var(--warning)',
    critical: 'var(--danger)',
    unknown: 'var(--text-muted)',
    pending: 'var(--text-muted)',
  };

  // Without an observer (unreachable in a browser) the element counts as in view.
  let inView = true;

  async function load(force = false): Promise<void> {
    if (loaded && !force) return;
    const { session } = $sessionStore;
    if (!session) return;
    loaded = true;
    const mine = ++gen;
    const id = shownId;
    try {
      const res = await monitoringApi.fetchMetrics(session, id, shownPeriod);
      if (mine !== gen) return;
      const series = (res.data ?? []).filter((s) => !(s.metric?.__name__ || '').includes('status'));
      const vals = (series[0]?.values ?? [])
        .map((v) => parseFloat(v[1]))
        .filter((n) => !Number.isNaN(n));
      // An answer without a curve empties it, as on a first load.
      points = vals.length < 2 ? [] : vals;
      pointsOf = id;
    } catch {
      // Sparkline is allowed to fail — stays empty
    }
  }

  $effect(() => {
    // load() early-returns on `loaded`, so reset that (and the observer) first.
    const id = shownId;
    void shownPeriod;
    gen++;
    loaded = false;
    if (pointsOf !== id) points = [];
    observer?.disconnect();
    observer = null;
    inView = true;

    if (!host) return;
    if (!('IntersectionObserver' in window)) {
      // untrack: load() reads `loaded`/$sessionStore — called synchronously
      // inside this effect, those reads would register as dependencies and
      // loop the effect (effect_update_depth_exceeded). Same fix as
      // MonHeartbeatBar; unreachable in practice (every browser has the
      // observer), but a trap for whoever touches this next.
      untrack(() => void load());
      return () => {
        observer?.disconnect();
        observer = null;
      };
    }
    observer = new IntersectionObserver(
      (entries) => {
        // The observer stays: the grid reload only runs while the element is in view.
        for (const e of entries) {
          inView = e.isIntersecting;
          // untrack for the same reason as the fallback path: an observer
          // implementation may fire this callback synchronously.
          if (inView) untrack(() => void load());
        }
      },
      { rootMargin: '120px' },
    );
    observer.observe(host);

    return () => {
      observer?.disconnect();
      observer = null;
    };
  });

  $effect(() => {
    const timer = setInterval(() => {
      // Like the page poll, a hidden window or an element out of view loads nothing; the
      // next tick after that catches up.
      if (loaded && inView && !document.hidden) void load(true);
    }, METRICS_RASTER_MS[shownPeriod]);
    return () => clearInterval(timer);
  });

  onDestroy(() => {
    observer?.disconnect();
    observer = null;
  });

  let path = $derived.by(() => {
    if (points.length < 2) return { line: '', area: '', min: 0, max: 0 };
    const min = Math.min(...points);
    const max = Math.max(...points);
    const range = max - min || 1;
    const n = points.length;
    const dx = width / (n - 1);
    const pad = 2;
    const h = height - pad * 2;
    const coords: string[] = [];
    for (let i = 0; i < n; i++) {
      const x = i * dx;
      const y = pad + h - ((points[i] - min) / range) * h;
      coords.push(`${x.toFixed(1)},${y.toFixed(1)}`);
    }
    const line = `M ${coords.join(' L ')}`;
    const area = `${line} L ${width},${height} L 0,${height} Z`;
    return { line, area, min, max };
  });

  let stroke = $derived(STROKE[status] ?? STROKE.ok);
  let gradId = $derived(`spark-grad-${checkId}`);
</script>

<div class="mon-spark" bind:this={host} style="width:{width}px;height:{height}px">
  {#if points.length >= 2}
    <svg viewBox="0 0 {width} {height}" {width} {height} preserveAspectRatio="none">
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color={stroke} stop-opacity="0.28" />
          <stop offset="100%" stop-color={stroke} stop-opacity="0" />
        </linearGradient>
      </defs>
      <path d={path.area} fill="url(#{gradId})" />
      <path
        d={path.line}
        fill="none"
        {stroke}
        stroke-width="1.6"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </svg>
  {:else if loaded}
    <span class="mon-spark-empty"></span>
  {/if}
</div>
