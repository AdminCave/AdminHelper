<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The processes that use the most CPU or memory. The agent collects them only under load, so
  // there are none to name on a quiet server; a load the damping still holds back shows none
  // either, rather than a list of suspects beside a green state. Display only: the check rates.
  import type { MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import { resourceDetails } from '$lib/models/checkDetails';
  import { formatValue, statusLabel } from '$lib/models/monitorObjects';
  import { bytesText } from '$lib/models/monitoringText';

  interface Props {
    object: MonitorObject;
    /** state.details of the object's check. */
    details: unknown;
  }

  let { object, details }: Props = $props();

  const cpu = $derived(object.kind === 'cpu');
  const rows = $derived.by(() => {
    const top = resourceDetails(details)?.top_processes;
    return cpu
      ? top?.cpu?.map((p) => ({
          pid: p.pid,
          name: p.name,
          used: formatValue($t, { value: Math.round(p.cpu_pct * 10) / 10, unit: '%' }),
        }))
      : top?.memory?.map((p) => ({ pid: p.pid, name: p.name, used: bytesText(p.rss) }));
  });
</script>

{#if object.status === 'ok'}
  <p class="muted">{$t('monitoring.objects.process.onlyUnderLoad')}</p>
{:else if !rows || rows.length === 0}
  <p class="muted">{statusLabel($t, 'not_collected')}</p>
{:else}
  <table class="tbl">
    <thead>
      <tr>
        <th scope="col">{$t('monitoring.live.top.process')}</th>
        <th scope="col" class="num">PID</th>
        <th scope="col" class="num">{cpu ? 'CPU' : 'RAM'}</th>
      </tr>
    </thead>
    <tbody>
      {#each rows as p (p.pid)}
        <tr>
          <td class="mono">{p.name}</td>
          <td class="num">{p.pid}</td>
          <td class="num">{p.used}</td>
        </tr>
      {/each}
    </tbody>
  </table>
{/if}

<style>
  .muted {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-subtle);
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
