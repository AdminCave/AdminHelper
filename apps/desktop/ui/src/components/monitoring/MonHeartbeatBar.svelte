<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { onDestroy, untrack } from 'svelte';
  import { sessionStore } from '$lib/stores/session';
  import { monitoringApi } from '$lib/api/monitoring';
  import { METRICS_RASTER_MS } from '$lib/charts';
  import type { MonitoringMetricSeries } from '$lib/api/types';
  import MonStatusTimeline from './MonStatusTimeline.svelte';

  // Availability bar for a server's agent_ping check (Uptime-Kuma-style):
  // lazily loads the status timeline when scrolled into view — same pattern
  // as MonSparkline, one metrics request per visible bar.
  interface Props {
    checkId: string;
    period?: '1h' | '6h' | '24h' | '7d';
  }
  let { checkId, period = '24h' }: Props = $props();

  let host: HTMLDivElement | null = $state(null);
  let history = $state<MonitoringMetricSeries[] | null>(null);
  let loaded = $state(false);
  let observer: IntersectionObserver | null = null;
  // The pages hand the props over from stores that emit with every poll: deriveds only pass a
  // changed check or period on, so a poll neither empties nor reloads the bar (R-1977).
  const shownId = $derived(checkId);
  const shownPeriod = $derived(period);
  let historyOf: string | null = null;
  // Without an observer (unreachable in a browser) the element counts as in view.
  let inView = true;
  // Generation: an answer for the check or period before must not land over the newer one.
  let gen = 0;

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
      history = res.statusHistory ?? null;
      historyOf = id;
    } catch {
      // The availability bar is allowed to fail — it keeps what it had.
    }
  }

  $effect(() => {
    // Until the answer the bar keeps its timeline, unless that belongs to another check.
    const id = shownId;
    void shownPeriod;
    gen++;
    loaded = false;
    if (historyOf !== id) history = null;
    observer?.disconnect();
    observer = null;
    inView = true;

    if (!host) return;
    if (!('IntersectionObserver' in window)) {
      // untrack: load() reads `loaded`/$sessionStore — called synchronously
      // inside this effect, those reads would register as dependencies and
      // loop the effect (effect_update_depth_exceeded).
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
</script>

<div class="mon-heartbeat" bind:this={host}>
  <MonStatusTimeline statusHistory={history} period={shownPeriod} />
</div>

<style>
  .mon-heartbeat {
    min-height: 8px;
  }
</style>
