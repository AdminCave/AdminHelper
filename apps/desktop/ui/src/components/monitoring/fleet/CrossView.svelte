<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The tab "Querschnitte" (ADR 0004 §3.1, R-1886): one kind of object over all servers, worst
  // first. Each view starts with the state, its reason and since when; what else it shows is in
  // monitorCross. A row opens the drawer of the object, its exception is one click away (R-1538).
  // Backups and updates have a table of their own: one row per guest or server, not per object.
  import Dot from '../../ui/Dot.svelte';
  import EmptyState from '../../ui/EmptyState.svelte';
  import Segmented from '../../ui/Segmented.svelte';
  import ServerLink from '../cross/ServerLink.svelte';
  import ExceptionButton from '../objects/ExceptionButton.svelte';
  import Meter from '../objects/Meter.svelte';
  import StatusBadge from '../objects/StatusBadge.svelte';
  import BackupsCross from './BackupsCross.svelte';
  import FleetFrame from './FleetFrame.svelte';
  import FleetTable, { type FleetColumn } from './FleetTable.svelte';
  import UpdatesCross from './UpdatesCross.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import { CROSS, CROSS_IDS, crossRows, forecasts, type CrossId } from '$lib/models/monitorCross';
  import { expiries } from '$lib/models/monitorExpiry';
  import { expiryDaysText, expiryText } from '$lib/models/monitoringText';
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
  import {
    crossView,
    monitorFleet,
    objectTie,
    serverKey,
    serverText,
    setCrossView,
  } from '$lib/stores/monitorFleet';
  import { monitoringChecks, openServerPage } from '$lib/stores/monitoring';

  /** The time "seit" counts from; by default the moment the objects came in. */
  let { now }: { now?: Date } = $props();

  const PAGE = 150;

  const id = $derived($crossView);
  const table = $derived(id === 'backups' || id === 'updates' ? null : id);
  const spec = $derived(table && CROSS[table]);
  const context = $derived({
    t: $t,
    forecasts: forecasts($monitoringChecks, $monitorFleet.objects),
    expiries: expiries($monitoringChecks),
  });
  const rows = $derived(table ? crossRows(table, $monitorFleet.objects, context) : []);
  const cells = $derived(new Map(spec?.columns.map((c) => [c.key, c.cell])));
  const options = $derived(
    CROSS_IDS.map((value) => ({ value, label: $t(`monitoring.cross.view.${value}`) })),
  );
</script>

{#snippet state(o: MonitorObject)}<StatusBadge object={o} />{/snippet}
{#snippet name(o: MonitorObject)}{o.name}{/snippet}
{#snippet server(o: MonitorObject)}
  <ServerLink name={$serverText(serverKey(o))} serverKey={serverKey(o)} onOpen={openServerPage} />
{/snippet}

<FleetFrame {now}>
  {#snippet children({ now: clock, selected, open, except })}
    {#snippet reason(o: MonitorObject)}
      <span class="cross-reason">
        {#if !isHidden(o)}
          {[o.reason, sinceText($t, o.since, clock), badSinceText($t, o, clock)]
            .filter(Boolean)
            .join(' · ')}
        {/if}
        {#if o.exception}<span class="cross-mark">{exceptionMark($t, o.exception)}</span>{/if}
      </span>
    {/snippet}
    {#snippet value(o: MonitorObject, key: string)}
      {@const cell = cells.get(key)?.(o, context)}
      {#each cell?.metrics ?? [] as m (m.key)}
        {@const threshold = thresholdText($t, m)}
        <div class="cross-metric">
          <span class="cross-value">
            {#if m.status && m.status !== 'ok'}<Dot
                st={m.status}
                size={6}
                label={statusLabel($t, m.status)}
              />{/if}
            {#if cell?.labels}{metricLabel($t, m.key)}{/if}
            {formatValue($t, m)}
            <Meter metric={m} />
          </span>
          {#if threshold}<span class="cross-threshold">{threshold}</span>{/if}
        </div>
      {:else}
        {cell?.text}
        {#if cell?.expires !== undefined}
          {@const now = clock.getTime() / 1000}
          <span class="cross-threshold"
            >{cell.countedAt === undefined
              ? expiryText($t, cell.expires, now)
              : expiryDaysText($t, cell.expires, cell.countedAt, now)}</span
          >
        {/if}
      {/each}
    {/snippet}
    {#snippet actions(o: MonitorObject)}<ExceptionButton object={o} onAdd={except} />{/snippet}
    {@const columns = [
      {
        key: 'state',
        label: $t('monitoring.fleet.col.state'),
        sort: (o) => statusRank(o.status),
        cell: state,
        note: reason,
      },
      {
        key: 'object',
        label: $t('monitoring.fleet.col.object'),
        sort: (o) => o.name,
        cell: name,
        opens: true,
      },
      {
        key: 'server',
        label: $t('monitoring.fleet.col.server'),
        sort: (o) => (o.serverId === null ? null : $serverText(o.serverId)),
        cell: server,
      },
      ...(spec?.columns ?? []).map((c) => ({
        key: c.key,
        label: $t(c.label),
        first: c.first,
        numeric: c.numeric,
        sort: (o: MonitorObject) => c.cell(o, context).sort,
        cell: value,
      })),
      ...(spec?.exceptions
        ? [{ key: 'actions', label: $t('monitoring.fleet.col.actions'), cell: actions }]
        : []),
    ] satisfies FleetColumn<MonitorObject>[]}
    <div class="cross-switch">
      <Segmented
        label={$t('monitoring.cross.views')}
        value={id}
        {options}
        onChange={(v) => setCrossView(v as CrossId)}
      />
    </div>
    <p class="cross-hint">{$t(`monitoring.cross.hint.${id}`)}</p>
    {#if id === 'updates'}
      <UpdatesCross {clock} {selected} onOpen={open} onAdd={except} pageSize={PAGE} />
    {:else if !table}
      <BackupsCross {clock} {selected} onOpen={open} onAdd={except} pageSize={PAGE} />
    {:else if rows.length === 0}
      <EmptyState description={$t(`monitoring.cross.empty.${id}`)} />
    {:else}
      {#key id}
        <FleetTable
          name="cross-{id}"
          label={$t(`monitoring.cross.view.${id}`)}
          {rows}
          {columns}
          rowKey={objectId}
          initial={{ key: 'state', dir: 'asc' }}
          tie={$objectTie}
          hidden={isHidden}
          status={(o) => STATUS_ORDER[statusRank(o.status)]}
          pageSize={PAGE}
          {selected}
          onOpen={open}
        />
      {/key}
    {/if}
  {/snippet}
</FleetFrame>

<style>
  /* Too many views for a phone: they scroll in their own box, never the page. */
  .cross-switch {
    max-width: 100%;
    padding: 2px;
    overflow-x: auto;
  }
  .cross-hint {
    margin: 0;
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  .cross-reason {
    display: block;
    min-width: 180px;
    max-width: 360px;
  }
  .cross-mark {
    display: block;
    font-size: var(--text-xs);
  }
  .cross-metric + .cross-metric {
    margin-top: var(--space-1);
  }
  .cross-value {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .cross-threshold {
    display: block;
    color: var(--text-muted);
    font-size: var(--text-xs);
    white-space: nowrap;
  }
</style>
