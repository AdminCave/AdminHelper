<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The list "Ausgeblendet" (R-1885; docs/features/arch-monitoring-neu-p2b.md): every exception
  // with what it does, where, why, who and how long; first those up for review, then those that
  // apply, rest and have ended. One past its end stays listed until a user ends it; one ended
  // for good, by a user or by the service once its bound value changed or went (ended_at set,
  // routers/agent.py), comes only on request. The reader's own hub mutes ("only for me") stand
  // among those that apply, though the hub keeps them (ADR §10: the list brings both together).
  // The page is for admins only (AppShell), so the actions ask no role.
  import { onMount } from 'svelte';
  import Badge from '../ui/Badge.svelte';
  import Button from '../ui/Button.svelte';
  import Callout from '../ui/Callout.svelte';
  import Checkbox from '../ui/Checkbox.svelte';
  import EmptyState from '../ui/EmptyState.svelte';
  import { confirmDialog } from '../ui/ConfirmDialog.svelte';
  import ExceptionDialog from './ExceptionDialog.svelte';
  import { monitoringApi } from '$lib/api/monitoring';
  import { notificationsApi } from '$lib/api/notifications';
  import type {
    MonitorException,
    MonitorObject,
    NotificationItem,
    NotificationServerMute,
  } from '$lib/api/types';
  import { currentLocale, t } from '$lib/i18n';
  import {
    covers,
    effectLabel,
    hiddenGroup,
    objectsText,
    reasonText,
    reviewText,
    windowEnd,
    type CoverContext,
    type HiddenGroup,
  } from '$lib/models/monitorExceptions';
  import { ruleKey, ruleText } from '$lib/models/monitorObjects';
  import { loadMonitoring, monitoring, monitoringServers } from '$lib/stores/monitoring';
  import { CENTER_PAGE, unmuteIncident, unmuteServer } from '$lib/stores/notifications';
  import { currentSession } from '$lib/stores/session';
  import { reportError, showStatus } from '$lib/stores/statusBar';
  import { errMsg, isSessionExpired } from '$lib/utils/errors';

  interface Props {
    now?: Date;
  }

  let { now }: Props = $props();

  let exceptions = $state<MonitorException[] | null>(null);
  let error = $state<string | null>(null);
  let showEnded = $state(false);
  let serverMutes = $state<NotificationServerMute[]>([]);
  let incidentMutes = $state<NotificationItem[]>([]);
  let mutesError = $state<string | null>(null);
  /** The row an action runs on; one at a time. */
  let busy = $state<string | null>(null);
  let dialog = $state<{
    anchor: MonitorObject;
    existing: MonitorException;
    rules: { key: string; text: string }[];
  } | null>(null);
  let editNote = $state<string | null>(null);
  let alive = true;

  onMount(() => {
    void load();
    return () => {
      alive = false;
    };
  });

  async function load(): Promise<void> {
    await Promise.all([loadExceptions(), loadMutes()]);
  }

  // The newest request wins: an answer that comes in after a later one started is dropped.
  let exceptionsSeq = 0;

  async function loadExceptions(): Promise<void> {
    const session = currentSession();
    if (!session) return;
    const mine = ++exceptionsSeq;
    try {
      const list = await monitoringApi.fetchExceptions(session, showEnded);
      if (!alive || mine !== exceptionsSeq) return;
      exceptions = list;
      error = null;
    } catch (err) {
      if (alive && mine === exceptionsSeq && !isSessionExpired(err)) error = errMsg(err);
    }
  }

  // An incident mute has no list of its own: the feed marks its row, the newest page of it as
  // the notification center reads it.
  async function loadMutes(): Promise<void> {
    const session = currentSession();
    if (!session) return;
    try {
      const [servers, feed] = await Promise.all([
        notificationsApi.fetchServerMutes(session),
        notificationsApi.fetchFeed(session, CENTER_PAGE),
      ]);
      if (!alive) return;
      serverMutes = servers;
      incidentMutes = feed.filter(
        (n) => n.muteSource === 'incident' && n.incidentId != null && !!n.mutedUntil,
      );
      mutesError = null;
    } catch (err) {
      if (alive && !isSessionExpired(err)) mutesError = errMsg(err);
    }
  }

  // The keys spelled out, so the check for unused ones finds them.
  const GROUPS: readonly { id: HiddenGroup; title: string; hint: string }[] = [
    {
      id: 'review',
      title: 'monitoring.hidden.group.review',
      hint: 'monitoring.hidden.groupHint.review',
    },
    {
      id: 'active',
      title: 'monitoring.hidden.group.active',
      hint: 'monitoring.hidden.groupHint.active',
    },
    {
      id: 'resting',
      title: 'monitoring.hidden.group.resting',
      hint: 'monitoring.hidden.groupHint.resting',
    },
    {
      id: 'ended',
      title: 'monitoring.hidden.group.ended',
      hint: 'monitoring.hidden.groupHint.ended',
    },
  ];
  const STATE_KEY: Readonly<Record<MonitorException['state'], string>> = {
    active: 'monitoring.hidden.state.active',
    resting: 'monitoring.hidden.state.resting',
    ended: 'monitoring.hidden.state.ended',
  };
  const groups = $derived(
    GROUPS.map((g) => ({
      ...g,
      entries: (exceptions ?? []).filter((e) => hiddenGroup(e) === g.id),
      mutes: g.id === 'active' ? serverMutes.length + incidentMutes.length : 0,
    })),
  );
  const empty = $derived(
    exceptions !== null &&
      exceptions.length === 0 &&
      serverMutes.length + incidentMutes.length === 0,
  );

  const ctx: CoverContext = {
    checkType: (id) => $monitoring.checks.find((c) => c.id === id)?.checkType,
    tags: (id) => $monitoringServers.find((s) => s.id === id)?.tags ?? [],
  };

  function checkName(id: string | null): string {
    return $monitoring.checks.find((c) => c.id === id)?.name ?? id ?? '';
  }

  function serverName(id: string | null): string {
    const s = $monitoringServers.find((x) => x.id === id);
    return s ? s.name || s.hostname || s.id : (id ?? '');
  }

  function when(iso: string): string {
    return new Date(iso).toLocaleString(currentLocale(), {
      dateStyle: 'short',
      timeStyle: 'short',
    });
  }

  function scopeText(e: MonitorException): string {
    switch (e.scopeKind) {
      case 'object':
        return $t('monitoring.hidden.scope.object', {
          pattern: e.objectPattern ?? '',
          check: checkName(e.scopeValue),
          server: serverName(e.serverId),
        });
      case 'rule':
        return $t('monitoring.hidden.scope.rule', {
          rule: e.ruleKey ?? '',
          check: checkName(e.scopeValue),
          server: serverName(e.serverId),
        });
      case 'check':
        return $t('monitoring.hidden.scope.check', {
          check: checkName(e.scopeValue),
          server: serverName(e.serverId),
        });
      case 'check_type': {
        const all = $t('monitoring.exceptions.scope.checkType', { type: e.scopeValue ?? '' });
        return e.tag === null
          ? all
          : `${all}, ${$t('monitoring.exceptions.summary.onTag', { tag: e.tag })}`;
      }
      case 'server':
        return $t('monitoring.exceptions.scope.server', { name: serverName(e.scopeValue) });
      case 'tag':
        return $t('monitoring.hidden.scope.tag', { tag: e.scopeValue ?? '' });
      case 'cluster':
        return $t('monitoring.hidden.scope.cluster', {
          pattern: e.objectPattern ?? '',
          cluster: e.scopeValue ?? '',
        });
      case 'all':
        return $t('monitoring.exceptions.scope.all');
    }
  }

  function durationText(e: MonitorException): string {
    if (e.durationKind === 'once' && e.endsAt) {
      return $t('monitoring.exceptions.summary.until', { at: when(e.endsAt) });
    }
    if (e.durationKind === 'weekly' && e.startTime && e.durationMinutes !== null) {
      return $t('monitoring.exceptions.summary.window', {
        days: e.weekdays.map((n) => $t(`monitoring.maint.day.${n}`)).join(', '),
        from: e.startTime,
        to: windowEnd(e.startTime, e.durationMinutes),
        tz: e.timezone,
      });
    }
    return $t('monitoring.exceptions.duration.permanent');
  }

  /** Who made it and when, then who changed, reviewed and ended it; one taken over from a check
   *  setting or a maintenance window has no author. */
  function trailText(e: MonitorException): string {
    const at = (iso: string | null) => (iso ? `, ${when(iso)}` : '');
    const nobody = $t('monitoring.hidden.trail.nobody');
    const parts = [
      e.origin === 'migration'
        ? $t('monitoring.hidden.trail.migrated')
        : $t('monitoring.hidden.trail.created', {
            by: e.createdBy ?? nobody,
            at: at(e.createdAt),
          }),
    ];
    if (e.updatedBy) {
      parts.push($t('monitoring.hidden.trail.changed', { by: e.updatedBy, at: at(e.updatedAt) }));
    }
    if (e.reviewedBy) {
      parts.push(
        $t('monitoring.hidden.trail.reviewed', { by: e.reviewedBy, at: at(e.reviewedAt) }),
      );
    }
    if (e.endedAt) {
      parts.push(
        $t('monitoring.hidden.trail.ended', {
          by: e.endedBy ?? nobody,
          at: at(e.endedAt),
        }),
      );
    }
    return parts.join(' · ');
  }

  function stateText(e: MonitorException): string {
    const state = $t(STATE_KEY[e.state]);
    return e.stateReason ? `${state}: ${reasonText($t, e.stateReason)}` : state;
  }

  async function act(key: string, run: () => Promise<void>): Promise<void> {
    if (busy !== null) return;
    busy = key;
    try {
      await run();
    } catch (err) {
      // A refusal (404, 409: someone else ended it) means the list is stale.
      if (isSessionExpired(err)) return;
      reportError(errMsg(err));
      void loadExceptions();
    } finally {
      busy = null;
    }
  }

  function review(e: MonitorException): Promise<void> {
    return act(e.id, async () => {
      const session = currentSession();
      if (!session) return;
      const updated = await monitoringApi.reviewException(session, e.id);
      if (!alive) return;
      exceptions = (exceptions ?? []).map((x) => (x.id === e.id ? updated : x));
      showStatus($t('monitoring.hidden.saved.reviewed'));
    });
  }

  async function end(e: MonitorException): Promise<void> {
    if (busy !== null) return;
    const yes = await confirmDialog($t('monitoring.exceptions.endConfirm'), {
      confirmLabel: $t('monitoring.exceptions.end'),
    });
    if (!yes) return;
    await act(e.id, async () => {
      const session = currentSession();
      if (!session) return;
      await monitoringApi.endException(session, e.id);
      // The checks it held run again; the objects load with the page that shows them.
      void loadMonitoring();
      showStatus($t('monitoring.exceptions.saved.ended'));
      await loadExceptions();
    });
  }

  /** The dialog starts from an object, as from the drawer: the first present one the exception
   *  takes in. A module's probe check brings its rules, as on the server page. */
  function edit(e: MonitorException): Promise<void> {
    editNote = null;
    return act(e.id, async () => {
      const session = currentSession();
      if (!session) return;
      const objects = await monitoringApi.fetchObjects(session, e.serverId ?? undefined);
      if (!alive) return;
      const anchor = objects.find((o) => o.goneAt === null && covers(e, o, ctx));
      if (!anchor) {
        editNote = e.id;
        await loadExceptions();
        return;
      }
      const check = $monitoring.checks.find((c) => c.id === anchor.checkId);
      let rules: { key: string; text: string }[] = [];
      if (check?.moduleId && check.checkType === 'probe') {
        try {
          const catalog = await monitoringApi.fetchCheckRules(session, anchor.checkId);
          rules = catalog.effective.map((r) => ({ key: ruleKey(r), text: ruleText($t, r) }));
        } catch (err) {
          if (isSessionExpired(err)) throw err;
        }
      }
      if (alive) dialog = { anchor, existing: e, rules };
    });
  }

  function closeDialog(): void {
    dialog = null;
    void loadExceptions();
  }

  function unmute(key: string, run: () => Promise<unknown>): Promise<void> {
    return act(key, async () => {
      if (await run()) await loadMutes();
    });
  }

  function toggleEnded(on: boolean): void {
    showEnded = on;
    void loadExceptions();
  }
</script>

<div class="hidden-view">
  <div class="bar">
    <Checkbox
      checked={showEnded}
      label={$t('monitoring.hidden.showEnded')}
      onChange={toggleEnded}
    />
  </div>

  {#if error}
    <Callout tone="danger" title={$t('monitoring.hidden.error')}>{error}</Callout>
  {/if}
  {#if mutesError}
    <Callout tone="warning" title={$t('monitoring.hidden.mutesError')}>{mutesError}</Callout>
  {/if}

  {#if exceptions === null && !error}
    <p class="muted">{$t('monitoring.hidden.loading')}</p>
  {:else if empty}
    <EmptyState
      title={$t('monitoring.hidden.empty.title')}
      description={$t('monitoring.hidden.empty.body')}
    />
  {/if}

  {#each groups as g (g.id)}
    {#if g.entries.length + g.mutes > 0}
      <section aria-label={$t(g.title)} data-group={g.id}>
        <h2>
          {$t(g.title)}
          <span class="count">{g.entries.length + g.mutes}</span>
        </h2>
        <p class="hint">{$t(g.hint)}</p>
        <ul>
          {#each g.entries as e (e.id)}
            <li data-id={e.id}>
              <div class="head">
                <Badge tone={e.state === 'ended' ? 'warning' : 'neutral'}>
                  {effectLabel($t, e.effect)}
                </Badge>
                <strong>{scopeText(e)}</strong>
              </div>
              <p class="line">
                {$t('monitoring.hidden.reason', {
                  reason: e.reason ?? $t('monitoring.exceptions.summary.noReason'),
                })} · {trailText(e)} · {durationText(e)}
              </p>
              {#if e.boundMetric}
                <p class="line">
                  {$t('monitoring.hidden.bound', {
                    metric: e.boundMetric,
                    value: e.boundValue === null ? '?' : String(e.boundValue),
                  })}
                </p>
              {/if}
              {#if e.condition}
                <p class="line">
                  {$t('monitoring.exceptions.summary.conditionText', {
                    object: `${e.condition.objectKey} (${checkName(e.condition.checkId)})`,
                    field: e.condition.field ?? '',
                    value: e.condition.value ?? '',
                  })}
                </p>
              {/if}
              <p class="line muted">
                {$t('monitoring.exceptions.affects', { objects: objectsText($t, e.affected) })} · {stateText(
                  e,
                )}
              </p>
              {#if e.reviewReason}
                <p class="line review">
                  {$t('monitoring.hidden.reviewLine', { reason: reviewText($t, e.reviewReason) })}
                </p>
              {/if}
              {#if editNote === e.id}
                <p class="line review" role="status">{$t('monitoring.hidden.noAnchor')}</p>
              {/if}
              {#if e.endedAt === null}
                <div class="actions">
                  {#if e.reviewReason}
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={busy !== null}
                      onclick={() => void review(e)}
                    >
                      {$t('monitoring.hidden.review')}
                    </Button>
                  {/if}
                  {#if e.affected > 0}
                    <Button
                      size="sm"
                      variant="ghost"
                      loading={busy === e.id}
                      disabled={busy !== null}
                      onclick={() => void edit(e)}
                    >
                      {$t('monitoring.hidden.edit')}
                    </Button>
                  {/if}
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy !== null}
                    onclick={() => void end(e)}
                  >
                    {$t('monitoring.exceptions.end')}
                  </Button>
                </div>
              {/if}
            </li>
          {/each}
          {#if g.id === 'active'}
            {#each serverMutes as m (m.serverId)}
              <li data-mute="server">
                <div class="head">
                  <Badge tone="info">{effectLabel($t, 'mute_me')}</Badge>
                  <strong>
                    {$t('monitoring.exceptions.scope.server', { name: serverName(m.serverId) })}
                  </strong>
                </div>
                <p class="line">
                  {$t('monitoring.exceptions.summary.until', { at: when(m.until) })}
                </p>
                <div class="actions">
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy !== null}
                    onclick={() =>
                      void unmute(`server:${m.serverId}`, () => unmuteServer(m.serverId))}
                  >
                    {$t('notifications.unmute')}
                  </Button>
                </div>
              </li>
            {/each}
            {#each incidentMutes as n (n.id)}
              <li data-mute="incident">
                <div class="head">
                  <Badge tone="info">{effectLabel($t, 'mute_me')}</Badge>
                  <strong>{$t('monitoring.hidden.incident', { title: n.title })}</strong>
                </div>
                <p class="line">
                  {$t('monitoring.exceptions.summary.until', { at: when(n.mutedUntil ?? '') })}
                </p>
                <div class="actions">
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy !== null}
                    onclick={() =>
                      void unmute(`incident:${n.incidentId}`, () =>
                        unmuteIncident(n.incidentId as number),
                      )}
                  >
                    {$t('notifications.unmute')}
                  </Button>
                </div>
              </li>
            {/each}
          {/if}
        </ul>
      </section>
    {/if}
  {/each}
</div>

{#if dialog}
  <ExceptionDialog
    anchor={dialog.anchor}
    existing={dialog.existing}
    rules={dialog.rules}
    {now}
    onClose={closeDialog}
  />
{/if}

<style>
  .hidden-view {
    display: flex;
    flex-direction: column;
    gap: var(--space-6);
  }
  .bar {
    display: flex;
    justify-content: flex-end;
  }
  h2 {
    margin: 0;
    font-size: var(--text-base);
    color: var(--text-strong);
  }
  .count {
    color: var(--text-subtle);
    font-weight: normal;
  }
  .hint {
    margin: var(--space-1) 0 var(--space-3);
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
  }
  li {
    padding: var(--space-3) var(--space-4);
    border-top: 1px solid var(--border-faint);
  }
  li:first-child {
    border-top: none;
  }
  .head {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }
  .line {
    margin: var(--space-1) 0 0;
    font-size: var(--text-sm);
  }
  .muted {
    color: var(--text-muted);
  }
  .review {
    color: var(--warning);
  }
  .actions {
    display: flex;
    gap: var(--space-2);
    margin-top: var(--space-2);
  }
</style>
