<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import {
    monitoringChecks,
    monitoringServers,
    selectedServerId,
    setSelectedServer,
    monitoringServerSearch,
  } from '$lib/stores/monitoring';
  import { objectsChoice, setObjectsChoice } from '$lib/stores/monitorObjects';
  import { groupChecksByServerWithSummary } from '$lib/models/monitoring';
  import type { ObjectOrder } from '$lib/models/monitorObjects';
  import MonServerListItem from './MonServerListItem.svelte';
  import Segmented from '../ui/Segmented.svelte';
  import { t } from '$lib/i18n';

  interface Props {
    /** Called after a server was picked: the phone layout closes its drawer. */
    onPicked?: () => void;
  }

  let { onPicked }: Props = $props();

  // The search field lives in the overview toolbar and filters list and grid alike; the order
  // is the list's own and holds for the session (R-1560).
  let groups = $derived(
    groupChecksByServerWithSummary(
      $monitoringChecks,
      $monitoringServers,
      $monitoringServerSearch,
      $objectsChoice.servers,
    ),
  );
  let selected = $derived($selectedServerId);
  let orderOptions = $derived([
    { value: 'state', label: $t('monitoring.objects.order.state') },
    { value: 'name', label: $t('monitoring.objects.order.name') },
  ]);

  function pick(key: string): void {
    setSelectedServer(key);
    onPicked?.();
  }
</script>

<div class="mon-srv-list">
  <div class="mon-srv-order">
    <Segmented
      options={orderOptions}
      value={$objectsChoice.servers}
      label={$t('monitoring.serverList.order')}
      onChange={(v) => setObjectsChoice({ servers: v as ObjectOrder })}
    />
  </div>
  {#if groups.length === 0}
    <div class="mon-srv-empty">{$t('monitoring.serverList.empty')}</div>
  {:else}
    {#each groups as group (group.key)}
      <MonServerListItem {group} selected={selected === group.key} onSelect={pick} />
    {/each}
  {/if}
</div>

<style>
  .mon-srv-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .mon-srv-order {
    margin-bottom: var(--sp-2);
  }
  .mon-srv-empty {
    padding: var(--sp-4);
    color: var(--text-muted);
    font-size: var(--text-sm);
    text-align: center;
  }
</style>
