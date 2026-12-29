<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { parseServerTime } from '$lib/utils/timestamp';
  import { errMsg } from '$lib/utils/errors';
  import { onMount } from 'svelte';
  import { SvelteSet } from 'svelte/reactivity';
  import type {
    MaintenanceWindow,
    MonitorCheck,
    MonitoringTemplateFull,
    Server,
    TemplateAssignment,
    TemplateSuggestion,
  } from '$lib/api/types';
  import type { AuthSession } from '$lib/bridge/types';
  import { monitoringApi } from '$lib/api/monitoring';
  import { canRunManually, isPushOnlyCheck } from '$lib/models/monitoring';
  import { session } from '$lib/stores/session';
  import { reportError } from '$lib/stores/statusBar';
  import MonitorCheckModal from '../../monitoring/MonitorCheckModal.svelte';
  import MaintenanceModal from '../../monitoring/MaintenanceModal.svelte';
  import { Pencil, Play, Plus } from '@lucide/svelte';
  import Button from '../../ui/Button.svelte';
  import { confirmDialog } from '../../ui/ConfirmDialog.svelte';
  import Dot from '../../ui/Dot.svelte';
  import Panel from '../../ui/Panel.svelte';
  import TabLoadError from './TabLoadError.svelte';
  import Pill from '../../ui/Pill.svelte';
  import { currentLocale, t } from '$lib/i18n';

  interface Props {
    server: Server;
  }
  let { server }: Props = $props();

  let items = $state<MonitorCheck[]>([]);
  let loading = $state(false);
  // A failed load shows in the tab, not only as a toast: the empty state would claim there is nothing.
  let loadError = $state<string | null>(null);
  let modalOpen = $state(false);
  let editing = $state<MonitorCheck | null>(null);
  const running = new SvelteSet<string>();
  let assignments = $state<TemplateAssignment[]>([]);
  let maintenance = $state<MaintenanceWindow[]>([]);
  let maintModalOpen = $state(false);
  let maintEditing = $state<MaintenanceWindow | null>(null);
  let templates = $state<MonitoringTemplateFull[]>([]);
  let selectedTemplateId = $state('');
  let assignBusy = $state(false);
  let suggestions = $state<TemplateSuggestion[]>([]);
  let checkedSlugs = $state<string[]>([]);

  // A Map, not an object literal: a code such as "constructor" must not hit an
  // inherited key. Unknown codes get the general text, never the raw code.
  const REASON_KEYS = new Map<string, string>([
    ['os:linux', 'infra.monTab.reason.linux'],
    ['os:windows', 'infra.monTab.reason.windows'],
    ['subsystem:docker', 'infra.monTab.reason.docker'],
    ['subsystem:zfs', 'infra.monTab.reason.zfs'],
    ['subsystem:proxmox', 'infra.monTab.reason.proxmox'],
  ]);

  let availableTemplates = $derived(
    templates.filter((tpl) => !assignments.some((a) => a.templateId === tpl.id)),
  );
  let builtinById = $derived(new Map(templates.map((tpl) => [tpl.id, tpl.builtinSlug ?? null])));

  async function load(): Promise<void> {
    const s = $session;
    if (!s) return;
    loading = true;
    loadError = null;
    try {
      const all = await monitoringApi.fetchStatus(s);
      items = (Array.isArray(all) ? all : [])
        .filter((c) => c.serverId === server.id)
        .sort((a, b) => a.name.localeCompare(b.name));
    } catch (err) {
      loadError = errMsg(err);
    } finally {
      loading = false;
    }
  }

  function openNew(): void {
    editing = null;
    modalOpen = true;
  }
  function openEdit(c: MonitorCheck): void {
    editing = c;
    modalOpen = true;
  }

  async function onRun(c: MonitorCheck): Promise<void> {
    const s = $session;
    if (!s) return;
    running.add(c.id);
    try {
      await monitoringApi.runCheck(s, c.id);
      await load();
    } catch (err) {
      reportError(errMsg(err));
    } finally {
      running.delete(c.id);
    }
  }

  async function loadAssignments(): Promise<void> {
    const s = $session;
    if (!s) return;
    try {
      const [a, tpls] = await Promise.all([
        monitoringApi.fetchAssignments(s, server.id),
        monitoringApi.fetchTemplates(s),
      ]);
      assignments = Array.isArray(a) ? a : [];
      templates = Array.isArray(tpls) ? tpls : [];
    } catch (err) {
      reportError(errMsg(err));
    }
  }

  async function onAssign(): Promise<void> {
    const s = $session;
    if (!s || !selectedTemplateId || assignBusy) return;
    assignBusy = true;
    try {
      await monitoringApi.assignTemplate(
        s,
        selectedTemplateId,
        server.id,
        server.hostname,
        server.name,
      );
      selectedTemplateId = '';
      // Assigning materializes checks — refresh both lists. And the suggestions: a
      // stale one for this template would fail with a 409 when assigned.
      await Promise.all([loadAssignments(), load(), loadSuggestions()]);
    } catch (err) {
      reportError(errMsg(err));
    } finally {
      assignBusy = false;
    }
  }

  async function onUnassignTemplate(templateId: string, name: string): Promise<void> {
    const s = $session;
    if (!s || assignBusy) return;
    // The server deletes the template's checks and alert rules for this server with it.
    const ok = await confirmDialog($t('infra.monTab.unassignConfirm', { name }), {
      confirmLabel: $t('monitoring.tplEdit.remove'),
    });
    if (!ok || assignBusy) return;
    assignBusy = true;
    try {
      await monitoringApi.unassignTemplate(s, templateId, server.id);
      // A removed standard template can be suggested again.
      await Promise.all([loadAssignments(), load(), loadSuggestions()]);
    } catch (err) {
      reportError(errMsg(err));
    } finally {
      assignBusy = false;
    }
  }

  async function onRestoreChecks(templateId: string): Promise<void> {
    const s = $session;
    if (!s || assignBusy) return;
    assignBusy = true;
    try {
      await monitoringApi.restoreTemplateChecks(s, templateId, server.id);
      // Restoring creates the checks again and clears the assignment's count.
      await Promise.all([loadAssignments(), load()]);
    } catch (err) {
      reportError(errMsg(err));
    } finally {
      assignBusy = false;
    }
  }

  async function loadSuggestions(): Promise<void> {
    const s = $session;
    if (!s) return;
    try {
      const list = await monitoringApi.fetchTemplateSuggestions(s, server.id);
      suggestions = Array.isArray(list) ? list : [];
    } catch {
      // Only a hint: a failed fetch, or a monitoring service without the route
      // (404), shows none and no error; the rest of the tab stays usable.
      suggestions = [];
    }
    checkedSlugs = suggestions.map((sug) => sug.slug);
  }

  // One call per checked suggestion, one after the other; stops at the first failure.
  async function actOnSuggestions(
    call: (s: AuthSession, sug: TemplateSuggestion) => Promise<unknown>,
  ): Promise<void> {
    const s = $session;
    const chosen = suggestions.filter((sug) => checkedSlugs.includes(sug.slug));
    if (!s || assignBusy || chosen.length === 0) return;
    assignBusy = true;
    try {
      for (const sug of chosen) {
        await call(s, sug);
      }
    } catch (err) {
      reportError(errMsg(err));
    }
    try {
      // Also after a failure: the calls before it went through, and a 409 means the
      // suggestion went stale (assigned meanwhile by a tag or another admin).
      await Promise.all([loadSuggestions(), loadAssignments(), load()]);
    } finally {
      assignBusy = false;
    }
  }

  function onAssignSuggestions(): Promise<void> {
    return actOnSuggestions((s, sug) =>
      monitoringApi.assignTemplate(s, sug.templateId, server.id, server.hostname, server.name),
    );
  }

  function onDismissSuggestions(): Promise<void> {
    return actOnSuggestions((s, sug) =>
      monitoringApi.dismissTemplateSuggestion(s, server.id, sug.slug),
    );
  }

  function reasonLabel(reason: string): string {
    return $t(REASON_KEYS.get(reason) ?? 'infra.monTab.reason.other');
  }

  function restoreLabel(count: number): string {
    return $t(
      count === 1 ? 'infra.monTab.restoreRemovedCheck' : 'infra.monTab.restoreRemovedChecks',
      { count },
    );
  }

  async function loadMaintenance(): Promise<void> {
    const s = $session;
    if (!s) return;
    try {
      const all = await monitoringApi.fetchMaintenance(s);
      // This server's windows plus global ones (serverId null).
      maintenance = (Array.isArray(all) ? all : []).filter(
        (w) => w.serverId == null || w.serverId === server.id,
      );
    } catch (err) {
      reportError(errMsg(err));
    }
  }

  function maintSummary(w: MaintenanceWindow): string {
    if (w.kind === 'once') {
      const fmt = (iso: string | null | undefined) =>
        iso ? parseServerTime(iso).toLocaleString(currentLocale()) : '?';
      return `${fmt(w.startsAt)} – ${fmt(w.endsAt)}`;
    }
    const days = (w.weekdays ?? []).map((d) => $t(`monitoring.maint.day.${d}`)).join(', ');
    return `${days} ${w.startTime ?? ''} (${w.durationMinutes ?? 0} min, ${w.timezone})`;
  }

  onMount(() => {
    void load();
    void loadAssignments();
    void loadMaintenance();
    void loadSuggestions();
  });
</script>

<div class="mon-tab">
  {#if suggestions.length > 0}
    <div class="tpl-suggest" role="group" aria-label={$t('infra.monTab.suggested')}>
      <span class="tpl-suggest-title">{$t('infra.monTab.suggested')}</span>
      {#each suggestions as sug (sug.slug)}
        <label class="tpl-suggest-item">
          <input type="checkbox" value={sug.slug} bind:group={checkedSlugs} disabled={assignBusy} />
          {sug.templateName}
          <span class="tpl-suggest-reason">{reasonLabel(sug.reason)}</span>
        </label>
      {/each}
      <div class="tpl-suggest-actions">
        <Button
          size="sm"
          data-action="tpl-suggest-assign"
          disabled={assignBusy || checkedSlugs.length === 0}
          onclick={onAssignSuggestions}>{$t('infra.monTab.assign')}</Button
        >
        <Button
          size="sm"
          variant="secondary"
          disabled={assignBusy || checkedSlugs.length === 0}
          onclick={onDismissSuggestions}>{$t('infra.monTab.ignore')}</Button
        >
      </div>
    </div>
  {/if}

  <Panel title={$t('infra.monTab.templates')}>
    {#if assignments.length === 0}
      <p class="muted">{$t('infra.monTab.noTemplates')}</p>
    {:else}
      <div class="tpl-list">
        {#each assignments as a (a.templateId)}
          <span class="tpl-pill">
            {a.templateName ?? a.templateId}
            {#if builtinById.get(a.templateId)}
              <Pill tone="accent">{$t('infra.monTab.builtin')}</Pill>
            {/if}
            {#if a.removedChecks}
              <button
                class="tpl-restore"
                disabled={assignBusy}
                onclick={() => onRestoreChecks(a.templateId)}
                >{restoreLabel(a.removedChecks)}</button
              >
            {/if}
            {#if a.source === 'tag'}
              <span class="tpl-via-tag">{$t('monitoring.tplEdit.viaTag')}</span>
            {:else}
              <button
                class="tpl-remove"
                title={$t('monitoring.tplEdit.remove')}
                aria-label={`${$t('monitoring.tplEdit.remove')} ${a.templateName ?? a.templateId}`}
                disabled={assignBusy}
                onclick={() => onUnassignTemplate(a.templateId, a.templateName ?? a.templateId)}
                >×</button
              >
            {/if}
          </span>
        {/each}
      </div>
    {/if}
    {#if availableTemplates.length > 0}
      <div class="tpl-assign">
        <select bind:value={selectedTemplateId} disabled={assignBusy}>
          <option value="">{$t('infra.monTab.selectTemplate')}</option>
          {#each availableTemplates as tpl (tpl.id)}
            <option value={tpl.id}>{tpl.name}</option>
          {/each}
        </select>
        <Button
          size="sm"
          variant="secondary"
          data-action="tpl-assign"
          disabled={assignBusy || !selectedTemplateId}
          onclick={onAssign}>{$t('infra.monTab.assign')}</Button
        >
      </div>
    {/if}
  </Panel>

  {#snippet maintAction()}
    <Button
      size="sm"
      variant="secondary"
      iconLeft={Plus}
      data-action="maint-new"
      onclick={() => {
        maintEditing = null;
        maintModalOpen = true;
      }}>{$t('monitoring.maint.add')}</Button
    >
  {/snippet}
  <Panel title={$t('monitoring.maint.title')} action={maintAction}>
    {#if maintenance.length === 0}
      <p class="muted">{$t('monitoring.maint.empty')}</p>
    {:else}
      <div class="maint-list">
        {#each maintenance as w (w.id)}
          <div class="maint-row" class:disabled={!w.enabled}>
            <span class="maint-kind"
              >{w.kind === 'once'
                ? $t('monitoring.maint.kindOnce')
                : $t('monitoring.maint.kindWeekly')}</span
            >
            <span class="maint-summary">{maintSummary(w)}</span>
            {#if w.note}<span class="maint-note">{w.note}</span>{/if}
            {#if w.serverId == null}
              <Pill>{$t('monitoring.maint.globalBadge')}</Pill>
            {/if}
            <Button
              size="sm"
              variant="ghost"
              iconLeft={Pencil}
              onclick={() => {
                maintEditing = w;
                maintModalOpen = true;
              }}>{$t('action.edit')}</Button
            >
          </div>
        {/each}
      </div>
    {/if}
  </Panel>

  {#snippet checkAction()}
    <div class="mon-toolbar">
      <Button size="sm" iconLeft={Plus} data-action="check-new" onclick={openNew}
        >{$t('monitoring.checkEdit.add')}</Button
      >
    </div>
  {/snippet}
  <Panel title={$t('infra.monTab.checks')} action={checkAction} pad={6}>
    {#if loading}
      <p class="muted">{$t('loading.generic')}</p>
    {:else if loadError !== null}
      <TabLoadError message={loadError} onRetry={() => void load()} />
    {:else if items.length === 0}
      <p class="muted">{$t('monitoring.checkEdit.empty')}</p>
    {:else}
      <div class="mon-list">
        {#each items as c (c.id)}
          <div class="mon-row" class:disabled={!c.enabled}>
            <Dot st={c.state?.status ?? 'pending'} label={c.state?.status ?? 'pending'} />
            <div class="mon-info">
              <div class="mon-name">{c.name}</div>
              <div class="mon-meta">{c.checkType}</div>
            </div>
            <Button
              size="sm"
              variant="secondary"
              iconLeft={Play}
              onclick={() => onRun(c)}
              disabled={running.has(c.id) || !canRunManually(c)}
              title={isPushOnlyCheck(c.checkType)
                ? $t('monitoring.check.runPushOnly')
                : !c.enabled
                  ? $t('monitoring.check.runDisabled')
                  : undefined}
            >
              {$t('action.run')}
            </Button>
            <Button size="sm" variant="ghost" iconLeft={Pencil} onclick={() => openEdit(c)}
              >{$t('action.edit')}</Button
            >
          </div>
        {/each}
      </div>
    {/if}
  </Panel>
</div>

{#if modalOpen}
  <MonitorCheckModal
    target={editing}
    serverId={server.id}
    onClose={() => (modalOpen = false)}
    onSaved={load}
  />
{/if}

{#if maintModalOpen}
  <MaintenanceModal
    editing={maintEditing}
    serverId={server.id}
    onClose={() => (maintModalOpen = false)}
    onSaved={() => void loadMaintenance()}
  />
{/if}

<style>
  .mon-tab {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .mon-toolbar {
    display: flex;
    justify-content: flex-end;
  }
  .tpl-suggest {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-2) var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
    border: 1px solid var(--accent);
    border-radius: var(--radius-md);
    background: color-mix(in srgb, var(--accent) 10%, transparent);
    font-size: var(--text-sm);
  }
  .tpl-suggest-title {
    font-weight: 600;
  }
  .tpl-suggest-item {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .tpl-suggest-reason {
    color: var(--text-muted);
    font-size: var(--text-xs);
  }
  .tpl-suggest-actions {
    display: flex;
    gap: var(--sp-2);
    margin-left: auto;
  }
  .tpl-list {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-2);
  }
  .tpl-pill {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 2px var(--sp-3);
    font-size: var(--text-xs);
  }
  .tpl-via-tag {
    color: var(--text-muted);
    font-size: 11px;
  }
  .tpl-remove {
    background: none;
    border: none;
    color: var(--text-muted);
    cursor: pointer;
    padding: 2px 6px;
    font-size: 15px;
    line-height: 1;
  }
  .tpl-remove:hover:not(:disabled) {
    color: var(--danger);
  }
  .tpl-restore {
    background: none;
    border: none;
    color: var(--accent);
    cursor: pointer;
    padding: 0;
    font: inherit;
    text-decoration: underline;
  }
  .tpl-restore:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
  .tpl-assign {
    display: flex;
    gap: var(--sp-2);
  }
  .maint-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .maint-row {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    font-size: var(--text-sm);
  }
  .maint-row.disabled {
    opacity: 0.55;
  }
  .maint-kind {
    font-weight: 600;
    flex-shrink: 0;
  }
  .maint-summary {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .maint-note {
    color: var(--text-muted);
    font-size: var(--text-xs);
  }
  .tpl-assign select {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-1) var(--sp-2);
    font-size: var(--text-sm);
    font-family: inherit;
    max-width: 260px;
  }
  .muted {
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  .mon-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .mon-row {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
  }
  /* The row already dims, so do not multiply it with the button's own
     disabled opacity. */
  .mon-row.disabled :global(.ui-btn:disabled) {
    opacity: 1;
  }

  .mon-row.disabled {
    opacity: 0.55;
  }
  .mon-info {
    flex: 1;
    min-width: 0;
  }
  .mon-name {
    font-size: var(--text-sm);
    font-weight: 600;
  }
  .mon-meta {
    font-size: var(--text-xs);
    color: var(--text-muted);
  }
</style>
