<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { formatBytes } from '$lib/utils/formatBytes';
  import Modal from '$lib/components/ui/Modal.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import Dot from '$lib/components/ui/Dot.svelte';
  import EmptyState from '$lib/components/ui/EmptyState.svelte';
  import LoadState from '$lib/components/ui/LoadState.svelte';
  import { t } from '$lib/i18n';
  import * as api from '$lib/api/frp';
  import type { FrpStatus } from '$lib/api/types';

  interface Props {
    open: boolean;
    onClose: () => void;
  }

  let { open, onClose }: Props = $props();

  let status = $state<FrpStatus | null>(null);
  let loading = $state(false);
  let loadError = $state<unknown>(null);

  // Sequence guard: repeatedly opening/refreshing can leave several status
  // requests in flight; a stale response must not overwrite a newer one.
  let refreshGen = 0;

  let content = $state<HTMLElement>();

  // The retry button leaves the page while the status loads: focus would drop to the body,
  // outside the dialog. It waits on the content instead.
  function retry() {
    content?.focus();
    void refresh();
  }

  $effect(() => {
    if (open) {
      void refresh();
    } else {
      status = null;
      loadError = null;
    }
  });

  async function refresh() {
    const gen = ++refreshGen;
    loading = true;
    try {
      const result = await api.status();
      if (gen !== refreshGen) return;
      status = result;
      loadError = null;
    } catch (err) {
      if (gen !== refreshGen) return;
      // A failed refresh must not leave the last good table up as if it were current.
      status = null;
      loadError = err;
    } finally {
      if (gen === refreshGen) loading = false;
    }
  }
</script>

<Modal {open} title={$t('frp.status.title')} width="820px" {onClose}>
  <div class="content" tabindex="-1" bind:this={content}>
    {#if loading || !status}
      <LoadState {loading} error={loadError} onRetry={retry} />
    {:else if status.error}
      <p class="failed" role="alert">
        {$t('frp.status.unreachable', { error: status.error })}
      </p>
    {:else if !status.proxies || status.proxies.length === 0}
      <EmptyState message={$t('frp.status.noProxies')} framed={false} />
    {:else}
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>{$t('frp.status.state')}</th>
              <th>{$t('label.name')}</th>
              <th>{$t('label.type')}</th>
              <th>{$t('frp.status.connections')}</th>
              <th>{$t('frp.status.trafficIn')}</th>
              <th>{$t('frp.status.trafficOut')}</th>
            </tr>
          </thead>
          <tbody>
            {#each status.proxies as p (p.name)}
              {@const online = p.status === 'online'}
              <tr>
                <td>
                  <span class="state">
                    <Dot st={online ? 'ok' : 'crit'} />
                    {online ? $t('frp.status.online') : $t('frp.status.offline')}
                  </span>
                </td>
                <!-- frps knows the proxy as "{server-id}.{tunnel-id}" (R-1210): the tunnel's name reads. -->
                <td>{p.tunnel?.name ?? p.name}</td>
                <td>{p.type || '-'}</td>
                <td>{p.curConns ?? 0}</td>
                <td>{formatBytes(p.todayTrafficIn ?? 0)}</td>
                <td>{formatBytes(p.todayTrafficOut ?? 0)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}
  </div>
  {#snippet footer()}
    <Button variant="ghost" onclick={refresh}>{$t('action.refresh')}</Button>
    <Button variant="secondary" onclick={onClose}>{$t('action.close')}</Button>
  {/snippet}
</Modal>

<style>
  .failed {
    color: var(--danger);
  }

  .content:focus {
    outline: none;
  }

  .state {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
