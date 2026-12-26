<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The cross view "Updates" (R-1886): one row per server with what waits for it, whatever
  // reports it. The state and its reasons are those of the server's objects; a value its source
  // does not report is a dash.
  import Dot from '../../ui/Dot.svelte';
  import EmptyState from '../../ui/EmptyState.svelte';
  import ServerLink from '../cross/ServerLink.svelte';
  import ExceptionButton from '../objects/ExceptionButton.svelte';
  import StatusBadge from '../objects/StatusBadge.svelte';
  import FleetTable, { type FleetColumn } from './FleetTable.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import {
    STATUS_ORDER,
    badSinceText,
    exceptionMark,
    formatValue,
    isHidden,
    objectId,
    sinceText,
    statusLabel,
    statusRank,
    thresholdText,
  } from '$lib/models/monitorObjects';
  import { epochAgeText } from '$lib/models/monitoringText';
  import {
    updateReasons,
    updateRows,
    type UpdateRow,
    type UpdateValue,
  } from '$lib/models/monitorUpdates';
  import { monitorFleet, objectTie, serverKey, serverText } from '$lib/stores/monitorFleet';
  import { monitoringChecks, openServerPage } from '$lib/stores/monitoring';

  interface Props {
    /** The time "seit" counts from. */
    clock: Date;
    /** objectId of the open object. */
    selected: string | null;
    onOpen: (o: MonitorObject, opener: HTMLElement | null) => void;
    onAdd: (o: MonitorObject) => void;
    pageSize: number;
  }

  let { clock, selected, onOpen, onAdd, pageSize }: Props = $props();

  const rows = $derived(updateRows($monitorFleet.objects, $monitoringChecks, serverKey));
  const open = $derived(
    rows.find((r) => r.objects.some((o) => objectId(o) === selected))?.key ?? null,
  );

  const count = (v: UpdateValue | undefined) => (typeof v?.value === 'number' ? v.value : null);

  const columns = $derived([
    {
      key: 'state',
      label: $t('monitoring.fleet.col.state'),
      sort: (r) => statusRank(r.object.status),
      cell: state,
      note: reason,
    },
    {
      key: 'object',
      label: $t('monitoring.fleet.col.object'),
      sort: (r) => r.object.name,
      cell: name,
      opens: true,
    },
    {
      key: 'server',
      label: $t('monitoring.fleet.col.server'),
      sort: (r) => $serverText(r.key),
      cell: server,
    },
    {
      key: 'security',
      label: $t('monitoring.updates.col.security'),
      first: 'desc',
      numeric: true,
      sort: (r) => count(r.security),
      cell: security,
    },
    {
      key: 'pending',
      label: $t('monitoring.updates.col.pending'),
      first: 'desc',
      numeric: true,
      sort: (r) => count(r.pending),
      cell: pending,
    },
    {
      key: 'reboot',
      label: $t('monitoring.updates.col.reboot'),
      first: 'desc',
      sort: (r) => (r.reboot ? Number(r.reboot.value === 'yes') : null),
      cell: reboot,
    },
    {
      key: 'checked',
      label: $t('monitoring.updates.col.checked'),
      sort: (r) => r.checkedAt ?? null,
      cell: checked,
    },
    { key: 'actions', label: $t('monitoring.fleet.col.actions'), cell: actions },
  ] satisfies FleetColumn<UpdateRow>[]);
</script>

{#snippet state(r: UpdateRow)}<StatusBadge object={r.object} />{/snippet}
{#snippet reason(r: UpdateRow)}
  {@const o = r.object}
  <span class="updates-reason">
    {#if !isHidden(o)}
      {[...updateReasons(r), sinceText($t, o.since, clock), badSinceText($t, o, clock)]
        .filter(Boolean)
        .join(' · ')}
    {/if}
    {#each r.objects as x (objectId(x))}
      {#if x.exception}
        <span class="updates-line"
          >{x === o ? '' : `${x.name}: `}{exceptionMark($t, x.exception)}</span
        >
      {/if}
    {/each}
  </span>
{/snippet}
{#snippet name(r: UpdateRow)}{r.object.name}{/snippet}
{#snippet server(r: UpdateRow)}
  <ServerLink name={$serverText(r.key)} serverKey={r.key} onOpen={openServerPage} />
{/snippet}
{#snippet value(v: UpdateValue | undefined)}
  {#if v}
    {@const threshold = thresholdText($t, v)}
    <span class="updates-value">
      {#if v.status && v.status !== 'ok'}<Dot
          st={v.status}
          size={6}
          label={statusLabel($t, v.status)}
        />{/if}
      {formatValue($t, v)}
    </span>
    {#if threshold}<span class="updates-line">{threshold}</span>{/if}
  {:else}–{/if}
{/snippet}
{#snippet security(r: UpdateRow)}{@render value(r.security)}{/snippet}
{#snippet pending(r: UpdateRow)}{@render value(r.pending)}{/snippet}
{#snippet reboot(r: UpdateRow)}{@render value(r.reboot)}{/snippet}
{#snippet checked(r: UpdateRow)}
  <span class="updates-value"
    >{(r.checkedAt === undefined ? null : epochAgeText($t, r.checkedAt)) ?? '–'}</span
  >
{/snippet}
{#snippet actions(r: UpdateRow)}<ExceptionButton object={r.object} {onAdd} />{/snippet}

{#if rows.length === 0}
  <EmptyState description={$t('monitoring.cross.empty.updates')} />
{:else}
  <FleetTable
    name="cross-updates"
    label={$t('monitoring.cross.view.updates')}
    {rows}
    {columns}
    rowKey={(r) => r.key}
    initial={{ key: 'state', dir: 'asc' }}
    tie={(a, b) => $objectTie(a.object, b.object)}
    hidden={(r) => isHidden(r.object)}
    status={(r) => STATUS_ORDER[statusRank(r.object.status)]}
    {pageSize}
    selected={open}
    onOpen={(r, opener) => onOpen(r.object, opener)}
  />
{/if}

<style>
  .updates-reason {
    display: block;
    min-width: 180px;
    max-width: 360px;
  }
  .updates-value {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .updates-line {
    display: block;
    color: var(--text-muted);
    font-size: var(--text-xs);
    white-space: nowrap;
  }
</style>
