<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { confirmDialog } from '../ui/ConfirmDialog.svelte';
  import { discardGuard } from '../ui/discard';
  import Modal from '../ui/Modal.svelte';
  import { errMsg } from '$lib/utils/errors';
  import type { Connection, ConnectionKind, Server } from '$lib/api/types';
  import {
    CONNECTION_KINDS,
    emptyConnectionForm,
    connectionToForm,
    parseTags,
    formToPayload,
    validateConnectionForm,
    type ConnectionForm,
  } from '$lib/models/serverConnection';
  import { DEFAULT_PORTS, KIND_LABELS, shownName } from '$lib/models/connection';
  import { connectionsApi } from '$lib/api/connections';
  import { session } from '$lib/stores/session';
  import { reportError, showStatus } from '$lib/stores/statusBar';
  import { t } from '$lib/i18n';
  import { isValidPort } from '$lib/models/portInterval';
  import FormField from '../ui/FormField.svelte';
  import Input from '../ui/Input.svelte';

  interface Props {
    target: Connection | null;
    server: Pick<Server, 'id' | 'name' | 'hostname'>;
    onClose: () => void;
    onSaved: () => void;
  }
  let { target, server, onClose, onSaved }: Props = $props();

  // Read once: the caller mounts this dialog on each opening (R-0715).
  // A new connection starts at the server's address (R-1210).
  // svelte-ignore state_referenced_locally
  const base = target ? connectionToForm(target) : emptyConnectionForm(server.id, server.hostname);
  let form = $state<ConnectionForm>(base);
  let tagsInput = $state((base.tags ?? []).join(', '));
  let saving = $state(false);

  // What the form held on opening: a dismiss by backdrop or Escape with anything else asks
  // first (R-2066). Cancel and × stay a plain close.
  const fields = (): string => JSON.stringify([form, tagsInput]);
  const pristine = fields();
  const discard = discardGuard();

  let isNew = $derived(target === null);
  // A tunnel leads to it: the server marks its display name so (R-1210).
  let viaFrp = $derived(target?.name.endsWith(' (FRP)') ?? false);

  const portError = $derived(
    form.kind !== 'web' && form.port !== null && !isValidPort(form.port)
      ? $t('infra.validation.portRange')
      : undefined,
  );

  async function onSave(): Promise<void> {
    const s = $session;
    if (!s) return;
    const next: ConnectionForm = { ...form, tags: parseTags(tagsInput) };
    if (portError) {
      reportError(portError);
      return;
    }
    const result = validateConnectionForm(next);
    if (!result.ok) {
      reportError(result.message ?? $t('infra.validation.failed'));
      return;
    }
    saving = true;
    try {
      const payload = formToPayload(next, server.name);
      if (next.id) {
        await connectionsApi.update(s, next.id, payload);
        showStatus($t('infra.conn.updated'));
      } else {
        await connectionsApi.create(s, payload);
        showStatus($t('infra.conn.created'));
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
    if (!s || !target) return;
    const confirmed = await confirmDialog($t('editor.deleteConfirm', { name: target.name }), {
      confirmLabel: $t('action.delete'),
    });
    if (!confirmed) return;
    saving = true;
    try {
      await connectionsApi.remove(s, target.id);
      showStatus($t('infra.conn.deleted'));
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
  title={isNew ? $t('infra.conn.new') : shownName(server.name, form.name, form.kind, viaFrp)}
  width="720px"
  {onClose}
  canDismiss={() => discard.confirm(fields() !== pristine)}
>
  <div class="form-grid">
    <!-- The own text of the display name; the server's name stands before it (R-1210). -->
    <label class="field">
      <span class="field-label">{$t('infra.conn.label')}</span>
      <input type="text" name="label" bind:value={form.name} placeholder={KIND_LABELS[form.kind]} />
      <span class="field-hint" data-testid="shown-as"
        >{$t('infra.conn.shownAs')} {shownName(server.name, form.name, form.kind, viaFrp)}</span
      >
    </label>

    <label class="field">
      <span class="field-label">{$t('infra.conn.kind')}</span>
      <select
        value={form.kind}
        onchange={(e) =>
          (form = {
            ...form,
            kind: (e.currentTarget as HTMLSelectElement).value as ConnectionKind,
          })}
      >
        {#each CONNECTION_KINDS as kind (kind)}
          <option value={kind}>{kind.toUpperCase()}</option>
        {/each}
      </select>
    </label>

    {#if form.kind === 'web'}
      <label class="field" style="grid-column: span 2;">
        <span class="field-label">{$t('infra.conn.url')}</span>
        <input type="url" bind:value={form.url} placeholder="https://" required />
      </label>
      <label class="field checkbox">
        <input type="checkbox" bind:checked={form.trustCert} />
        <span>{$t('infra.conn.trustCert')}</span>
      </label>
    {:else}
      <label class="field">
        <span class="field-label">{$t('infra.conn.host')}</span>
        <input type="text" data-field="host" bind:value={form.host} />
      </label>

      <FormField label={$t('infra.conn.port')} error={portError}>
        <Input
          type="number"
          value={String(form.port ?? '')}
          oninput={(e) => {
            const v = (e.currentTarget as HTMLInputElement).value;
            form = { ...form, port: v === '' ? null : Number(v) };
          }}
          placeholder={String(DEFAULT_PORTS[form.kind])}
        />
      </FormField>

      <label class="field">
        <span class="field-label">{$t('infra.conn.username')}</span>
        <input type="text" bind:value={form.username} />
      </label>

      {#if form.kind === 'rdp'}
        <label class="field">
          <span class="field-label">{$t('infra.conn.domain')}</span>
          <input type="text" bind:value={form.domain} />
        </label>
      {/if}

      {#if form.kind === 'ssh'}
        <label class="field">
          <span class="field-label">{$t('infra.conn.keyPath')}</span>
          <input type="text" bind:value={form.keyPath} />
        </label>
      {/if}
    {/if}

    <label class="field" style="grid-column: span 2;">
      <span class="field-label">{$t('infra.field.tags')}</span>
      <input type="text" bind:value={tagsInput} placeholder={$t('infra.field.tags.placeholder')} />
    </label>

    <label class="field" style="grid-column: span 2;">
      <span class="field-label">{$t('infra.field.notes')}</span>
      <textarea rows="3" bind:value={form.notes}></textarea>
    </label>
  </div>

  {#snippet footer()}
    {#if !isNew}
      <button class="btn danger" onclick={onDelete} disabled={saving}>
        {$t('action.delete')}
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
  .field.checkbox {
    flex-direction: row;
    align-items: center;
    gap: var(--sp-2);
  }
  .field-label {
    font-size: 12px;
    color: var(--text-muted);
  }
  /* The global .field rule sets capitals for the old pages; the preview shows the name as typed. */
  .field-hint {
    text-transform: none;
    letter-spacing: normal;
  }
  .field input,
  .field select,
  .field textarea {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-2) var(--sp-3);
    font-size: 13px;
    font-family: inherit;
  }
  .field input:focus,
  .field select:focus,
  .field textarea:focus {
    outline: 1px solid var(--accent);
  }
</style>
