<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { confirmDialog } from '../ui/ConfirmDialog.svelte';
  import { discardGuard } from '../ui/discard';
  import Modal from '../ui/Modal.svelte';
  import type { MonitoringTemplateFull, ServerInput, ServerPlatform } from '$lib/api/types';
  import {
    emptyServerInput,
    serverToInput,
    parseTags,
    normalizeServerInput,
    validateServerInput,
    SERVER_PLATFORMS,
  } from '$lib/models/infra';
  import { monitoringApi } from '$lib/api/monitoring';
  import { currentSession } from '$lib/stores/session';
  import { serverEditor, closeServerEditor, saveServer, deleteServer } from '$lib/stores/infra';
  import { reportError } from '$lib/stores/statusBar';
  import { t } from '$lib/i18n';

  // Read once: the page mounts this dialog on each opening (R-0715).
  const target = $serverEditor.target;
  const editingId = target?.id ?? null;
  const isNew = target === null;
  let form = $state<ServerInput>(target ? serverToInput(target) : emptyServerInput());
  let tagsInput = $state((target?.tags ?? []).join(', '));
  let saving = $state(false);
  let monitoringTemplateId = $state('');
  let templates = $state<MonitoringTemplateFull[]>([]);

  // What the form held on opening: a dismiss by backdrop or Escape with anything else asks
  // first (R-2066). Cancel and × stay a plain close.
  const fields = (): string => JSON.stringify([form, tagsInput, monitoringTemplateId]);
  const pristine = fields();
  const discard = discardGuard();

  // Built-ins first, then alphabetically — the standard templates are the
  // expected choice for a fresh server.
  let templateOptions = $derived(
    [...templates].sort(
      (a, b) =>
        Number(Boolean(b.builtinSlug)) - Number(Boolean(a.builtinSlug)) ||
        a.name.localeCompare(b.name),
    ),
  );

  async function loadTemplateOptions(): Promise<void> {
    const s = currentSession();
    if (!s) return;
    try {
      const tpls = await monitoringApi.fetchTemplates(s);
      templates = Array.isArray(tpls) ? tpls : [];
    } catch {
      // Silent: monitoring being unreachable must not nag while creating a
      // server — the dropdown simply stays empty.
      templates = [];
    }
  }

  if (isNew) void loadTemplateOptions();

  async function onSave(): Promise<void> {
    const input = normalizeServerInput({ ...form, tags: parseTags(tagsInput) });
    const result = validateServerInput(input);
    if (!result.ok) {
      reportError(result.message ?? $t('infra.validation.failed'));
      return;
    }
    saving = true;
    const ok = await saveServer(input, editingId, isNew ? monitoringTemplateId || null : null);
    saving = false;
    if (ok) closeServerEditor();
  }

  async function onDelete(): Promise<void> {
    if (!target || !editingId) return;
    const confirmed = await confirmDialog($t('infra.server.deleteConfirm', { name: target.name }), {
      confirmLabel: $t('action.delete'),
    });
    if (!confirmed) return;
    saving = true;
    const ok = await deleteServer(editingId);
    saving = false;
    if (ok) closeServerEditor();
  }
</script>

<Modal
  open
  title={isNew ? $t('infra.server.new') : form.name || $t('infra.server.edit')}
  width="720px"
  onClose={closeServerEditor}
  canDismiss={() => discard.confirm(fields() !== pristine)}
>
  <div class="form-grid">
    <label class="field">
      <span class="field-label">{$t('infra.field.serverName')}</span>
      <input
        type="text"
        name="name"
        bind:value={form.name}
        placeholder={$t('infra.field.name.placeholder')}
        required
      />
    </label>

    <!-- Empty: the address follows the name (R-1210), the placeholder shows which. -->
    <label class="field">
      <span class="field-label">{$t('infra.field.address')}</span>
      <input
        type="text"
        name="hostname"
        bind:value={form.hostname}
        placeholder={form.name.trim() || $t('infra.field.address.placeholder')}
      />
    </label>

    <label class="field">
      <span class="field-label">{$t('infra.field.osType')}</span>
      <select
        name="osType"
        value={form.os_type ?? ''}
        onchange={(e) => {
          const v = (e.currentTarget as HTMLSelectElement).value;
          form = { ...form, os_type: v === '' ? null : (v as ServerPlatform) };
        }}
      >
        <option value="">{$t('infra.field.osType.none')}</option>
        {#each SERVER_PLATFORMS as p (p)}
          <option value={p}>{$t(`infra.prov.platform.${p}`)}</option>
        {/each}
      </select>
    </label>

    <label class="field">
      <span class="field-label">{$t('infra.field.tags')}</span>
      <input
        type="text"
        name="tags"
        bind:value={tagsInput}
        placeholder={$t('infra.field.tags.placeholder')}
      />
    </label>

    {#if isNew}
      <label class="field">
        <span class="field-label">{$t('infra.field.monitoringTemplate')}</span>
        <select name="monitoringTemplate" bind:value={monitoringTemplateId}>
          <option value="">{$t('infra.field.monitoringTemplate.none')}</option>
          {#each templateOptions as tpl (tpl.id)}
            <option value={tpl.id}>{tpl.name}</option>
          {/each}
        </select>
      </label>
    {/if}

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
    <button class="btn" onclick={closeServerEditor} disabled={saving}>{$t('action.cancel')}</button>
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
