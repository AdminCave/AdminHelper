<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // One object in a list (ADR 0004 §2): state, name, one sentence of reason and "seit"; under
  // it the first metric with its threshold context and the exception that applies. The columns
  // sit at the same place in every row, so a list reads like a table; the stripe on the left
  // carries the state for the eye, the badge for the reader. A button: Tab reaches it, Enter
  // and Space open the drawer.
  import Badge from '../../ui/Badge.svelte';
  import Dot from '../../ui/Dot.svelte';
  import Meter from './Meter.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import {
    STATUS_ORDER,
    badSinceText,
    exceptionMark,
    formatValue,
    isHidden,
    metricLabel,
    objectId,
    sinceText,
    statusLabel,
    statusRank,
    thresholdText,
  } from '$lib/models/monitorObjects';

  type Tone = 'neutral' | 'success' | 'warning' | 'danger' | 'info';
  const TONE: Record<string, Tone> = {
    critical: 'danger',
    warning: 'warning',
    info: 'info',
    ok: 'success',
  };

  interface Props {
    object: MonitorObject;
    now: Date;
    selected?: boolean;
    onOpen?: (id: string) => void;
  }

  let { object, now, selected = false, onOpen }: Props = $props();

  const hidden = $derived(isHidden(object));
  // A status this client does not know looks like the one it ranks as.
  const shownStatus = $derived(STATUS_ORDER[statusRank(object.status)]);
  const metric = $derived(object.metrics[0]);
  const badSince = $derived(badSinceText($t, object, now));
</script>

<button
  type="button"
  class="row"
  class:is-hidden={hidden}
  class:selected
  data-key={object.key}
  data-status={hidden ? 'hidden' : shownStatus}
  aria-haspopup="dialog"
  onclick={() => onOpen?.(objectId(object))}
>
  <span class="state">
    {#if hidden}
      <Badge>{$t('monitoring.objects.hidden')}</Badge>
    {:else}
      <Badge tone={TONE[shownStatus] ?? 'neutral'} dot>{statusLabel($t, object.status)}</Badge>
    {/if}
  </span>
  <span class="name" title={object.name}>{object.name}</span>
  <span class="reason" title={object.reason}>{object.reason}</span>
  <span class="since"
    >{sinceText($t, object.since, now)}{#if badSince}<span class="bad-since"
        >{` · ${badSince}`}</span
      >{/if}</span
  >
  {#if metric}
    <span class="metric" data-metric={metric.key}>
      <span class="m-label">{metricLabel($t, metric.key)}</span>
      <Meter {metric} />
      <span class="m-value">
        {#if metric.status && metric.status !== 'ok'}<Dot st={metric.status} size={6} />{/if}
        {formatValue($t, metric)}
      </span>
      {#if metric.warn !== null || metric.crit !== null}<span class="m-threshold"
          >({thresholdText($t, metric)})</span
        >{/if}
    </span>
  {/if}
  {#if object.exception}
    <span class="exception">{exceptionMark($t, object.exception)}</span>
  {/if}
</button>

<style>
  .row {
    --stripe: transparent;
    display: grid;
    grid-template-columns: 104px minmax(140px, 220px) minmax(0, 1fr) auto;
    column-gap: var(--space-4);
    row-gap: 2px;
    align-items: baseline;
    width: 100%;
    padding: var(--space-2) var(--space-4);
    border: 0;
    border-bottom: 1px solid var(--border-faint);
    background: transparent;
    box-shadow: inset 3px 0 0 var(--stripe);
    color: var(--text);
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .row[data-status='critical'] {
    --stripe: var(--danger);
  }
  .row[data-status='warning'] {
    --stripe: var(--warning);
  }
  .row[data-status='unknown'] {
    --stripe: var(--border-strong);
  }
  .row:hover {
    background: var(--surface-hover);
  }
  .row.selected {
    background: var(--surface-active);
  }
  .row.is-hidden {
    opacity: 0.6;
  }
  .state {
    grid-column: 1;
  }
  .name {
    grid-column: 2;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 600;
    color: var(--text-strong);
  }
  .reason {
    grid-column: 3;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--text);
  }
  .since {
    grid-column: 4;
    color: var(--text-subtle);
    font-size: var(--text-sm);
    white-space: nowrap;
    text-align: right;
  }
  .metric {
    grid-column: 3 / 5;
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 2px var(--space-2);
    font-size: var(--text-sm);
  }
  .m-label {
    color: var(--text-subtle);
  }
  .m-value {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    font-family: var(--font-mono);
    color: var(--text-strong);
  }
  .m-threshold {
    font-size: var(--text-xs);
    color: var(--text-subtle);
    white-space: nowrap;
  }
  .exception {
    grid-column: 3 / 5;
    font-size: var(--text-sm);
    font-style: italic;
    color: var(--text-muted);
  }
  /* Phone: state and age on top, then name, reason and the rest under each other. */
  @media (max-width: 760px) {
    .row {
      grid-template-columns: minmax(0, 1fr) auto;
      padding: var(--space-2) var(--space-3);
    }
    .state {
      grid-column: 1;
      grid-row: 1;
    }
    .since {
      grid-column: 2;
      grid-row: 1;
    }
    .name,
    .reason,
    .metric,
    .exception {
      grid-column: 1 / -1;
    }
    .reason {
      white-space: normal;
    }
  }
</style>
