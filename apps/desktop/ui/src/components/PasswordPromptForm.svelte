<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { resolvePrompt } from '$lib/stores/passwordPrompt';
  import type { Connection } from '$lib/bridge/types';
  import { t } from '$lib/i18n';
  import Modal from './ui/Modal.svelte';

  interface Props {
    connection: Connection | null;
    allowRemember: boolean;
  }
  let { connection, allowRemember }: Props = $props();

  // Read once: this component mounts for each request (PasswordPrompt.svelte).
  // svelte-ignore state_referenced_locally
  let username = $state(connection?.username ?? '');
  // svelte-ignore state_referenced_locally
  let domain = $state(connection?.domain ?? '');
  let password = $state('');
  let remember = $state(false);

  // The user name is there already: the password is what is asked for. Focused as the content
  // mounts, before the dialog looks for its first control.
  function focus(node: HTMLElement): void {
    node.focus();
  }

  function onCancel(): void {
    resolvePrompt({ cancelled: true });
  }

  function onConfirm(): void {
    if (!connection) return;
    if (!username || !password) return;
    const updated = {
      ...connection,
      username: username.trim(),
      domain: domain.trim() || null,
    };
    resolvePrompt({
      cancelled: false,
      updated,
      password,
      remember: allowRemember && remember,
    });
  }

  function onKeydown(e: KeyboardEvent): void {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    onConfirm();
  }
</script>

<Modal
  open
  top
  title={$t('passwordPrompt.title')}
  width="420px"
  panelClass="pw-panel"
  onClose={onCancel}
>
  <!-- Enter in a field connects; the buttons keep their own Enter. -->
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="pw-fields" onkeydown={onKeydown}>
    <p class="pw-hint">
      {allowRemember ? $t('passwordPrompt.hint.withRemember') : $t('passwordPrompt.hint.default')}
    </p>

    <label class="field">
      <span class="field-label">{$t('passwordPrompt.username')}</span>
      <input type="text" bind:value={username} required />
    </label>

    <label class="field">
      <span class="field-label">{$t('passwordPrompt.domain')}</span>
      <input type="text" bind:value={domain} />
    </label>

    <label class="field">
      <span class="field-label">{$t('passwordPrompt.password')}</span>
      <input type="password" bind:value={password} use:focus required />
    </label>

    {#if allowRemember}
      <label class="field checkbox">
        <input type="checkbox" bind:checked={remember} />
        <span>{$t('passwordPrompt.remember')}</span>
      </label>
    {/if}
  </div>

  {#snippet footer()}
    <div style="flex: 1;"></div>
    <button class="btn" onclick={onCancel}>{$t('action.cancel')}</button>
    <button class="btn primary" onclick={onConfirm}>{$t('action.connect')}</button>
  {/snippet}
</Modal>

<style>
  .pw-fields {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .pw-hint {
    color: var(--text-muted);
    margin: 0 0 var(--sp-2);
    font-size: 13px;
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .field.checkbox {
    flex-direction: row;
    align-items: center;
  }
  .field-label {
    font-size: 12px;
    color: var(--text-muted);
  }
  .field input {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-2) var(--sp-3);
    font-size: 13px;
    font-family: inherit;
  }
  .field input:focus {
    outline: 1px solid var(--accent);
  }
</style>
