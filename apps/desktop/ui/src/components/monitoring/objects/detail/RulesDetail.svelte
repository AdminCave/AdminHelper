<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script module lang="ts">
  import type { MonitorCheckRule } from '$lib/api/types';

  export type Origin = 'catalog' | 'changed' | 'off' | 'own';
  export interface RuleRow {
    rule: MonitorCheckRule;
    origin: Origin;
  }
</script>

<script lang="ts">
  // The rules of a module's check: each with its limit, the value it was last held against and
  // what the check made of it. Nothing here compares a value with a limit: "firing" and
  // "resting" come from the check, and a run it did not rate says so.
  import Badge from '../../../ui/Badge.svelte';
  import Dot from '../../../ui/Dot.svelte';
  import type { MonitorCheck, MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import { probeDetails } from '$lib/models/checkDetails';
  import {
    STATUS_ORDER,
    ruleKey,
    ruleText,
    statusLabel,
    statusRank,
  } from '$lib/models/monitorObjects';
  import { epochAgeText, probeStatusText, valueText } from '$lib/models/monitoringText';

  interface Props {
    object: MonitorObject;
    check: MonitorCheck | undefined;
    rows: readonly RuleRow[];
    /** The keys of the rules an exception keeps out of the rating. */
    excepted: ReadonlySet<string | null>;
    /** The keys of the rules an exception rates but does not report. */
    muted: ReadonlySet<string | null>;
    /** state.details of the check. */
    details: unknown;
  }

  let { object, check, rows, excepted, muted, details }: Props = $props();

  const ORIGIN_KEY: Record<Origin, string> = {
    catalog: 'monitoring.objects.rule.origin.catalog',
    changed: 'monitoring.objects.rule.origin.changed',
    off: 'monitoring.objects.rule.origin.off',
    own: 'monitoring.objects.rule.origin.own',
  };
  type RuleState = 'ok' | 'firing' | 'resting' | 'unrated' | 'unknown';
  // Spelled out: the i18n "no unused keys" guard only sees quoted keys.
  const STATE_KEY: Record<RuleState, string> = {
    ok: 'monitoring.objects.rule.state.ok',
    firing: 'monitoring.objects.rule.state.firing',
    resting: 'monitoring.objects.rule.state.resting',
    unrated: 'monitoring.objects.rule.state.unrated',
    unknown: 'monitoring.objects.rule.state.unknown',
  };
  /** The other operators need a number (checkers/probe.py, _rule_holds). */
  const ANY_VALUE = ['eq', 'ne', 'in'];

  const look = (s: string) => STATUS_ORDER[statusRank(s)];

  const probe = $derived(probeDetails(details));
  // An exception of the whole check: the service shows none of it as rated.
  const unrated = $derived(object.exception?.effect === 'no_rating');
  const firing = $derived(new Set(probe?.firing));
  const resting = $derived(new Set(probe?.resting?.map((r) => r.key)));
  // A run without a rating keeps "firing" of the one before it, so nothing may be read from it.
  const rated = $derived(
    probe?.status === 'ok' &&
      check?.state?.status !== 'unknown' &&
      !['unknown', 'stale'].includes(object.status),
  );
  /** Older than the last run: that one measured nothing. */
  const measured = $derived(
    probe && probe.status !== 'ok' && typeof probe.measured_ts === 'number'
      ? epochAgeText($t, probe.measured_ts)
      : null,
  );

  /** Why the sensor delivered nothing. */
  const silent = $derived(
    probe?.status && probe.status !== 'ok' ? probeStatusText($t, probe.status) : null,
  );

  function stateOf({ rule, origin }: RuleRow): RuleState {
    const key = ruleKey(rule);
    if (origin === 'off' || unrated || excepted.has(key)) return 'unrated';
    if (!rated) return 'unknown';
    const { unless } = rule;
    if (resting.has(key) || (unless && probe?.values?.[unless.field] === unless.value))
      return 'resting';
    const value = probe?.values?.[rule.field] ?? null;
    if (value === null) return rule.if_absent === 'ok' ? 'ok' : 'unknown';
    if (typeof value !== 'number' && !ANY_VALUE.includes(rule.op)) return 'unknown';
    return firing.has(key) ? 'firing' : 'ok';
  }
</script>

{#if silent}<p class="note">{silent}</p>{/if}
{#if measured !== null}
  <p class="note">{$t('monitoring.objects.rule.lastMeasured', { when: measured })}</p>
{/if}
<table class="tbl">
  <tbody>
    {#each rows as r, i (i)}
      {@const out = excepted.has(ruleKey(r.rule))}
      {@const silent = muted.has(ruleKey(r.rule))}
      {@const state = stateOf(r)}
      <tr
        class:off={r.origin === 'off'}
        data-origin={r.origin}
        data-excepted={out || undefined}
        data-muted={silent || undefined}
        data-state={state}
      >
        <td class="mono">{ruleText($t, r.rule)}</td>
        <td class="now">
          <span class="value">{valueText($t, r.rule.field, probe?.values?.[r.rule.field])}</span>
          <span class="state">{$t(STATE_KEY[state])}</span>
        </td>
        <td class="level">
          <Dot st={look(r.rule.level)} size={6} />
          {statusLabel($t, r.rule.level)}
        </td>
        <td class="origin">
          {$t(ORIGIN_KEY[r.origin])}
          {#if out}<Badge>{$t('monitoring.objects.rule.excepted')}</Badge>{/if}
          {#if silent}<Badge>{$t('monitoring.objects.rule.muted')}</Badge>{/if}
        </td>
      </tr>
    {/each}
  </tbody>
</table>

<style>
  .note {
    margin: 0 0 var(--space-2);
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .tbl {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--text-sm);
  }
  .tbl td {
    padding: var(--space-1) var(--space-2) var(--space-1) 0;
    border-bottom: 1px solid var(--border-faint);
    text-align: left;
    vertical-align: middle;
  }
  .mono {
    font-family: var(--font-mono);
    overflow-wrap: anywhere;
  }
  .value {
    display: block;
    font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
  }
  .state {
    color: var(--text-subtle);
    white-space: nowrap;
  }
  .tbl tr[data-state='firing'] .state {
    font-weight: 600;
    color: var(--text-strong);
  }
  .level {
    white-space: nowrap;
  }
  .origin {
    color: var(--text-subtle);
  }
  .tbl tr.off td {
    color: var(--text-subtle);
  }
  .tbl tr.off td:not(.now) {
    text-decoration: line-through;
  }
  /* Phone: the rule on a line of its own, the rest below it. */
  @media (max-width: 760px) {
    .tbl tr {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 0 var(--space-3);
      border-bottom: 1px solid var(--border-faint);
    }
    .tbl td {
      border-bottom: 0;
    }
    .mono {
      flex-basis: 100%;
    }
    .value {
      display: inline;
    }
  }
</style>
