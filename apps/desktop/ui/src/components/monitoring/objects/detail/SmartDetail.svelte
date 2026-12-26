<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // What a disk says of itself (R-1537): its own verdict, the temperature with the thresholds it
  // was rated against, the hours, and the counters of its kind. Display only: the check rates.
  import MetaList from '../../../ui/MetaList.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { currentLocale, t } from '$lib/i18n';
  import { diskOf, type SmartDisk } from '$lib/models/checkDetails';
  import { formatValue, statusLabel, thresholdText } from '$lib/models/monitorObjects';
  import { spanText } from '$lib/models/monitoringText';

  interface Props {
    object: MonitorObject;
    /** state.details of the object's check. */
    details: unknown;
  }

  let { object, details }: Props = $props();

  // The names the checker gives the bits of the NVMe critical warning (smart.py); spelled out:
  // the i18n "no unused keys" guard only sees quoted keys.
  const WARNING_KEY = new Map<string, string>([
    ['spare_capacity_below_threshold', 'monitoring.smart.warning.spare'],
    ['temperature_above_threshold', 'monitoring.smart.warning.temperature'],
    ['nvm_subsystem_reliability_degraded', 'monitoring.smart.warning.reliability'],
    ['media_read_only', 'monitoring.smart.warning.readOnly'],
    ['volatile_memory_backup_failed', 'monitoring.smart.warning.backup'],
    ['persistent_memory_region_unreliable', 'monitoring.smart.warning.persistent'],
  ]);

  const DAY_H = 24;

  const disk = $derived(diskOf(object, details));

  // A disk the agent left asleep keeps its last read values (R-1569); this says from when.
  const asleep = $derived.by(() => {
    if (!disk?.standby) return null;
    const read = disk.read_at ? new Date(disk.read_at) : null;
    if (!read || Number.isNaN(read.getTime())) return $t('monitoring.smart.asleepNever');
    const time = read.toLocaleString(currentLocale(), { dateStyle: 'short', timeStyle: 'short' });
    return $t('monitoring.smart.asleepSince', { time });
  });

  function amount(value: number | undefined, unit: string | null = null): string {
    return value === undefined
      ? statusLabel($t, 'not_collected')
      : formatValue($t, { value, unit });
  }

  function verdict(d: SmartDisk): string {
    if (typeof d.smart_passed !== 'boolean') return $t('monitoring.smart.verdict.none');
    return $t(
      d.smart_passed ? 'monitoring.smart.verdict.passed' : 'monitoring.smart.verdict.failed',
    );
  }

  // smartctl reports 0 for a temperature or a power-on time the disk does not name.
  function temperature(d: SmartDisk): string {
    const value = amount(d.temp_c || undefined, '°C');
    const threshold = thresholdText($t, {
      warn: d.temp_warn ?? null,
      crit: d.temp_crit ?? null,
      below: false,
    });
    return threshold ? `${value} (${threshold})` : value;
  }

  function hours(d: SmartDisk): string {
    const h = d.power_on_hours || undefined;
    const value = amount(h, 'h');
    return h !== undefined && h >= 2 * DAY_H ? `${value} (${spanText($t, h * 3600)})` : value;
  }

  function warnings(d: SmartDisk): string {
    const names = (d.critical_warning_bits ?? []).map((name) => {
      const key = WARNING_KEY.get(name);
      return key ? $t(key) : name;
    });
    return names.length === 0 ? $t('monitoring.smart.warning.none') : names.join(' · ');
  }

  function rowsOf(d: SmartDisk): { key: string; value: string; mono: false }[] {
    const rows: [string, string][] = [
      [$t('monitoring.smart.verdict'), verdict(d)],
      [$t('monitoring.smart.temperature'), temperature(d)],
      [$t('monitoring.smart.hours'), hours(d)],
    ];
    if (d.kind) rows.unshift([$t('monitoring.smart.kind'), d.kind]);
    if (d.protocol === 'NVMe') {
      rows.push(
        [$t('monitoring.smart.spare'), amount(d.available_spare_pct, '%')],
        [$t('monitoring.smart.wear'), amount(d.percentage_used, '%')],
        [$t('monitoring.smart.mediaErrors'), amount(d.media_errors)],
        [$t('monitoring.smart.warnings'), warnings(d)],
      );
    } else {
      rows.push(
        [$t('monitoring.smart.reallocated'), amount(d.reallocated_sectors)],
        [$t('monitoring.smart.pending'), amount(d.pending_sectors)],
        [$t('monitoring.smart.uncorrectable'), amount(d.reported_uncorrect)],
        [$t('monitoring.smart.crc'), amount(d.udma_crc_errors)],
      );
    }
    return rows.map(([key, value]) => ({ key, value, mono: false }));
  }
</script>

{#if !disk}
  <p class="muted">{statusLabel($t, 'not_collected')}</p>
{:else}
  {#if asleep}<p class="note">{asleep}</p>{/if}
  <!-- A disk that slept since the agent started has no values yet. -->
  {#if !disk.standby || disk.read_at}<MetaList rows={rowsOf(disk)} />{/if}
{/if}

<style>
  .muted,
  .note {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-subtle);
  }
  .note {
    margin-bottom: var(--space-2);
    color: var(--text-muted);
  }
</style>
