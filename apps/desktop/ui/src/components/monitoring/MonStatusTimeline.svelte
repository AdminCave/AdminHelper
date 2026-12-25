<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import type { MonitoringMetricSeries } from '$lib/api/types';
  import { t, currentLocale } from '$lib/i18n';

  interface Props {
    statusHistory: MonitoringMetricSeries[] | null | undefined;
    // The period the history was asked for: the bar then spans it up to now, and the stretches
    // without samples before the first and after the last one show as gaps (R-2081).
    period?: '1h' | '6h' | '24h' | '7d';
    // Seconds since the epoch; a prop so a test can fix the end of the window.
    now?: () => number;
  }
  let { statusHistory, period, now = () => Date.now() / 1000 }: Props = $props();

  const PERIOD_SECONDS = { '1h': 3600, '6h': 21600, '24h': 86400, '7d': 604800 } as const;

  interface Segment {
    start: number;
    end: number;
    widthPct: number;
    color: string;
    // null marks a stretch without samples.
    status: number | null;
  }

  // Semantic tokens (defined in app.css :root + :root[data-theme=light]); used inline,
  // so var() resolves live per theme — the timeline flips with the toggle, no re-render.
  const STATUS_COLORS: Record<number, string> = {
    0: 'var(--success)',
    1: 'var(--warning)',
    2: 'var(--danger)',
    3: 'var(--text-muted)',
    4: 'var(--info)',
  };
  const GAP_COLOR = 'var(--border)';
  const STATUS_KEYS: Record<number, string> = {
    0: 'monitoring.status.ok',
    1: 'monitoring.status.warning',
    2: 'monitoring.status.critical',
    3: 'monitoring.status.unknown',
    4: 'monitoring.status.info',
  };

  // Each sample stands for one grid step from its timestamp on (R-2081). The step is the
  // smallest distance between samples; a distance of more than two steps has no samples in
  // between and becomes a neutral gap. Widths are shares of the time window, not of the samples.
  let segments = $derived.by<Segment[]>(() => {
    const values = (statusHistory ?? [])[0]?.values ?? [];
    if (values.length === 0) return [];
    let step = Infinity;
    for (let i = 1; i < values.length; i++) {
      const d = values[i][0] - values[i - 1][0];
      if (d > 0 && d < step) step = d;
    }
    if (!Number.isFinite(step)) step = 60;
    const first = values[0][0];
    const last = values[values.length - 1][0] + step;
    // Without a period the window is the samples themselves; with one it ends now, and less
    // than a step of difference at either end is the grid's offset, not a gap.
    const to = period ? Math.max(now(), last) : last;
    const from = period ? Math.min(to - PERIOD_SECONDS[period], first) : first;
    const total = to - from;
    const out: Segment[] = [];
    const push = (start: number, end: number, status: number | null) => {
      const last = out[out.length - 1];
      if (last && last.status === status && last.end === start) {
        last.end = end;
        last.widthPct = ((last.end - last.start) / total) * 100;
        return;
      }
      out.push({
        start,
        end,
        widthPct: ((end - start) / total) * 100,
        color: status === null ? GAP_COLOR : (STATUS_COLORS[status] ?? STATUS_COLORS[3]),
        status,
      });
    };
    if (first - from > step) push(from, first, null);
    for (let i = 0; i < values.length; i++) {
      const ts = i === 0 && first - from <= step ? from : values[i][0];
      const next = i + 1 < values.length ? values[i + 1][0] : to - last > step ? last : to;
      const raw = Math.round(parseFloat(values[i][1]));
      const status = Number.isNaN(raw) ? 3 : raw;
      if (next - ts > 2 * step) {
        push(ts, ts + step, status);
        push(ts + step, next, null);
      } else {
        push(ts, next, status);
      }
    }
    if (to - last > step) push(last, to, null);
    return out;
  });

  function when(ts: number): string {
    return new Date(ts * 1000).toLocaleString(currentLocale(), {
      dateStyle: 'short',
      timeStyle: 'short',
    });
  }
  function labelOf(s: Segment): string {
    const state =
      s.status === null
        ? $t('monitoring.timeline.gap')
        : $t(STATUS_KEYS[s.status] ?? STATUS_KEYS[3]);
    return `${state}: ${when(s.start)} – ${when(s.end)}`;
  }
</script>

{#if segments.length > 0}
  <div class="mon-status-timeline">
    <div class="mon-timeline-bar" role="list" aria-label={$t('monitoring.timeline.label')}>
      {#each segments as s (s.start)}
        {@const label = labelOf(s)}
        <div
          class="mon-timeline-seg"
          class:mon-timeline-gap={s.status === null}
          role="listitem"
          aria-label={label}
          title={label}
          style="width: {s.widthPct}%; background-color: {s.color};"
        ></div>
      {/each}
    </div>
  </div>
{/if}
