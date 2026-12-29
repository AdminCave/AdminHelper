<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { clientTimezone, localInputToUtcIso, utcIsoToLocalInput } from '$lib/utils/localTime';
  import { errMsg } from '$lib/utils/errors';
  import type { MaintenanceInput, MaintenanceWindow } from '$lib/api/types';
  import { monitoringApi } from '$lib/api/monitoring';
  import { session } from '$lib/stores/session';
  import { reportError, showStatus } from '$lib/stores/statusBar';
  import { t } from '$lib/i18n';
  import { numberError } from '$lib/models/shared';
  import DialogField from './DialogField.svelte';
  import NumberField from './NumberField.svelte';
  import Modal from '../ui/Modal.svelte';
  import { discardGuard } from '../ui/discard';
  import { confirmDialog } from '../ui/ConfirmDialog.svelte';

  interface Props {
    editing: MaintenanceWindow | null;
    serverId: string;
    onClose: () => void;
    onSaved: () => void;
  }
  let { editing, serverId, onClose, onSaved }: Props = $props();

  let saving = $state(false);

  let isNew = $derived(editing === null);
  const DAYS = [0, 1, 2, 3, 4, 5, 6];

  // Read once: the caller mounts this dialog on each opening (R-0715).
  // svelte-ignore state_referenced_locally
  const win = editing;
  let kind = $state<'once' | 'weekly'>(win?.kind ?? 'once');
  let startsLocal = $state(utcIsoToLocalInput(win?.startsAt));
  let endsLocal = $state(utcIsoToLocalInput(win?.endsAt));
  let weekdays = $state<number[]>(win?.weekdays ? [...win.weekdays] : []);
  let startTime = $state(win?.startTime ?? '02:00');
  let durationMinutes = $state<number | null>(win?.durationMinutes ?? 120);
  // Timezone default = the client's zone — the wall-clock the user thinks in.
  let tz = $state(win?.timezone ?? clientTimezone());
  let note = $state(win?.note ?? '');
  let isGlobal = $state(win ? win.serverId == null : false);
  let enabled = $state(win?.enabled ?? true);

  // What the form held on opening: backdrop and Escape with anything else ask first (R-2066).
  const discard = discardGuard();
  const snapshot = (): string =>
    JSON.stringify([
      kind,
      startsLocal,
      endsLocal,
      weekdays,
      startTime,
      durationMinutes,
      tz,
      note,
      isGlobal,
      enabled,
    ]);
  const pristine = snapshot();

  const DURATION_RANGE = { min: 1, max: 1440 };
  // Saving was tried: a field that must not be empty shows its error from then on.
  let tried = $state(false);
  const missing = (v: unknown): string | undefined =>
    tried && !v ? $t('validation.required') : undefined;
  const startError = $derived(missing(startsLocal));
  // Local wall clocks of one format compare as text; buildInput compares the instants.
  const endError = $derived(
    missing(endsLocal) ??
      (tried && startsLocal && endsLocal <= startsLocal
        ? $t('monitoring.maint.endAfterStart')
        : undefined),
  );
  const daysError = $derived(missing(weekdays.length));
  const timeError = $derived(missing(startTime));

  function buildInput(): MaintenanceInput | null {
    if (kind === 'once') {
      const starts = localInputToUtcIso(startsLocal);
      const ends = localInputToUtcIso(endsLocal);
      // Client-side ends>starts check: the backend rejects it too, but as a
      // raw 422 instead of the friendly validation message.
      if (!starts || !ends || ends <= starts) return null;
      return {
        server_id: isGlobal ? null : serverId,
        note: note.trim() || null,
        kind,
        starts_at: starts,
        ends_at: ends,
        weekdays: [],
        start_time: null,
        duration_minutes: null,
        timezone: tz.trim() || 'UTC',
        enabled,
      };
    }
    if (weekdays.length === 0 || !startTime || numberError(durationMinutes, DURATION_RANGE))
      return null;
    return {
      server_id: isGlobal ? null : serverId,
      note: note.trim() || null,
      kind,
      starts_at: null,
      ends_at: null,
      weekdays: [...weekdays].sort(),
      start_time: startTime,
      duration_minutes: durationMinutes,
      timezone: tz.trim() || 'UTC',
      enabled,
    };
  }

  async function onSave(): Promise<void> {
    const s = $session;
    if (!s) return;
    tried = true;
    const input = buildInput();
    if (!input) {
      reportError($t('monitoring.maint.validation'));
      return;
    }
    saving = true;
    try {
      if (editing) await monitoringApi.updateMaintenance(s, editing.id, input);
      else await monitoringApi.createMaintenance(s, input);
      showStatus($t('monitoring.maint.saved'));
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
    if (!s || !editing) return;
    const confirmed = await confirmDialog($t('monitoring.maint.deleteConfirm'), {
      confirmLabel: $t('action.delete'),
    });
    if (!confirmed) return;
    saving = true;
    try {
      await monitoringApi.removeMaintenance(s, editing.id);
      showStatus($t('monitoring.maint.deleted'));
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
  title={isNew ? $t('monitoring.maint.new') : $t('monitoring.maint.edit')}
  width="560px"
  {onClose}
  canDismiss={() => discard.confirm(snapshot() !== pristine)}
>
  <div class="form-grid">
    <label class="field">
      <span class="field-label">{$t('monitoring.maint.kind')}</span>
      <select value={kind} onchange={(e) => (kind = e.currentTarget.value as 'once' | 'weekly')}>
        <option value="once">{$t('monitoring.maint.kindOnce')}</option>
        <option value="weekly">{$t('monitoring.maint.kindWeekly')}</option>
      </select>
    </label>

    <label class="field">
      <span class="field-label">{$t('monitoring.maint.note')}</span>
      <input type="text" bind:value={note} />
    </label>

    {#if kind === 'once'}
      <DialogField label={$t('monitoring.maint.from')} error={startError}>
        {#snippet children(aria)}
          <input type="datetime-local" bind:value={startsLocal} {...aria} />
        {/snippet}
      </DialogField>
      <DialogField label={$t('monitoring.maint.until')} error={endError}>
        {#snippet children(aria)}
          <input type="datetime-local" bind:value={endsLocal} {...aria} />
        {/snippet}
      </DialogField>
    {:else}
      <div class="field span2">
        <span class="field-label">{$t('monitoring.maint.weekdays')}</span>
        <div class="day-row">
          {#each DAYS as d (d)}
            <label class="day-choice">
              <input type="checkbox" value={d} bind:group={weekdays} />
              <span>{$t(`monitoring.maint.day.${d}`)}</span>
            </label>
          {/each}
        </div>
        {#if daysError}<span class="error">{daysError}</span>{/if}
      </div>
      <DialogField label={$t('monitoring.maint.startTime')} error={timeError}>
        {#snippet children(aria)}
          <input type="time" bind:value={startTime} {...aria} />
        {/snippet}
      </DialogField>
      <NumberField
        label={$t('monitoring.maint.duration')}
        range={DURATION_RANGE}
        bind:value={durationMinutes}
      />
      <label class="field span2">
        <span class="field-label">{$t('monitoring.maint.timezone')}</span>
        <input type="text" bind:value={tz} placeholder="Europe/Berlin" />
      </label>
    {/if}

    <label class="field checkbox">
      <input type="checkbox" bind:checked={isGlobal} />
      <span>{$t('monitoring.maint.global')}</span>
    </label>
    <label class="field checkbox">
      <input type="checkbox" bind:checked={enabled} />
      <span>{$t('monitoring.maint.enabled')}</span>
    </label>
  </div>

  {#snippet footer()}
    {#if !isNew}
      <button class="btn danger" onclick={onDelete} disabled={saving}>{$t('action.delete')}</button>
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
  .field.span2 {
    grid-column: span 2;
  }
  .field.checkbox {
    flex-direction: row;
    align-items: center;
  }
  .field-label {
    font-size: 12px;
    color: var(--text-muted);
  }
  .field input,
  .field select {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-2) var(--sp-3);
    font-size: 13px;
    font-family: inherit;
  }
  .field input:focus,
  .field select:focus {
    outline: 1px solid var(--accent);
  }
  .error {
    color: var(--danger);
    font-size: 12px;
  }
  .day-row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-3);
  }
  .day-choice {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1, 4px);
    font-size: 13px;
  }
</style>
