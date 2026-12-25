<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The tab "Objekte" (ADR 0004 §3.1, R-1886): every object of every server in one table, worst
  // first, with filters and a search. A row opens the drawer of the object; its exception is
  // one click away (R-1538).
  import Button from '../../ui/Button.svelte';
  import EmptyState from '../../ui/EmptyState.svelte';
  import SearchField from '../../ui/SearchField.svelte';
  import Select from '../../ui/Select.svelte';
  import Switch from '../../ui/Switch.svelte';
  import ServerLink from '../cross/ServerLink.svelte';
  import ExceptionButton from '../objects/ExceptionButton.svelte';
  import StatusBadge from '../objects/StatusBadge.svelte';
  import FleetFrame from './FleetFrame.svelte';
  import FleetTable, { type FleetColumn } from './FleetTable.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { currentLocale, t } from '$lib/i18n';
  import {
    KIND_ORDER,
    STATUS_ORDER,
    attributeLabel,
    badSinceText,
    exceptionMark,
    isHidden,
    isProblem,
    kindLabel,
    objectId,
    sinceText,
    statusLabel,
    statusRank,
  } from '$lib/models/monitorObjects';
  import { monitoringServers, openServerPage } from '$lib/stores/monitoring';
  import {
    NO_FILTER,
    monitorFleet,
    objectsFilter,
    setObjectsFilter,
  } from '$lib/stores/monitorFleet';

  /** The time "seit" counts from; by default the moment the objects came in. */
  let { now }: { now?: Date } = $props();

  const uid = $props.id();
  const PAGE = 200;
  // Of a select, whose empty value is a placeholder.
  const ALL = 'all';
  const PROBLEMS = 'problems';
  // The key of the page for checks without a server.
  const NO_SERVER = '__none';

  const f = $derived($objectsFilter);
  const objects = $derived($monitorFleet.objects);

  const names = $derived(
    new Map($monitoringServers.map((s) => [s.id, s.name || s.hostname || s.id])),
  );
  function serverText(key: string): string {
    return key === NO_SERVER ? $t('monitoring.server.noServer') : (names.get(key) ?? key);
  }
  const serverKey = (o: MonitorObject): string => o.serverId ?? NO_SERVER;
  // One for all comparisons: a localeCompare with options per pair takes seconds at 10 000 rows.
  const collator = $derived.by(() => {
    void $t;
    return new Intl.Collator(currentLocale(), { numeric: true });
  });
  const byText = (a: string, b: string): number => collator.compare(a, b);

  // Only what the objects have, plus the choice: it stays in sight when its last object goes.
  const own = (values: string[], chosen: string): string[] => [
    ...new Set(chosen ? [...values, chosen] : values),
  ];
  const kinds = $derived.by(() => {
    const rank = (k: string) =>
      KIND_ORDER.includes(k) ? KIND_ORDER.indexOf(k) : KIND_ORDER.length;
    return own(
      objects.map((o) => o.kind),
      f.kind,
    )
      .sort((a, b) => rank(a) - rank(b) || byText(a, b))
      .map((value) => ({ value, label: kindLabel($t, value) }));
  });
  const servers = $derived(
    own(objects.map(serverKey), f.server)
      .map((value) => ({ value, label: serverText(value) }))
      .sort((a, b) =>
        a.value === NO_SERVER ? 1 : b.value === NO_SERVER ? -1 : byText(a.label, b.label),
      ),
  );
  const statuses = $derived([
    { value: PROBLEMS, label: $t('monitoring.fleet.problems') },
    ...STATUS_ORDER.map((value) => ({ value, label: statusLabel($t, value) })),
  ]);
  const all = $derived({ value: ALL, label: $t('monitoring.fleet.all') });

  /** What the search reads: all the row and the drawer name the object by. */
  function searchText(o: MonitorObject): string {
    return [
      o.name,
      o.key,
      o.reason,
      o.checkName,
      kindLabel($t, o.kind),
      serverText(serverKey(o)),
      ...o.attributes.map((a) => `${attributeLabel($t, a.key)} ${a.value}`),
    ]
      .join('\n')
      .toLocaleLowerCase(currentLocale());
  }

  // A hidden object has no status to filter by: an exception took its rating.
  function hasStatus(o: MonitorObject): boolean {
    if (!f.status) return true;
    if (f.status === PROBLEMS) return isProblem(o);
    return !isHidden(o) && STATUS_ORDER[statusRank(o.status)] === f.status;
  }

  const listed = $derived(f.hidden ? objects : objects.filter((o) => !isHidden(o)));
  const hiddenCount = $derived(objects.filter(isHidden).length);
  const query = $derived(f.query.trim().toLocaleLowerCase(currentLocale()));
  const rows = $derived(
    listed.filter(
      (o) =>
        (!f.kind || o.kind === f.kind) &&
        (!f.server || serverKey(o) === f.server) &&
        hasStatus(o) &&
        (!query || searchText(o).includes(query)),
    ),
  );

  const tie = (a: MonitorObject, b: MonitorObject): number =>
    byText(a.name, b.name) ||
    byText(serverText(serverKey(a)), serverText(serverKey(b))) ||
    byText(a.key, b.key);
  const chosen = (value: string): string => (value === ALL ? '' : value);
</script>

{#snippet state(o: MonitorObject)}<StatusBadge object={o} />{/snippet}
{#snippet name(o: MonitorObject)}{o.name}{/snippet}
{#snippet reason(o: MonitorObject)}
  {#if !isHidden(o)}{o.reason}{/if}
  {#if o.exception}<span class="mark">{exceptionMark($t, o.exception)}</span>{/if}
{/snippet}
{#snippet kind(o: MonitorObject)}{kindLabel($t, o.kind)}{/snippet}
{#snippet server(o: MonitorObject)}
  <ServerLink name={serverText(serverKey(o))} serverKey={serverKey(o)} onOpen={openServerPage} />
{/snippet}

<FleetFrame {now}>
  {#snippet children({ now: clock, selected, open, except })}
    {#snippet since(o: MonitorObject)}
      {@const bad = badSinceText($t, o, clock)}
      <span class="since">{sinceText($t, o.since, clock)}</span>
      {#if bad}<span class="since bad">{bad}</span>{/if}
    {/snippet}
    {#snippet actions(o: MonitorObject)}<ExceptionButton object={o} onAdd={except} />{/snippet}
    {@const columns = [
      {
        key: 'state',
        label: $t('monitoring.fleet.col.state'),
        sort: (o) => statusRank(o.status),
        cell: state,
      },
      {
        key: 'object',
        label: $t('monitoring.fleet.col.object'),
        sort: (o) => o.name,
        cell: name,
        note: reason,
        opens: true,
      },
      {
        key: 'kind',
        label: $t('monitoring.fleet.col.kind'),
        sort: (o) => kindLabel($t, o.kind),
        cell: kind,
      },
      {
        key: 'server',
        label: $t('monitoring.fleet.col.server'),
        sort: (o) => (o.serverId === null ? null : serverText(o.serverId)),
        cell: server,
      },
      {
        key: 'since',
        label: $t('monitoring.fleet.col.since'),
        sort: (o) => Date.parse(o.since) || null,
        // What just broke is the first question.
        first: 'desc',
        cell: since,
      },
      { key: 'actions', label: $t('monitoring.fleet.col.actions'), cell: actions },
    ] satisfies FleetColumn<MonitorObject>[]}
    <div class="fleet-filters">
      <label class="field" for="{uid}-kind">
        {$t('monitoring.fleet.col.kind')}
        <Select
          id="{uid}-kind"
          size="sm"
          value={f.kind || ALL}
          options={[all, ...kinds]}
          onChange={(v) => setObjectsFilter({ kind: chosen(v) })}
        />
      </label>
      <label class="field" for="{uid}-status">
        {$t('monitoring.fleet.col.state')}
        <Select
          id="{uid}-status"
          size="sm"
          value={f.status || ALL}
          options={[all, ...statuses]}
          onChange={(v) => setObjectsFilter({ status: chosen(v) })}
        />
      </label>
      <label class="field" for="{uid}-server">
        {$t('monitoring.fleet.col.server')}
        <Select
          id="{uid}-server"
          size="sm"
          value={f.server || ALL}
          options={[all, ...servers]}
          onChange={(v) => setObjectsFilter({ server: chosen(v) })}
        />
      </label>
      <div class="search">
        <SearchField
          size="sm"
          label={$t('monitoring.fleet.search')}
          placeholder={$t('monitoring.fleet.search')}
          bind:value={() => f.query, (text) => setObjectsFilter({ query: text })}
        />
      </div>
      <Switch
        size="sm"
        label={$t('monitoring.fleet.showHidden', { count: hiddenCount })}
        checked={f.hidden}
        onChange={(on) => setObjectsFilter({ hidden: on })}
      />
      <span class="count" role="status"
        >{$t('monitoring.objects.shownOf', { shown: rows.length, total: listed.length })}</span
      >
    </div>
    {#if rows.length === 0}
      <EmptyState description={$t('monitoring.fleet.noMatch')}>
        {#snippet action()}
          <Button size="sm" variant="secondary" onclick={() => setObjectsFilter(NO_FILTER)}
            >{$t('monitoring.fleet.reset')}</Button
          >
        {/snippet}
      </EmptyState>
    {:else}
      <FleetTable
        name="objects"
        label={$t('monitoring.fleet.label')}
        {rows}
        {columns}
        rowKey={objectId}
        initial={{ key: 'state', dir: 'asc' }}
        {tie}
        hidden={isHidden}
        status={(o) => STATUS_ORDER[statusRank(o.status)]}
        pageSize={PAGE}
        filter={JSON.stringify(f)}
        {selected}
        onOpen={open}
      />
    {/if}
  {/snippet}
</FleetFrame>

<style>
  .fleet-filters {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-3) var(--space-5);
  }
  .field {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  .search {
    flex: 1 1 200px;
    max-width: 320px;
  }
  .count {
    margin-left: auto;
    color: var(--text-muted);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
  }
  .mark {
    display: block;
    font-size: var(--text-xs);
  }
  .since {
    white-space: nowrap;
  }
  .since.bad {
    display: block;
    color: var(--text-muted);
    font-size: var(--text-xs);
  }
  @media (max-width: 760px) {
    .search {
      flex-basis: 100%;
      max-width: none;
    }
  }
</style>
