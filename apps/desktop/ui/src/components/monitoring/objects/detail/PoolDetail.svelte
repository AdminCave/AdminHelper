<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // What zpool says of a ZFS pool: health, fill level with the thresholds it was rated against,
  // the last scrub and the vdevs with errors. Display only: the check rates.
  import MetaList from '../../../ui/MetaList.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import { poolOf, type ZfsPool, type ZfsScrub } from '$lib/models/checkDetails';
  import { formatValue, statusLabel, thresholdText } from '$lib/models/monitorObjects';
  import { epochAgeText } from '$lib/models/monitoringText';

  interface Props {
    object: MonitorObject;
    /** state.details of the object's check. */
    details: unknown;
  }

  let { object, details }: Props = $props();

  // Spelled out: the i18n "no unused keys" guard only sees quoted keys.
  const SCRUB_KEY = new Map<string, string>([
    ['FINISHED', 'monitoring.zfs.scrub.finished'],
    ['SCANNING', 'monitoring.zfs.scrub.scanning'],
    ['PAUSED', 'monitoring.zfs.scrub.paused'],
    ['CANCELED', 'monitoring.zfs.scrub.canceled'],
  ]);

  const pool = $derived(poolOf(object, details));

  // "Scrub abgeschlossen · vor 3 Tagen · 2 Fehler"; a state this UI does not know by its name.
  function scrubText(s: ZfsScrub): string {
    const key = SCRUB_KEY.get(s.state);
    const parts = [key ? $t(key) : $t('monitoring.zfs.scrub.other', { state: s.state })];
    const age = s.end === undefined ? null : epochAgeText($t, s.end);
    if (age !== null) parts.push(age);
    if (s.errors > 0) parts.push($t('monitoring.zfs.scrubErrors', { count: s.errors }));
    return parts.join(' · ');
  }

  function used(p: ZfsPool): string {
    const value = formatValue($t, { value: p.capacityPercent, unit: '%' });
    const metric = object.metrics.find((m) => m.key === 'used');
    const threshold = metric ? thresholdText($t, metric) : '';
    return threshold ? `${value} (${threshold})` : value;
  }

  function rowsOf(p: ZfsPool): { key: string; value: string; mono: false }[] {
    const rows: [string, string][] = [
      [$t('monitoring.zfs.health'), p.health],
      [$t('monitoring.zfs.used'), used(p)],
    ];
    if (p.fragmentationPercent !== undefined)
      rows.push([
        $t('monitoring.zfs.fragmented'),
        formatValue($t, { value: p.fragmentationPercent, unit: '%' }),
      ]);
    rows.push([
      $t('monitoring.zfs.lastScrub'),
      p.scrub ? scrubText(p.scrub) : statusLabel($t, 'not_collected'),
    ]);
    return rows.map(([key, value]) => ({ key, value, mono: false }));
  }
</script>

{#if !pool}
  <p class="muted">{statusLabel($t, 'not_collected')}</p>
{:else}
  <MetaList rows={rowsOf(pool)} />
  <!-- The agent names the vdevs with errors. A pool it could not read has neither them nor a
       scrub, so "no errors" needs the scrub. -->
  {#if pool.vdevErrors?.length}
    <table class="tbl">
      <thead>
        <tr>
          <th scope="col">{$t('monitoring.zfs.vdev')}</th>
          <th scope="col" class="num">{$t('monitoring.zfs.read')}</th>
          <th scope="col" class="num">{$t('monitoring.zfs.write')}</th>
          <th scope="col" class="num">{$t('monitoring.zfs.checksum')}</th>
        </tr>
      </thead>
      <tbody>
        {#each pool.vdevErrors as v, i (i)}
          <tr>
            <th scope="row" class="mono">{v.name}</th>
            <td class="num">{formatValue($t, { value: v.read, unit: null })}</td>
            <td class="num">{formatValue($t, { value: v.write, unit: null })}</td>
            <td class="num">{formatValue($t, { value: v.checksum, unit: null })}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  {:else if pool.scrub}
    <p class="muted after">{$t('monitoring.zfs.noVdevErrors')}</p>
  {/if}
{/if}

<style>
  .muted {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-subtle);
  }
  .after,
  .tbl {
    margin-top: var(--space-3);
  }
  .tbl {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--text-sm);
  }
  .tbl th,
  .tbl td {
    padding: var(--space-1) var(--space-2) var(--space-1) 0;
    border-bottom: 1px solid var(--border-faint);
    text-align: left;
    font-weight: 500;
  }
  .tbl thead th {
    color: var(--text-muted);
  }
  .tbl .num {
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .mono {
    font-family: var(--font-mono);
    overflow-wrap: anywhere;
  }
</style>
