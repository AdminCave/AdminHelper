<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { onMount } from 'svelte';
  import { hydrate, ready, needsLogin, loadError } from '$lib/stores/session';
  import { errMsg } from '$lib/utils/errors';
  import Button from './components/ui/Button.svelte';
  import { context } from '$lib/stores/workspace';
  import { t } from '$lib/i18n';
  import Picker from './components/Picker.svelte';
  import Login from './components/Login.svelte';
  import AppShell from './components/AppShell.svelte';
  import ConfirmDialog from './components/ui/ConfirmDialog.svelte';

  onMount(() => {
    hydrate();
  });
</script>

{#if !$ready}
  <div class="app-shell" style="display: flex; align-items: center; justify-content: center;">
    <div style="color: var(--text-muted);">{$t('loading.generic')}</div>
  </div>
{:else if $context?.launcher}
  <Picker />
{:else if $loadError}
  <!-- R-2064: without settings the app cannot go on; it says why and loads again. -->
  <div class="app-error" data-error="load" role="alert">
    <p>{$t('app.error.load', { message: $loadError })}</p>
    <Button variant="secondary" onclick={() => void hydrate()}>{$t('action.retry')}</Button>
  </div>
{:else if $needsLogin}
  <Login />
{:else}
  <!-- R-2064: a render error in the shell shows a way back instead of a blank window. -->
  <svelte:boundary onerror={(err) => console.error('app shell failed', err)}>
    <AppShell />
    {#snippet failed(error, reset)}
      <div class="app-error" data-error="app" role="alert">
        <p>{$t('app.error.render', { message: errMsg(error) })}</p>
        <Button variant="secondary" onclick={reset}>{$t('app.error.reload')}</Button>
      </div>
    {/snippet}
  </svelte:boundary>
{/if}

<!-- The login screen and the settings overlay cover the dialog's own layer: lifted to
     --z-confirm here, a question always sits above the screen that asks it. -->
<div class="confirm-layer">
  <ConfirmDialog />
</div>

<style>
  .app-error {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--sp-3);
    height: 100vh;
    padding: var(--sp-5);
    color: var(--danger);
    text-align: center;
  }
  .confirm-layer {
    position: relative;
    z-index: var(--z-confirm);
  }
</style>
