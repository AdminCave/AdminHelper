<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import {
    loadAlertLog,
    loadAlerts,
    monitoringAlerts,
    monitoringChecks,
    monitoringLists,
    monitoringLog,
    monitoringServers,
  } from '$lib/stores/monitoring';
  import { formatCheckTime } from '$lib/models/monitoring';
  import type { AlertLogEntry } from '$lib/api/types';
  import { onMount } from 'svelte';
  import { ScrollText } from '@lucide/svelte';
  import Button from '../ui/Button.svelte';
  import Callout from '../ui/Callout.svelte';
  import Dot from '../ui/Dot.svelte';
  import Panel from '../ui/Panel.svelte';
  import { t } from '$lib/i18n';

  // An entry only carries ids: the names come from what the other tabs loaded, an id nothing
  // resolves (a deleted check or rule) shows shortened (R-2076).
  const shortId = (id: string): string => (id.length > 8 ? `${id.slice(0, 8)}…` : id);

  onMount(() => {
    if (!$monitoringLists.alerts.loaded) void loadAlerts();
  });

  function subject(entry: AlertLogEntry): { check: string; server: string | null; rule: string } {
    const check = $monitoringChecks.find((c) => c.id === entry.checkId);
    const serverId = check?.serverId ?? null;
    const server = serverId ? $monitoringServers.find((s) => s.id === serverId) : undefined;
    const rule = $monitoringAlerts.find((r) => r.id === entry.alertRuleId);
    return {
      check: check?.name || shortId(entry.checkId),
      server: serverId ? server?.name || shortId(serverId) : null,
      rule: rule?.name || shortId(entry.alertRuleId),
    };
  }
</script>

<Panel title={$t('monitoring.log.title')} icon={ScrollText} pad={0}>
  <div class="mon-alert-log" id="monAlertLog">
    {#if $monitoringLists.log.error}
      <div class="mon-list-error" role="alert">
        <Callout tone="danger">
          {$t('error.monitoring', { message: $monitoringLists.log.error })}
          {#snippet action()}
            <Button size="sm" variant="secondary" onclick={() => void loadAlertLog()}
              >{$t('action.retry')}</Button
            >
          {/snippet}
        </Callout>
      </div>
    {/if}
    {#if !$monitoringLists.log.loaded && !$monitoringLists.log.error}
      <div class="mon-empty">{$t('monitoring.lists.loading')}</div>
    {:else if $monitoringLog.length === 0}
      {#if !$monitoringLists.log.error}<div class="mon-empty">
          {$t('monitoring.log.empty')}
        </div>{/if}
    {:else}
      {#each $monitoringLog as entry (entry.id)}
        {@const about = subject(entry)}
        <div class="mon-log-entry">
          <span class="mon-log-time">{formatCheckTime(entry.sentAt)}</span>
          <span class="mon-log-subject">
            <span class="mon-log-check">{about.check}</span>
            {#if about.server}· <span class="mon-log-server">{about.server}</span>{/if}
            · <span class="mon-log-rule">{$t('monitoring.log.rule')}: {about.rule}</span>
          </span>
          <Dot st={entry.newStatus} size={7} />
          <span class="mon-log-transition">{entry.oldStatus} → {entry.newStatus}</span>
          <span class="mon-log-result" class:failed={!entry.success}>
            {entry.success ? '✓' : '✗'}
          </span>
          <span class="mon-log-error">{entry.error || ''}</span>
        </div>
      {/each}
    {/if}
  </div>
</Panel>

<style>
  .mon-list-error {
    margin-bottom: 14px;
  }
  .mon-log-entry {
    display: grid;
    grid-template-columns: auto minmax(160px, 1.2fr) 12px minmax(130px, auto) auto 1fr;
    align-items: center;
    gap: 12px;
    padding: 11px 16px;
    border-top: 1px solid var(--border-faint);
    font-size: 13px;
  }
  .mon-log-entry:first-child {
    border-top: none;
  }
  .mon-log-time {
    color: var(--text-subtle);
    font-family: var(--font-mono);
    font-size: 12px;
    white-space: nowrap;
  }
  .mon-log-subject {
    overflow: hidden;
    color: var(--text-muted);
    font-size: 12px;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .mon-log-check {
    color: var(--text-strong);
    font-weight: 600;
  }
  .mon-log-transition {
    color: var(--text-strong);
    font-weight: 600;
  }
  .mon-log-result {
    color: var(--success);
    font-weight: 700;
  }
  .mon-log-result.failed {
    color: var(--danger);
  }
  .mon-log-error {
    overflow: hidden;
    color: var(--text-muted);
    font-size: 12px;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
