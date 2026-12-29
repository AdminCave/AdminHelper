<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import type {
    AlertChannel,
    AlertChannelConfig,
    AlertRule,
    AlertRuleInput,
    MonitorSeverity,
    Server,
  } from '$lib/api/types';
  import { saveAlert, deleteAlert } from '$lib/stores/monitoring';
  import { reportError } from '$lib/stores/statusBar';
  import { t } from '$lib/i18n';
  import { COOLDOWN_RANGE, DEFAULT_COOLDOWN } from '$lib/models/monitorTemplate';
  import { numberError } from '$lib/models/shared';
  import DialogField from './DialogField.svelte';
  import NumberField from './NumberField.svelte';
  import Modal from '../ui/Modal.svelte';
  import { discardGuard } from '../ui/discard';
  import { confirmDialog } from '../ui/ConfirmDialog.svelte';

  interface Props {
    editing: AlertRule | null;
    servers: Server[];
    onClose: () => void;
  }
  let { editing, servers, onClose }: Props = $props();

  // Read once: the caller mounts this dialog on each opening (R-0715).
  // svelte-ignore state_referenced_locally
  const rule = editing;
  const cfg = rule?.channelConfig ?? {};
  let name = $state(rule?.name ?? '');
  let channel = $state<AlertChannel>(rule?.channel ?? 'webhook');
  let matchSeverity = $state((rule?.matchSeverity ?? '') as '' | MonitorSeverity);
  let matchServerId = $state(rule?.matchServerId ?? '');
  let cooldown = $state<number | null>(rule?.cooldownMinutes ?? DEFAULT_COOLDOWN);
  let webhookUrl = $state(cfg.url ?? '');
  let emailRecipients = $state(Array.isArray(cfg.recipients) ? cfg.recipients.join(', ') : '');
  let saving = $state(false);

  // What the form held on opening: backdrop and Escape with anything else ask first (R-2066).
  const discard = discardGuard();
  const snapshot = (): string =>
    JSON.stringify([
      name,
      channel,
      matchSeverity,
      matchServerId,
      cooldown,
      webhookUrl,
      emailRecipients,
    ]);
  const pristine = snapshot();

  let isNew = $derived(editing === null);

  // Saving was tried: an empty field that must not be shows its error from then on.
  let tried = $state(false);
  const nameError = $derived(tried && !name.trim() ? $t('validation.name.empty') : undefined);
  const targetError = $derived.by(() => {
    if (!tried) return undefined;
    if (channel === 'webhook')
      return webhookUrl.trim() ? undefined : $t('monitoring.alertEdit.urlRequired');
    return emailRecipients.trim() ? undefined : $t('monitoring.alertEdit.recipientsRequired');
  });

  function buildChannelConfig(): AlertChannelConfig {
    if (channel === 'webhook') return { url: webhookUrl.trim() };
    return {
      recipients: emailRecipients
        .split(',')
        .map((r) => r.trim())
        .filter((r) => r.length > 0),
    };
  }

  async function onSave(): Promise<void> {
    tried = true;
    const error = nameError ?? targetError ?? numberError(cooldown, COOLDOWN_RANGE);
    if (error) {
      reportError(error);
      return;
    }
    const input: AlertRuleInput = {
      name: name.trim(),
      channel,
      match_severity: matchSeverity || null,
      match_server_id: matchServerId || null,
      // 0 stays 0: no cooldown is a valid choice (T44).
      cooldown_minutes: cooldown ?? DEFAULT_COOLDOWN,
      channel_config: buildChannelConfig(),
    };
    saving = true;
    const ok = await saveAlert(input, editing?.id ?? null);
    saving = false;
    if (ok) onClose();
  }

  async function onDelete(): Promise<void> {
    if (isNew || !editing) return;
    const confirmed = await confirmDialog($t('monitoring.alertEdit.deleteConfirm'), {
      confirmLabel: $t('action.delete'),
    });
    if (!confirmed) return;
    saving = true;
    const ok = await deleteAlert(editing.id);
    saving = false;
    if (ok) onClose();
  }
</script>

<Modal
  open
  title={isNew ? $t('monitoring.alertEdit.new') : name || $t('monitoring.alertEdit.edit')}
  width="600px"
  {onClose}
  canDismiss={() => discard.confirm(snapshot() !== pristine)}
>
  <div class="form-grid">
    <DialogField label={$t('infra.field.name')} error={nameError} wide>
      {#snippet children(aria)}
        <input type="text" data-field="alert-name" bind:value={name} required {...aria} />
      {/snippet}
    </DialogField>

    <label class="field">
      <span class="field-label">{$t('monitoring.alerts.channel')}</span>
      <select
        value={channel}
        onchange={(e) => (channel = (e.currentTarget as HTMLSelectElement).value as AlertChannel)}
      >
        <option value="webhook">{$t('monitoring.alerts.channelWebhook')}</option>
        <option value="email">{$t('monitoring.alerts.channelEmail')}</option>
      </select>
    </label>

    <label class="field">
      <span class="field-label">{$t('monitoring.alerts.severity')}</span>
      <select
        value={matchSeverity}
        onchange={(e) =>
          (matchSeverity = (e.currentTarget as HTMLSelectElement).value as '' | MonitorSeverity)}
      >
        <option value="">{$t('monitoring.alertEdit.allSeverities')}</option>
        <option value="critical">critical</option>
        <option value="warning">warning</option>
        <option value="info">info</option>
      </select>
    </label>

    <label class="field">
      <span class="field-label">{$t('monitoring.alerts.matchServer')}</span>
      <select
        value={matchServerId}
        onchange={(e) => (matchServerId = (e.currentTarget as HTMLSelectElement).value)}
      >
        <option value="">{$t('monitoring.alertEdit.allServers')}</option>
        {#each servers as s (s.id)}
          <option value={s.id}>{s.name}</option>
        {/each}
      </select>
    </label>

    <NumberField
      label={`${$t('monitoring.alerts.cooldown')} (min)`}
      range={COOLDOWN_RANGE}
      bind:value={cooldown}
    />

    {#if channel === 'webhook'}
      <DialogField label={$t('monitoring.alerts.webhookUrl')} error={targetError} wide>
        {#snippet children(aria)}
          <input
            type="url"
            bind:value={webhookUrl}
            placeholder="https://hooks.example.com/alert"
            {...aria}
          />
        {/snippet}
      </DialogField>
    {:else}
      <DialogField label={$t('monitoring.alertEdit.recipients')} error={targetError} wide>
        {#snippet children(aria)}
          <input
            type="text"
            bind:value={emailRecipients}
            placeholder="admin@example.com, ops@example.com"
            {...aria}
          />
        {/snippet}
      </DialogField>
    {/if}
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
  .field-label {
    font-size: 12px;
    color: var(--text-muted);
  }
  .field select {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-2) var(--sp-3);
    font-size: 13px;
    font-family: inherit;
  }
  .field select:focus {
    outline: 1px solid var(--accent);
  }
</style>
