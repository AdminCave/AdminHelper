<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { untrack } from 'svelte';
  import { errMsg } from '$lib/utils/errors';
  import { sessionStore } from '$lib/stores/session';
  import { monitoringApi } from '$lib/api/monitoring';
  import { METRICS_RASTER_MS } from '$lib/charts';
  import type { MonitorCheck, MonitoringMetricsResponse } from '$lib/api/types';
  import MonChart from '../MonChart.svelte';
  import MonCurrentValues from '../MonCurrentValues.svelte';
  import MonStatusTimeline from '../MonStatusTimeline.svelte';
  import { t } from '$lib/i18n';

  interface Props {
    check: MonitorCheck;
  }
  let { check }: Props = $props();

  const PERIODS = ['1h', '6h', '24h', '7d'] as const;
  let activePeriod = $state<(typeof PERIODS)[number]>('1h');
  // The period of the data shown: until a switch answered, the bar keeps the old data's window.
  let metricsPeriod = $state<(typeof PERIODS)[number]>('1h');
  // The check of the data shown.
  let metricsId = '';
  let metrics = $state<MonitoringMetricsResponse | null>(null);
  let loading = $state(false);
  let error = $state<string | null>(null);

  // Request generation: a fast period switch (1h -> 7d) can leave two fetches in flight, and the
  // slower one resolving last would otherwise overwrite the newer period's data — the `loading`
  // flag doesn't protect since the second request clears it before the first resolves (4.38).
  let loadGen = 0;
  // The check line hands over a new check object with every poll: the derived only passes a
  // changed id on, so a poll neither reloads nor hides the open chart (R-1977).
  const checkId = $derived(check.id);

  async function load(id: string, period: (typeof PERIODS)[number]): Promise<void> {
    const { session } = $sessionStore;
    if (!session) return;
    const gen = ++loadGen;
    loading = true;
    error = null;
    try {
      const res = await monitoringApi.fetchMetrics(session, id, period);
      if (gen !== loadGen) return;
      metrics = res;
      metricsPeriod = period;
      metricsId = id;
    } catch (err) {
      if (gen !== loadGen) return;
      // A failed reload leaves the chart of this check and period; that of another is wrong here.
      if (metrics && metricsId === id && metricsPeriod === period) return;
      error = errMsg(err);
      metrics = null;
    } finally {
      if (gen === loadGen) loading = false;
    }
  }

  $effect(() => {
    // Only the check and the period are dependencies: load() reads the session store, which
    // must not reload the chart.
    const id = checkId;
    const period = activePeriod;
    untrack(() => void load(id, period));
  });

  // The data of a period only goes stale once its grid moved on; the chart stays meanwhile.
  $effect(() => {
    const id = checkId;
    const period = activePeriod;
    // Like the page poll, a hidden window loads nothing; the next tick after that catches up.
    const timer = setInterval(() => {
      if (!document.hidden) void load(id, period);
    }, METRICS_RASTER_MS[period]);
    return () => clearInterval(timer);
  });

  function setPeriod(p: (typeof PERIODS)[number]): void {
    activePeriod = p;
  }
</script>

<div class="mon-expand-chart">
  <MonCurrentValues {metrics} />

  <div class="mon-segmented">
    {#each PERIODS as p (p)}
      <button class="mon-seg-btn" class:active={p === activePeriod} onclick={() => setPeriod(p)}>
        {p}
      </button>
    {/each}
  </div>

  {#if loading && metrics === null}
    <div class="mon-chart-loading">{$t('monitoring.detail.loading')}</div>
  {:else if error}
    <div class="mon-chart-loading">{$t('monitoring.detail.error')}</div>
  {:else}
    <MonChart {metrics} checkType={check.checkType} />
    <MonStatusTimeline statusHistory={metrics?.statusHistory} period={metricsPeriod} />
  {/if}
</div>
