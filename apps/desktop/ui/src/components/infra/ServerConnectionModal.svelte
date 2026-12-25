<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { backdropDismiss } from '$lib/utils/backdrop';
  import { discardGuard } from '../ui/discard';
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
    open: boolean;
    target: Connection | null;
    server: Pick<Server, 'id' | 'name' | 'hostname'>;
    onClose: () => void;
    onSaved: () => void;
  }
  let { open, target, server, onClose, onSaved }: Props = $props();

  // Seeded for real by the $effect below whenever the modal opens; the initial
  // value must not capture the reactive `serverId` prop (svelte warning).
  let form = $state<ConnectionForm>(emptyConnectionForm());
  let tagsInput = $state('');
  let confirmDelete = $state(false);
  let saving = $state(false);

  // What the form held on opening: a dismiss by backdrop or Escape with anything else asks
  // first (R-2066). Cancel and × stay a plain close.
  let pristine = '';
  const discard = discardGuard();
  const snapshot = (f: ConnectionForm, tags: string): string => JSON.stringify([f, tags]);
  async function dismiss(): Promise<void> {
    if (discard.busy) return;
    if (await discard.confirm(snapshot(form, tagsInput) !== pristine)) onClose();
  }

  let isNew = $derived(target === null);
  // A tunnel leads to it: the server marks its display name so (R-1210).
  let viaFrp = $derived(target?.name.endsWith(' (FRP)') ?? false);

  $effect(() => {
    if (!open) return;
    // Derive tagsInput from the local `next`, not from `form`: reading `form`
    // after assigning it would make this effect depend on the state it writes,
    // which self-triggers an infinite loop (effect_update_depth_exceeded) that
    // breaks the modal's reactivity (dead inputs and buttons).
    // A new connection starts at the server's address (R-1210).
    const next = target
      ? connectionToForm(target)
      : emptyConnectionForm(server.id, server.hostname);
    const tags = (next.tags ?? []).join(', ');
    form = next;
    tagsInput = tags;
    pristine = snapshot(next, tags);
    confirmDelete = false;
  });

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
    if (!s || !form.id) return;
    if (!confirmDelete) {
      confirmDelete = true;
      return;
    }
    saving = true;
    try {
      await connectionsApi.remove(s, form.id);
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

{#if open}
  <div
    class="editor-overlay"
    role="dialog"
    aria-modal="true"
    use:backdropDismiss={() => void dismiss()}
    onkeydown={(e) => e.key === 'Escape' && void dismiss()}
    tabindex="-1"
  >
    <div class="editor-panel">
      <div class="panel-header">
        <h2 class="panel-title">
          {isNew ? $t('infra.conn.new') : shownName(server.name, form.name, form.kind, viaFrp)}
        </h2>
        <button class="btn ghost small" onclick={onClose} aria-label={$t('editor.close')}>×</button>
      </div>

      <div class="form-grid">
        <!-- The own text of the display name; the server's name stands before it (R-1210). -->
        <label class="field">
          <span class="field-label">{$t('infra.conn.label')}</span>
          <input
            type="text"
            name="label"
            bind:value={form.name}
            placeholder={KIND_LABELS[form.kind]}
          />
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
          <input
            type="text"
            bind:value={tagsInput}
            placeholder={$t('infra.field.tags.placeholder')}
          />
        </label>

        <label class="field" style="grid-column: span 2;">
          <span class="field-label">{$t('infra.field.notes')}</span>
          <textarea rows="3" bind:value={form.notes}></textarea>
        </label>
      </div>

      <div class="panel-actions">
        {#if !isNew}
          <button class="btn danger" onclick={onDelete} disabled={saving}>
            {confirmDelete ? $t('infra.server.confirmDelete') : $t('action.delete')}
          </button>
        {/if}
        <div style="flex: 1;"></div>
        <button class="btn" onclick={onClose} disabled={saving}>{$t('action.cancel')}</button>
        <button class="btn primary" onclick={onSave} disabled={saving}>{$t('action.save')}</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .editor-overlay {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.55);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: var(--z-dialog);
    padding: var(--sp-4);
  }
  .editor-panel {
    background: var(--bg-panel);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    width: 100%;
    max-width: 640px;
    max-height: 90vh;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
  }
  .panel-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--sp-4) var(--sp-5);
    border-bottom: 1px solid var(--border);
  }
  .panel-title {
    margin: 0;
    font-size: 16px;
    font-weight: 600;
  }
  .form-grid {
    padding: var(--sp-5);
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
  .panel-actions {
    display: flex;
    gap: var(--sp-2);
    padding: var(--sp-4) var(--sp-5);
    border-top: 1px solid var(--border);
    align-items: center;
  }
</style>
