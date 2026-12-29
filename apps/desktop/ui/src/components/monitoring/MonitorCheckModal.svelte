<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { errMsg } from '$lib/utils/errors';
  import type { MonitorCheck } from '$lib/api/types';
  import {
    SERVER_CHECK_TYPES,
    emptyCheckForm,
    checkToForm,
    formToInput,
    lacksHost,
    learnsBaseline,
    validateCheckForm,
    type CheckForm,
  } from '$lib/models/monitorCheck';
  import { monitoringApi } from '$lib/api/monitoring';
  import { session } from '$lib/stores/session';
  import { reportError, showStatus } from '$lib/stores/statusBar';
  import { t } from '$lib/i18n';
  import CheckDefFields from './CheckDefFields.svelte';
  import Modal from '../ui/Modal.svelte';
  import { discardGuard } from '../ui/discard';
  import { confirmDialog } from '../ui/ConfirmDialog.svelte';

  interface Props {
    target: MonitorCheck | null;
    serverId: string;
    onClose: () => void;
    onSaved: () => void;
  }
  let { target, serverId, onClose, onSaved }: Props = $props();

  // Read once: the caller mounts this dialog on each opening (R-0715).
  // svelte-ignore state_referenced_locally
  let form = $state<CheckForm>(target ? checkToForm(target) : emptyCheckForm(serverId));
  let saving = $state(false);
  // Saving was tried: an empty field that must not be shows its error from then on.
  let tried = $state(false);

  // The server's checks, for a central check's partner (R-1224); loaded once per
  // opening and only once the form is a central check, the other types never need them.
  let serverChecks = $state<MonitorCheck[]>([]);
  let checksLoaded = false;

  let isNew = $derived(target === null);
  // A central dns check compares each answer with the one it learned first.
  let canRebaseline = $derived(learnsBaseline(target));

  // What the form held on opening: backdrop and Escape with anything else ask first (R-2066).
  const snapshot = (): string => JSON.stringify(form);
  const pristine = snapshot();
  const discard = discardGuard();

  $effect(() => {
    if (form.checkType !== 'central' || checksLoaded) return;
    const s = $session;
    if (!s) return;
    checksLoaded = true;
    const sid = form.serverId;
    monitoringApi
      .fetchStatus(s)
      .then((all) => {
        serverChecks = all.filter((c) => c.serverId === sid);
      })
      .catch((err: unknown) => reportError(errMsg(err)));
  });

  async function onRebaseline(): Promise<void> {
    const s = $session;
    if (!s || !form.id) return;
    // Learned again while an answer is wrong, the wrong answer becomes the baseline.
    const smart = target?.checkType === 'smart_health';
    const confirmText = smart
      ? $t('monitoring.checkEdit.rebaselineConfirmSmart')
      : $t('monitoring.checkEdit.rebaselineConfirm');
    const confirmed = await confirmDialog(confirmText, {
      confirmLabel: $t('monitoring.checkEdit.rebaseline'),
    });
    if (!confirmed) return;
    saving = true;
    try {
      await monitoringApi.rebaseline(s, form.id);
      showStatus(
        $t(smart ? 'monitoring.checkEdit.rebaselinedSmart' : 'monitoring.checkEdit.rebaselined'),
      );
      onSaved();
    } catch (err) {
      reportError(errMsg(err));
    } finally {
      saving = false;
    }
  }

  async function onSave(): Promise<void> {
    const s = $session;
    if (!s) return;
    tried = true;
    const result = validateCheckForm(form);
    if (!result.ok) {
      reportError(result.message ?? $t('monitoring.checkEdit.nameRequired'));
      return;
    }
    saving = true;
    try {
      const input = formToInput(form);
      if (form.id) {
        await monitoringApi.updateCheck(s, form.id, input);
        showStatus($t('monitoring.checkEdit.updated'));
      } else {
        await monitoringApi.createCheck(s, input);
        showStatus($t('monitoring.checkEdit.created'));
      }
      onSaved();
      onClose();
    } catch (err) {
      reportError(errMsg(err));
    } finally {
      saving = false;
    }
  }

  async function onDelete(): Promise<void> {
    const s = $session;
    if (!s || !form.id) return;
    const confirmed = await confirmDialog($t('monitoring.checkEdit.deleteConfirm'), {
      confirmLabel: $t('action.delete'),
    });
    if (!confirmed) return;
    saving = true;
    try {
      await monitoringApi.removeCheck(s, form.id);
      showStatus($t('monitoring.checkEdit.deleted'));
      onSaved();
      onClose();
    } catch (err) {
      reportError(errMsg(err));
    } finally {
      saving = false;
    }
  }
</script>

<Modal
  open
  title={isNew ? $t('monitoring.checkEdit.new') : form.name || $t('monitoring.checkEdit.edit')}
  width="640px"
  {onClose}
  canDismiss={() => discard.confirm(snapshot() !== pristine)}
>
  <div class="form-grid">
    <CheckDefFields
      types={SERVER_CHECK_TYPES}
      bind:name={form.name}
      bind:checkType={form.checkType}
      bind:interval={form.interval}
      bind:severity={form.severity}
      bind:fails={form.consecutiveFails}
      bind:oks={form.consecutiveOks}
      bind:config={form.config}
      nameError={tried && !form.name.trim() ? $t('validation.name.empty') : undefined}
      hostError={tried && lacksHost(form) ? $t('validation.host.empty') : undefined}
      {serverChecks}
    >
      <label class="field" style="grid-column: span 2;">
        <span class="field-label">{$t('monitoring.checkEdit.description')}</span>
        <textarea rows="2" bind:value={form.description}></textarea>
      </label>
    </CheckDefFields>
  </div>

  {#snippet footer()}
    {#if !isNew}
      <button class="btn danger" onclick={onDelete} disabled={saving}>{$t('action.delete')}</button>
    {/if}
    {#if canRebaseline}
      <button class="btn" onclick={onRebaseline} disabled={saving}>
        {$t('monitoring.checkEdit.rebaseline')}
      </button>
    {/if}
    <div style="flex: 1;"></div>
    <button class="btn" onclick={onClose} disabled={saving}>{$t('action.cancel')}</button>
    <button class="btn primary" onclick={onSave} disabled={saving}>{$t('action.save')}</button>
  {/snippet}
</Modal>

<style>
  .form-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--sp-4);
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .field-label {
    font-size: 12px;
    color: var(--text-muted);
  }
  .field textarea {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-2) var(--sp-3);
    font-size: 13px;
    font-family: inherit;
  }
  .field textarea:focus {
    outline: 1px solid var(--accent);
  }
</style>
