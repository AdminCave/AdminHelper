<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The cross view "Backups" (R-1534, R-1535, R-1536): the guests of all Proxmox hosts, grouped
  // by cluster or server, the group with the worst guest first. The summary counts the states
  // and filters by them. Guests that are excluded or stopped are not rated: they stay in the
  // list, grey and last in their group.
  import Badge from '../../ui/Badge.svelte';
  import Dot from '../../ui/Dot.svelte';
  import EmptyState from '../../ui/EmptyState.svelte';
  import Pill from '../../ui/Pill.svelte';
  import Segmented from '../../ui/Segmented.svelte';
  import ServerLink from '../cross/ServerLink.svelte';
  import ExceptionButton from '../objects/ExceptionButton.svelte';
  import StatusBadge from '../objects/StatusBadge.svelte';
  import FleetTable, { type FleetColumn } from './FleetTable.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { currentLocale, t } from '$lib/i18n';
  import {
    BACKUP_STATES,
    NEVER,
    backupCounts,
    backupNotes,
    backupRows,
    lastBackup,
    type BackupRow,
    type BackupState,
  } from '$lib/models/monitorBackups';
  import {
    STATUS_ORDER,
    badSinceText,
    exceptionMark,
    objectId,
    sinceText,
    statusLabel,
    statusRank,
    thresholdText,
  } from '$lib/models/monitorObjects';
  import {
    backupErrorText,
    backupStorageText,
    backupVerifyText,
    epochAgeText,
  } from '$lib/models/monitoringText';
  import {
    NO_SERVER,
    backupFilter,
    byText,
    monitorFleet,
    objectTie,
    serverKey,
    serverText,
    setBackupFilter,
  } from '$lib/stores/monitorFleet';
  import { monitoringChecks, openServerPage } from '$lib/stores/monitoring';

  interface Props {
    /** The time "seit" counts from. */
    clock: Date;
    /** The id of the object the drawer shows. */
    selected: string | null;
    onOpen: (o: MonitorObject, opener: HTMLElement | null) => void;
    onAdd: (o: MonitorObject) => void;
    pageSize: number;
  }

  let { clock, selected, onOpen, onAdd, pageSize }: Props = $props();

  const rows = $derived(backupRows($monitorFleet.objects, $monitoringChecks));
  const counts = $derived(backupCounts(rows));
  const notes = $derived(backupNotes($monitoringChecks, $monitorFleet.objects));
  const shown = $derived(
    $backupFilter === '' ? rows : rows.filter((r) => r.state === $backupFilter),
  );
  // "Unknown" is rare: it shows only while a guest is.
  const options = $derived([
    { value: '', label: $t('monitoring.backups.all', { count: rows.length }) },
    ...BACKUP_STATES.filter(
      (s) => s !== 'unknown' || counts.unknown > 0 || $backupFilter === 'unknown',
    ).map((s) => ({ value: s, label: `${$t(`monitoring.backups.state.${s}`)} ${counts[s]}` })),
  ]);
  const open = $derived(
    rows.find((r) => r.objects.some((o) => objectId(o) === selected))?.key ?? null,
  );

  const unrated = (r: BackupRow): boolean => r.state === 'excluded' || r.state === 'stopped';

  const group = (r: BackupRow): string =>
    r.cluster === null
      ? $serverText(serverKey(r.object))
      : $t('monitoring.backups.cluster', { name: r.cluster });

  const servers = (r: BackupRow): string[] =>
    [...new Set(r.objects.map(serverKey))].sort((a, b) => $byText($serverText(a), $serverText(b)));

  // A guest nobody backs up often has no job or a failed one: the cause goes with the reason.
  function cause(r: BackupRow): string | null {
    if (unrated(r) || !r.backup) return null;
    const jobless = r.state !== 'ok' && r.backup.backupJobs?.length === 0;
    return (
      [jobless ? $t('monitoring.proxmox.noJob') : null, backupErrorText($t, r.backup)]
        .filter(Boolean)
        .join(' · ') || null
    );
  }

  function when(r: BackupRow): { ago: string; at?: string } {
    const ts = lastBackup(r);
    if (ts === NEVER) return { ago: $t('monitoring.backups.never') };
    const ago = ts === null ? null : epochAgeText($t, ts);
    if (ts === null || ago === null) return { ago: '–' };
    const at = new Date(ts * 1000).toLocaleString(currentLocale(), {
      dateStyle: 'short',
      timeStyle: 'short',
    });
    return { ago, at };
  }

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
      label: $t('monitoring.backups.col.guest'),
      sort: (r) => r.object.name,
      cell: name,
      opens: true,
    },
    { key: 'last', label: $t('monitoring.backups.col.last'), sort: lastBackup, cell: last },
    {
      key: 'storage',
      label: $t('monitoring.backups.col.storage'),
      sort: (r) => r.backup?.backupSize ?? null,
      first: 'desc',
      cell: storage,
    },
    {
      key: 'verify',
      label: $t('monitoring.backups.col.verify'),
      sort: (r) => (r.backup?.backupVerify ? backupVerifyText($t, r.backup.backupVerify) : null),
      cell: verify,
    },
    {
      key: 'server',
      label: $t('monitoring.backups.col.servers'),
      sort: (r) => $serverText(servers(r)[0]),
      cell: reporting,
    },
    { key: 'actions', label: $t('monitoring.fleet.col.actions'), cell: actions },
  ] satisfies FleetColumn<BackupRow>[]);
</script>

{#snippet link(key: string)}
  <ServerLink name={$serverText(key)} serverKey={key} onOpen={openServerPage} />
{/snippet}
{#snippet state(r: BackupRow)}
  {#if unrated(r)}
    <Badge>{$t(`monitoring.backups.badge.${r.state}`)}</Badge>
  {:else}<StatusBadge object={r.object} />{/if}
{/snippet}
{#snippet reason(r: BackupRow)}
  {@const o = r.object}
  {@const why = cause(r)}
  <span class="backup-reason">
    {#if r.state !== 'excluded'}
      {[unrated(r) ? null : o.reason, sinceText($t, o.since, clock), badSinceText($t, o, clock)]
        .filter(Boolean)
        .join(' · ')}
    {/if}
    {#if why}<span class="backup-sub">{why}</span>{/if}
    {#if o.exception}<span class="backup-sub">{exceptionMark($t, o.exception)}</span>{/if}
  </span>
{/snippet}
{#snippet name(r: BackupRow)}{r.object.name}{/snippet}
{#snippet last(r: BackupRow)}
  {@const text = when(r)}
  {@const age = r.object.metrics.find((m) => m.key === 'age')}
  {@const limit = age ? thresholdText($t, age) : null}
  <span class="backup-value">
    {#if age?.status && age.status !== 'ok'}<Dot
        st={age.status}
        size={6}
        label={statusLabel($t, age.status)}
      />{/if}
    {text.ago}
  </span>
  {#if text.at}<span class="backup-line">{text.at}</span>{/if}
  {#if limit}<span class="backup-line">{limit} {age?.unit}</span>{/if}
{/snippet}
{#snippet storage(r: BackupRow)}
  <span class="backup-value">{(r.backup && backupStorageText(r.backup)) ?? '–'}</span>
{/snippet}
{#snippet verify(r: BackupRow)}
  {@const v = r.backup?.backupVerify}
  {#if v}
    <Pill tone={v === 'ok' ? 'ok' : v === 'failed' ? 'crit' : 'muted'}
      >{backupVerifyText($t, v)}</Pill
    >
  {:else}–{/if}
{/snippet}
{#snippet reporting(r: BackupRow)}
  <span class="backup-servers">
    {#each servers(r) as key (key)}{@render link(key)}{/each}
  </span>
{/snippet}
{#snippet actions(r: BackupRow)}<ExceptionButton object={r.object} {onAdd} />{/snippet}

{#if notes.length > 0}
  <ul class="backup-notes" aria-label={$t('monitoring.backups.notes')}>
    {#each notes as { check, text } (check.id)}
      <li>
        <Dot
          st={check.state?.status ?? 'unknown'}
          label={statusLabel($t, check.state?.status ?? 'unknown')}
        />
        {@render link(check.serverId ?? NO_SERVER)}
        <span>{$t(text)}</span>
      </li>
    {/each}
  </ul>
{/if}
{#if rows.length > 0}
  <div class="backup-filter">
    <Segmented
      label={$t('monitoring.backups.filter')}
      value={$backupFilter}
      {options}
      onChange={(v) => setBackupFilter(v as BackupState | '')}
    />
  </div>
  {#if shown.length === 0}
    <EmptyState description={$t('monitoring.fleet.noMatch')} />
  {:else}
    <FleetTable
      name="cross-backups"
      label={$t('monitoring.cross.view.backups')}
      rows={shown}
      {columns}
      rowKey={(r) => r.key}
      initial={{ key: 'state', dir: 'asc' }}
      tie={(a, b) => $objectTie(a.object, b.object)}
      hidden={unrated}
      status={(r) => STATUS_ORDER[statusRank(r.object.status)]}
      {group}
      {pageSize}
      filter={$backupFilter}
      selected={open}
      onOpen={(r, opener) => onOpen(r.object, opener)}
    />
  {/if}
{:else if notes.length === 0}
  <EmptyState description={$t('monitoring.cross.empty.backups')} />
{/if}

<style>
  .backup-notes {
    display: grid;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: var(--text-sm);
  }
  .backup-notes li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }
  /* The summary scrolls in its own box on a phone, never the page. */
  .backup-filter {
    max-width: 100%;
    padding: 2px;
    overflow-x: auto;
  }
  .backup-reason {
    display: block;
    min-width: 180px;
    max-width: 360px;
  }
  .backup-sub {
    display: block;
    font-size: var(--text-xs);
  }
  .backup-value {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    white-space: nowrap;
  }
  .backup-line {
    display: block;
    color: var(--text-muted);
    font-size: var(--text-xs);
    white-space: nowrap;
  }
  .backup-servers {
    display: flex;
    flex-wrap: wrap;
    gap: 0 var(--space-2);
    max-width: 220px;
  }
</style>
