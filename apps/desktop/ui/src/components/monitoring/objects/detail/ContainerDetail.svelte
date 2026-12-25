<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // What docker says of a container beyond the values and attributes the object carries (state,
  // restarts, image, compose project): why it is not fine, its compose service, its ports and
  // how long it runs. Display only: the check rates.
  import MetaList from '../../../ui/MetaList.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import { containerDetails, type DockerContainer } from '$lib/models/checkDetails';
  import { statusLabel } from '$lib/models/monitorObjects';
  import { spanText } from '$lib/models/monitoringText';

  interface Props {
    object: MonitorObject;
    /** state.details of the object's check. */
    details: unknown;
  }

  let { object, details }: Props = $props();

  // Spelled out: the i18n "no unused keys" guard only sees quoted keys.
  const REASON_KEY = new Map<string, string>([
    ['oom', 'monitoring.docker.reason.oom'],
    ['start_failed', 'monitoring.docker.reason.start_failed'],
    ['restarting', 'monitoring.docker.reason.restarting'],
    ['dead', 'monitoring.docker.reason.dead'],
    ['unhealthy', 'monitoring.docker.reason.unhealthy'],
    ['paused', 'monitoring.docker.reason.paused'],
    ['created', 'monitoring.docker.reason.created'],
    ['stopped', 'monitoring.docker.reason.stopped'],
    ['unknown_state', 'monitoring.docker.reason.unknown_state'],
  ]);

  const container = $derived(
    containerDetails(details)?.containers?.find((c) => c.name === object.name),
  );

  function reasonText(c: DockerContainer, reason: string): string {
    const exit = /^exit:(-?\d+)$/.exec(reason);
    if (exit) return $t('monitoring.docker.reason.exit', { code: exit[1] });
    if (reason === 'restarted' && typeof c.restart_count === 'number')
      return $t('monitoring.docker.reason.restarted', { count: c.restart_count });
    // A code this UI does not know yet (a newer server) still says something.
    return $t(REASON_KEY.get(reason) ?? 'monitoring.docker.reason.other', { state: c.state });
  }

  function rowsOf(c: DockerContainer): { key: string; value: string; mono?: boolean }[] {
    const rows: { key: string; value: string; mono?: boolean }[] = [];
    if (c.reason)
      rows.push({
        key: $t('monitoring.objects.container.reason'),
        value: reasonText(c, c.reason),
        mono: false,
      });
    if (c.state === 'running' && c.started_at !== undefined)
      rows.push({
        key: $t('monitoring.objects.container.uptime'),
        value: spanText($t, Date.now() / 1000 - c.started_at),
        mono: false,
      });
    if (c.compose_service)
      rows.push({ key: $t('monitoring.objects.container.service'), value: c.compose_service });
    if (c.ports?.length)
      rows.push({ key: $t('monitoring.docker.ports'), value: c.ports.join(', ') });
    return rows;
  }

  const rows = $derived(container ? rowsOf(container) : []);
</script>

{#if !container}
  <p class="muted">{statusLabel($t, 'not_collected')}</p>
{:else if rows.length === 0}
  <p class="muted">{$t('monitoring.objects.container.nothingMore')}</p>
{:else}
  <MetaList {rows} />
{/if}

<style>
  .muted {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-subtle);
  }
</style>
