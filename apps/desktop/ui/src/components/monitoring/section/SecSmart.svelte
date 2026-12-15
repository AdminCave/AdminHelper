<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import type { MonitorCheck, MonitorSmartDetails } from '$lib/api/types';
  import { worstStatus } from '$lib/models/monitoring';
  import { smartDetails } from '$lib/models/checkDetails';
  import MonSectionHeader from './MonSectionHeader.svelte';
  import MonCheckLine from './MonCheckLine.svelte';
  import { t, currentLocale } from '$lib/i18n';

  type SmartDisk = NonNullable<MonitorSmartDetails['disks']>[number];

  interface Props {
    checks: MonitorCheck[];
  }
  let { checks }: Props = $props();

  let worst = $derived(worstStatus(checks));

  function num(v: unknown, fb = 0): number {
    const n = Number(v);
    return Number.isNaN(n) ? fb : n;
  }
  function disksOf(check: MonitorCheck) {
    return smartDetails(check.state?.details)?.disks ?? [];
  }
  // A disk without a reading has no temperature (R-2080). The agent sends 0 when smartctl
  // reported none, and the checker reads 0 the same way (smart.py), so 0 is no reading here too.
  function tempOf(d: SmartDisk): number | null {
    return typeof d.temp_c === 'number' && Number.isFinite(d.temp_c) && d.temp_c > 0
      ? d.temp_c
      : null;
  }
  function maxTempOf(check: MonitorCheck): number | null {
    let max: number | null = null;
    for (const d of disksOf(check)) {
      const t = tempOf(d);
      if (t !== null && (max === null || t > max)) max = t;
    }
    return max;
  }
  function tempLevel(temp: number, warn: number, crit: number): 'ok' | 'warn' | 'crit' {
    if (temp >= crit) return 'crit';
    if (temp >= warn) return 'warn';
    return 'ok';
  }
  // 'unknown': smartctl gave no SMART verdict for the disk (R-1568), which is no pass.
  function categoryClass(cat: string): 'ok' | 'warn' | 'crit' | 'muted' {
    if (cat === 'critical') return 'crit';
    if (cat === 'warning') return 'warn';
    if (cat === 'unknown') return 'muted';
    return 'ok';
  }
  const CHIP_TEXT = { ok: 'OK', warn: 'WARN', crit: 'CRIT', muted: 'N/A' } as const;
  // A disk the agent left asleep keeps its last read values (R-1569); this line says from when.
  function asleepText(d: SmartDisk): string | null {
    if (!d.standby) return null;
    const read = d.read_at ? new Date(d.read_at) : null;
    if (!read || Number.isNaN(read.getTime())) return $t('monitoring.smart.asleepNever');
    const time = read.toLocaleString(currentLocale(), { dateStyle: 'short', timeStyle: 'short' });
    return $t('monitoring.smart.asleepSince', { time });
  }
  function smartSecondary(d: SmartDisk): string {
    const hours = num(d.power_on_hours);
    const hoursStr = hours > 0 ? `${hours.toLocaleString(currentLocale())} h` : null;
    if (d.kind === 'NVMe') {
      const parts: string[] = [];
      if (d.available_spare_pct != null) parts.push(`Spare ${d.available_spare_pct}%`);
      if (d.percentage_used != null) parts.push(`Wear ${d.percentage_used}%`);
      if (hoursStr) parts.push(hoursStr);
      return parts.join(' · ');
    }
    const parts: string[] = [];
    const realloc = num(d.reallocated_sectors);
    const pending = num(d.pending_sectors);
    if (realloc > 0) parts.push(`Realloc ${realloc}`);
    if (pending > 0) parts.push(`Pending ${pending}`);
    if (hoursStr) parts.push(hoursStr);
    return parts.join(' · ');
  }
</script>

<section class="mon-section">
  <MonSectionHeader
    icon="smart"
    title={$t('monitoring.section.smart')}
    {worst}
    count={checks.length}
  />

  <div class="mon-section-body">
    {#each checks as check (check.id)}
      {@const disks = disksOf(check)}
      {@const maxT = maxTempOf(check)}
      <MonCheckLine {check} showChart={false}>
        {#snippet label()}
          <span class="mon-line-name">{check.name}</span>
        {/snippet}
        {#snippet value()}
          {#if disks.length === 0}
            <span class="mon-line-pill">—</span>
          {:else}
            {#if maxT !== null}
              <span class="mon-line-metric">
                <span class="mon-line-num">{maxT}</span>
                <span class="mon-line-unit">°C max</span>
              </span>
            {/if}
            <span class="mon-line-pill">{disks.length} Disk{disks.length === 1 ? '' : 's'}</span>
          {/if}
        {/snippet}
        {#snippet extraBody()}
          <div class="mon-hero-bars">
            {#each disks as d (d.device)}
              {@const temp = tempOf(d)}
              {@const warn = num(d.temp_warn) || 60}
              {@const crit = num(d.temp_crit) || 70}
              {@const lvl = temp === null ? 'ok' : tempLevel(temp, warn, crit)}
              {@const cat = categoryClass(String(d.category ?? 'ok'))}
              {@const cwBits = Array.isArray(d.critical_warning_bits)
                ? (d.critical_warning_bits as string[])
                : []}
              {@const secondary = smartSecondary(d)}
              {@const asleep = asleepText(d)}
              <div class="mon-hero-bar-row">
                <span class="mon-hero-bar-label"
                  >{d.device}
                  <span class="mon-expand-muted">[{d.kind || d.protocol || 'Disk'}]</span></span
                >
                <div class="mon-hero-bar">
                  <div
                    class="mon-hero-bar-fill level-{lvl}"
                    style="width:{temp === null ? 0 : Math.min((temp / crit) * 100, 100)}%"
                  ></div>
                </div>
                <span class="mon-hero-bar-pct">{temp === null ? '—' : `${temp}°C`}</span>
                <span class="mon-chip chip-{cat}">{CHIP_TEXT[cat]}</span>
                {#if d.model}<span class="mon-hero-bar-sub">{d.model}</span>{/if}
                {#if secondary}<span class="mon-hero-bar-sub">{secondary}</span>{/if}
                {#if asleep}<span class="mon-hero-bar-sub mon-sub-asleep">{asleep}</span>{/if}
                {#if cwBits.length > 0}<span class="mon-hero-bar-sub mon-sub-crit"
                    >{cwBits.join(', ')}</span
                  >{/if}
              </div>
            {/each}
          </div>
        {/snippet}
      </MonCheckLine>
    {/each}
  </div>
</section>
