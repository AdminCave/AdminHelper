<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // What a view shows while its data is not there: loading, or the reason it did not load and a
  // way to load again, so a failed load never reads as "there is nothing".
  import Button from './Button.svelte';
  import { t } from '$lib/i18n';

  interface Props {
    loading: boolean;
    error: unknown;
    onRetry: () => void;
  }

  let { loading, error, onRetry }: Props = $props();

  const reason = $derived(error instanceof Error ? error.message : $t('error.generic'));
</script>

{#if loading || !error}
  <p class="muted">{$t('state.loading')}</p>
{:else}
  <div class="load-error" role="alert">
    <p>{$t('state.loadFailed', { error: reason })}</p>
    <Button variant="secondary" onclick={onRetry}>{$t('action.retry')}</Button>
  </div>
{/if}

<style>
  .muted {
    color: var(--text-muted);
  }
  .load-error {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-4);
    padding: var(--space-8);
    color: var(--danger);
    text-align: center;
  }
  .load-error p {
    margin: 0;
  }
</style>
