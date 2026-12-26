<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // When a mount is full. That is what the forecast check of the same server says, not the check
  // the mount belongs to; its thresholds are its own. Display only: the check rates.
  import MetaList from '../../../ui/MetaList.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import {
    forecastOf,
    forecasts,
    forecastText,
    type MountForecast,
  } from '$lib/models/monitorCross';
  import { formatValue, statusLabel, thresholdText } from '$lib/models/monitorObjects';
  import { monitoring } from '$lib/stores/monitoring';

  interface Props {
    object: MonitorObject;
    /** The objects the page has: they say which checks an exception stops. */
    objects: readonly MonitorObject[];
  }

  let { object, objects }: Props = $props();

  const found = $derived(forecastOf(object, forecasts($monitoring.checks, objects)));
  const outlook = $derived(found ? forecastText($t, found) : null);

  // The checker's defaults, for a check that names none (checkers/forecast.py).
  const hours = (value: unknown, fallback: number): number =>
    typeof value === 'number' ? value : fallback;

  /** Points a day: a disk fills over days, and by the hour a slow one rounds to 0. Without the
   *  sign of a rate that rounds to nothing. */
  const perDay = (rate: number): number => Math.round(rate * 24 * 10) / 10 || 0;

  function rowsOf(m: MountForecast, text: string): { key: string; value: string; mono: false }[] {
    const rows: [string, string][] = [
      [$t('monitoring.objects.forecast.outlook'), text],
      [
        $t('monitoring.objects.forecast.thresholds'),
        thresholdText($t, {
          warn: hours(m.check.config?.warn_hours, 24),
          crit: hours(m.check.config?.crit_hours, 8),
          below: true,
        }),
      ],
    ];
    if (m.rate_pp_per_hour !== undefined)
      rows.push([
        $t('monitoring.objects.forecast.rate'),
        $t('monitoring.objects.forecast.ratePerDay', {
          value: formatValue($t, { value: perDay(m.rate_pp_per_hour), unit: '' }),
        }),
      ]);
    rows.push([$t('monitoring.objects.drawer.check'), m.check.name]);
    return rows.map(([key, value]) => ({ key, value, mono: false }));
  }
</script>

{#if found && outlook !== null}
  <MetaList rows={rowsOf(found, outlook)} />
{:else}
  <p class="muted">{statusLabel($t, 'not_collected')}</p>
{/if}

<style>
  .muted {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-subtle);
  }
</style>
