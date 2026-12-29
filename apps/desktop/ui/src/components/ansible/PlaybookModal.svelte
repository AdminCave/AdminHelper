<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { confirmDialog } from '../ui/ConfirmDialog.svelte';
  import { discardGuard } from '../ui/discard';
  import Modal from '../ui/Modal.svelte';
  import { errMsg } from '$lib/utils/errors';
  import type { Playbook } from '$lib/api/types';
  import {
    emptyPlaybookForm,
    playbookToForm,
    parseTags,
    formToInput,
    validatePlaybookForm,
    type PlaybookForm,
  } from '$lib/models/playbook';
  import { ansibleApi } from '$lib/api/ansible';
  import { session } from '$lib/stores/session';
  import { reportError, showStatus } from '$lib/stores/statusBar';
  import { t } from '$lib/i18n';

  interface Props {
    target: Playbook | null;
    onClose: () => void;
    onSaved: () => void;
  }
  let { target, onClose, onSaved }: Props = $props();

  // Read once: the caller mounts this dialog on each opening (R-0715).
  // svelte-ignore state_referenced_locally
  const playbook = target;
  let form = $state<PlaybookForm>(playbook ? playbookToForm(playbook, '') : emptyPlaybookForm());
  let tagsInput = $state((playbook?.tags ?? []).join(', '));
  let saving = $state(false);

  // What the form held on opening: a dismiss by backdrop or Escape with anything else asks
  // first (R-2066). Cancel and × stay a plain close.
  const fields = (f: PlaybookForm): string => JSON.stringify([f, tagsInput]);
  // svelte-ignore state_referenced_locally
  let pristine = fields(form);
  const discard = discardGuard();

  let isNew = $derived(target === null);

  if (playbook && $session) {
    // svelte-ignore state_referenced_locally
    const opened = { ...form };
    ansibleApi
      .fetchContent($session, playbook.id)
      .then((data) => {
        form = { ...form, content: data.content };
        // The content arrives later; what was typed meanwhile still counts as a change.
        pristine = JSON.stringify([
          { ...opened, content: data.content },
          (playbook.tags ?? []).join(', '),
        ]);
      })
      .catch((err) => reportError(errMsg(err)));
  }

  async function onSave(): Promise<void> {
    const s = $session;
    if (!s) return;
    const next: PlaybookForm = { ...form, tags: parseTags(tagsInput) };
    const result = validatePlaybookForm(next);
    if (!result.ok) {
      reportError(result.message ?? $t('infra.validation.failed'));
      return;
    }
    saving = true;
    try {
      const input = formToInput(next);
      if (next.id) {
        await ansibleApi.updatePlaybook(s, next.id, input);
        showStatus($t('ansible.edit.updated'));
      } else {
        await ansibleApi.createPlaybook(s, input);
        showStatus($t('ansible.edit.created'));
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
    if (!s || !playbook) return;
    const confirmed = await confirmDialog(
      $t('ansible.edit.deleteConfirm', { name: playbook.name }),
      {
        confirmLabel: $t('action.delete'),
      },
    );
    if (!confirmed) return;
    saving = true;
    try {
      await ansibleApi.removePlaybook(s, playbook.id);
      showStatus($t('ansible.edit.deleted'));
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
  title={isNew ? $t('ansible.edit.new') : form.name || $t('ansible.edit.edit')}
  width="720px"
  {onClose}
  canDismiss={() => discard.confirm(fields(form) !== pristine)}
>
  <div class="form-grid">
    <label class="field">
      <span class="field-label">{$t('ansible.edit.name')}</span>
      <input type="text" bind:value={form.name} required />
    </label>

    <label class="field">
      <span class="field-label">{$t('ansible.edit.filename')}</span>
      <input type="text" bind:value={form.filename} placeholder="deploy.yml" required />
    </label>

    <label class="field" style="grid-column: span 2;">
      <span class="field-label">{$t('ansible.edit.description')}</span>
      <input type="text" bind:value={form.description} />
    </label>

    <label class="field" style="grid-column: span 2;">
      <span class="field-label">{$t('infra.field.tags')}</span>
      <input type="text" bind:value={tagsInput} placeholder={$t('infra.field.tags.placeholder')} />
    </label>

    <label class="field" style="grid-column: span 2;">
      <span class="field-label">{$t('ansible.edit.content')}</span>
      <textarea class="yaml" rows="14" spellcheck="false" bind:value={form.content}></textarea>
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
  .field-label {
    font-size: 12px;
    color: var(--text-muted);
  }
  .field input,
  .field textarea {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-2) var(--sp-3);
    font-size: 13px;
    font-family: inherit;
  }
  .field textarea.yaml {
    font-family: var(--font-mono, monospace);
    resize: vertical;
  }
  .field input:focus,
  .field textarea:focus {
    outline: 1px solid var(--accent);
  }
</style>
