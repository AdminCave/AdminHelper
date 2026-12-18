<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { auth } from '$lib/stores/auth';
  import { ApiError } from '$lib/api/types';
  import { t, toggleLanguage, language } from '$lib/i18n';
  import Button from '$lib/components/ui/Button.svelte';
  import FormField from '$lib/components/ui/FormField.svelte';
  import Input from '$lib/components/ui/Input.svelte';
  import Panel from '$lib/components/ui/Panel.svelte';

  let username = $state('');
  let password = $state('');
  let error = $state('');
  let submitting = $state(false);
  // The first admin's setup. The token stays in this form's state and goes only to the request.
  let setup = $state(false);
  let setupToken = $state('');
  let setupRepeat = $state('');

  function toggleSetup() {
    setup = !setup;
    setupToken = '';
    setupRepeat = '';
    error = '';
  }

  $effect(() => {
    document.title = `${$t('login.submit')} · AdminHelper`;
  });

  async function onSubmit(e: SubmitEvent) {
    e.preventDefault();
    error = '';
    submitting = true;
    try {
      await auth.login(username, password);
    } catch (err) {
      if (err instanceof Error) {
        // A login 401 carries the server's credential message (the /auth/ path
        // skips the refresh-retry branch in client.ts), not a session expiry.
        error = err.message;
      } else {
        error = $t('login.failed');
      }
    } finally {
      submitting = false;
    }
  }

  async function onSetup(e: SubmitEvent) {
    e.preventDefault();
    error = '';
    if (password !== setupRepeat) {
      error = $t('login.setup.mismatch');
      return;
    }
    submitting = true;
    try {
      await auth.bootstrap(setupToken, username, password);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) error = $t('login.setup.done');
      else if (err instanceof ApiError && err.status === 401) error = $t('login.setup.badToken');
      else if (err instanceof Error) error = err.message;
      else error = $t('login.setup.failed');
    } finally {
      submitting = false;
    }
  }
</script>

<div class="login-page">
  <div class="login-card">
    <Panel pad={32}>
      <div class="head">
        <svg class="logo" viewBox="0 0 100 100" fill="currentColor" aria-hidden="true">
          <path
            fill-rule="evenodd"
            clip-rule="evenodd"
            d="M28 0C12.536 0 0 12.536 0 28v44c0 15.464 12.536 28 28 28h44c15.464 0 28-12.536 28-28V28C100 12.536 87.464 0 72 0H28Zm22 26.5L24.5 52a6 6 0 0 0 8.485 8.485L50 43.97l16.515 16.515A6 6 0 0 0 75 51.999L50 26.5ZM31 66a6 6 0 0 0 0 12h38a6 6 0 0 0 0-12H31Z"
          />
        </svg>
        <h1 class="brand-text">Admin<span class="brand-light">Helper</span></h1>
        <Button variant="ghost" size="sm" class="lang" onclick={toggleLanguage}>
          {$language === 'de' ? 'EN' : 'DE'}
        </Button>
      </div>
      {#if setup}
        <form class="login-form" onsubmit={onSetup}>
          <p class="setup-hint">{$t('login.setup.hint')}</p>
          <FormField label={$t('login.setup.token')} id="setupToken">
            <Input bind:value={setupToken} type="password" autocomplete="off" required />
          </FormField>
          <FormField label={$t('login.username')} id="setupUser">
            <Input bind:value={username} autocomplete="username" required />
          </FormField>
          <FormField label={$t('login.password')} id="setupPass">
            <Input bind:value={password} type="password" autocomplete="new-password" required />
          </FormField>
          <FormField label={$t('login.setup.repeat')} id="setupRepeat">
            <Input bind:value={setupRepeat} type="password" autocomplete="new-password" required />
          </FormField>
          {#if error}
            <div class="login-error" role="alert">{error}</div>
          {/if}
          <Button
            type="submit"
            variant="primary"
            fullWidth
            loading={submitting}
            disabled={submitting}
          >
            {$t('login.setup.submit')}
          </Button>
        </form>
      {:else}
        <form class="login-form" onsubmit={onSubmit}>
          <FormField label={$t('login.username')} id="loginUser">
            <Input bind:value={username} autocomplete="username" placeholder="admin" required />
          </FormField>
          <FormField label={$t('login.password')} id="loginPass">
            <Input bind:value={password} type="password" autocomplete="current-password" required />
          </FormField>
          {#if error}
            <div class="login-error" role="alert">{error}</div>
          {/if}
          <Button
            type="submit"
            variant="primary"
            fullWidth
            loading={submitting}
            disabled={submitting}
          >
            {$t('login.submit')}
          </Button>
        </form>
      {/if}
      <Button variant="ghost" size="sm" class="setup-toggle" onclick={toggleSetup}>
        {setup ? $t('login.setup.back') : $t('login.setup.open')}
      </Button>
    </Panel>
  </div>
</div>

<style>
  .login-page {
    position: fixed;
    inset: 0;
    z-index: 10;
    display: grid;
    place-items: center;
    padding: var(--space-6);
    background: var(--bg);
  }
  .login-card {
    width: min(420px, 100%);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-pop);
  }
  .head {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    margin-bottom: var(--space-6);
  }
  .logo {
    width: 40px;
    height: 40px;
    flex-shrink: 0;
    color: var(--text-strong);
  }
  .brand-text {
    color: var(--text-strong);
    font-size: 21px;
    font-weight: 600;
    letter-spacing: -0.03em;
  }
  .brand-light {
    font-weight: 300;
  }
  .head :global(.lang) {
    margin-left: auto;
  }
  .login-form {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }
  .setup-hint {
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  :global(.setup-toggle) {
    margin-top: var(--space-4);
  }
  .login-error {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--danger-border);
    border-radius: var(--radius-md);
    background: var(--danger-bg);
    color: var(--danger);
    font-size: var(--text-sm);
  }
</style>
