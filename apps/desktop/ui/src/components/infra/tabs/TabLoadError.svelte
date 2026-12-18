<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<!-- A server tab whose list did not load says so and offers a retry, in place of its empty state. -->
<script lang="ts">
  import { t } from '$lib/i18n';
  import Button from '../../ui/Button.svelte';
  import Callout from '../../ui/Callout.svelte';

  interface Props {
    message: string;
    onRetry: () => void;
  }
  let { message, onRetry }: Props = $props();
</script>

<div role="alert" data-testid="tab-load-error">
  <Callout tone="danger">
    {$t('infra.tab.loadError', { message })}
    {#snippet action()}
      <Button size="sm" variant="secondary" onclick={onRetry}>{$t('action.retry')}</Button>
    {/snippet}
  </Callout>
</div>
