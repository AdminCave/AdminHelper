<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import Modal from '$lib/components/ui/Modal.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import FormField from '$lib/components/ui/FormField.svelte';
  import Input from '$lib/components/ui/Input.svelte';
  import { t } from '$lib/i18n';
  import { auth } from '$lib/stores/auth';
  import * as authApi from '$lib/api/auth';
  import { ApiError } from '$lib/api/types';
  import { showToast, showError } from '$lib/stores/notifications';

  interface Props {
    open: boolean;
    onClose: () => void;
  }

  let { open, onClose }: Props = $props();

  let current = $state('');
  let next = $state('');
  let repeat = $state('');
  let submitting = $state(false);

  $effect(() => {
    if (open) {
      current = '';
      next = '';
      repeat = '';
    }
  });

  async function onSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (next.length < 8) {
      showToast($t('modal.password.tooShort'), 'error');
      return;
    }
    if (next !== repeat) {
      showToast($t('modal.password.mismatch'), 'error');
      return;
    }
    submitting = true;
    try {
      await authApi.changePassword(current, next);
      // The server ended every session of the account; signing out says so at once.
      onClose();
      await auth.logout();
      showToast($t('toast.user.ownPasswordChanged'), 'info', 8000);
    } catch (err) {
      if (err instanceof ApiError && err.status === 400) {
        showToast($t('modal.password.wrongCurrent'), 'error');
      } else {
        showError(err);
      }
    } finally {
      submitting = false;
    }
  }
</script>

<Modal
  {open}
  title={$t('modal.password.title')}
  width="420px"
  guarded={current !== '' || next !== '' || repeat !== ''}
  {onClose}
>
  <form class="form" onsubmit={onSubmit} id="password-form">
    <FormField label={$t('modal.password.current')} id="pwCurrent">
      <Input type="password" required bind:value={current} autocomplete="current-password" />
    </FormField>
    <FormField label={$t('modal.password.new')} id="pwNew">
      <Input type="password" required bind:value={next} autocomplete="new-password" />
    </FormField>
    <FormField label={$t('modal.password.repeat')} id="pwRepeat">
      <Input type="password" required bind:value={repeat} autocomplete="new-password" />
    </FormField>
  </form>
  {#snippet footer()}
    <Button variant="ghost" onclick={onClose}>{$t('action.cancel')}</Button>
    <Button
      variant="primary"
      type="submit"
      loading={submitting}
      disabled={submitting}
      form="password-form"
    >
      {$t('action.save')}
    </Button>
  {/snippet}
</Modal>

<style>
  .form {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }
</style>
