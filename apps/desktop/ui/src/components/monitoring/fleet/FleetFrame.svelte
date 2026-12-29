<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script module lang="ts">
  import type { MonitorObject } from '$lib/api/types';

  /** What a view over the fleet gets from its frame, next to the objects of monitorFleet. */
  export interface Fleet {
    /** The time "seit" counts from. */
    now: Date;
    /** The id of the object in the drawer. */
    selected: string | null;
    open: (object: MonitorObject, opener: HTMLElement | null) => void;
    /** Asks for an exception of this object. */
    except: (object: MonitorObject) => void;
  }
</script>

<script lang="ts">
  // What the tabs across the fleet share (R-1886): the objects of every server with their loading
  // and error state, the drawer of one object, and the dialogs its actions and the exception
  // button open. The dialogs sit here and not in a row: a refresh or a filter can take the row
  // away while the user types.
  import { onMount, tick, type Snippet } from 'svelte';
  import Button from '../../ui/Button.svelte';
  import Callout from '../../ui/Callout.svelte';
  import EmptyState from '../../ui/EmptyState.svelte';
  import Skeleton from '../../ui/Skeleton.svelte';
  import ExceptionDialog from '../ExceptionDialog.svelte';
  import MonitorCheckModal from '../MonitorCheckModal.svelte';
  import ObjectDrawer from '../objects/ObjectDrawer.svelte';
  import { t } from '$lib/i18n';
  import { objectId } from '$lib/models/monitorObjects';
  import { monitorFleet, reloadFleet, useFleet } from '$lib/stores/monitorFleet';
  import {
    checkEditor,
    closeCheckEditor,
    loadMonitoring,
    monitoring,
    monitoringServers,
  } from '$lib/stores/monitoring';

  interface Props {
    /** The time "seit" counts from; by default the moment the objects came in. */
    now?: Date;
    children: Snippet<[Fleet]>;
  }

  let { now, children }: Props = $props();

  onMount(() => useFleet());

  const st = $derived($monitorFleet);
  const clock = $derived.by(() => {
    void st.objects;
    return now ?? new Date();
  });

  let selected = $state<string | null>(null);
  let opener: HTMLElement | null = null;
  const opened = $derived(
    selected === null ? undefined : st.objects.find((o) => objectId(o) === selected),
  );
  // An object that is gone must not reopen the drawer when it comes back.
  $effect(() => {
    if (selected !== null && !opened) selected = null;
  });
  const openedServer = $derived.by(() => {
    const s = opened && $monitoringServers.find((x) => x.id === opened.serverId);
    return s ? s.name || s.hostname || s.id : (opened?.serverId ?? undefined);
  });
  const catalogRules = $derived.by(() => {
    const check = opened && $monitoring.checks.find((c) => c.id === opened.checkId);
    return !!check?.moduleId && check.checkType === 'probe';
  });

  function open(object: MonitorObject, from: HTMLElement | null): void {
    selected = objectId(object);
    opener = from;
  }

  async function close(): Promise<void> {
    selected = null;
    await tick();
    if (opener?.isConnected) opener.focus();
    opener = null;
  }

  let excepted = $state.raw<MonitorObject | null>(null);
</script>

<div class="fleet">
  {#if st.error}
    <div role="alert">
      <Callout tone="danger">
        {$t('monitoring.objects.loadError', { message: st.error })}
        {#snippet action()}
          <Button
            size="sm"
            variant="secondary"
            loading={st.loading}
            onclick={() => void reloadFleet()}>{$t('action.retry')}</Button
          >
        {/snippet}
      </Callout>
    </div>
  {/if}
  {#if st.truncated}
    <Callout tone="warning">{$t('monitoring.fleet.truncated')}</Callout>
  {/if}
  {#if !st.loaded}
    <div class="fleet-loading" aria-busy="true">
      <span class="sr-only">{$t('monitoring.objects.loading')}</span>
      <Skeleton height={36} count={8} gap={6} />
    </div>
  {:else if st.objects.length === 0}
    {#if !st.error}<EmptyState description={$t('monitoring.fleet.empty')} />{/if}
  {:else}
    {@render children({
      now: clock,
      selected,
      open,
      except: (object) => (excepted = object),
    })}
  {/if}
</div>

{#if excepted}
  <ExceptionDialog anchor={excepted} onClose={() => (excepted = null)} />
{/if}

{#if $checkEditor.open}
  <MonitorCheckModal
    target={$checkEditor.target}
    serverId={$checkEditor.serverId}
    onClose={closeCheckEditor}
    onSaved={() => void loadMonitoring()}
  />
{/if}

{#if opened}
  {#key selected}
    <ObjectDrawer
      object={opened}
      objects={$monitorFleet.objects}
      now={clock}
      serverName={openedServer}
      {catalogRules}
      onClose={() => void close()}
    />
  {/key}
{/if}

<style>
  .fleet {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    min-width: 0;
  }
</style>
