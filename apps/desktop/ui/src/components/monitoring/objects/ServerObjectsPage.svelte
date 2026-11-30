<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The new server page (ADR 0004 §3.1, R-1560): who the server is, a bar of its objects by
  // state and what is watched, its vital objects as tiles, its open problems, then every object
  // grouped by kind. It shows the objects of the server selected in the overview; the store
  // reloads them with the overview's refresh while the page is mounted.
  import { onMount, tick } from 'svelte';
  import Button from '../../ui/Button.svelte';
  import Callout from '../../ui/Callout.svelte';
  import Dot from '../../ui/Dot.svelte';
  import EmptyState from '../../ui/EmptyState.svelte';
  import Segmented from '../../ui/Segmented.svelte';
  import Skeleton from '../../ui/Skeleton.svelte';
  import KindGroups from './KindGroups.svelte';
  import Meter from './Meter.svelte';
  import ObjectDrawer from './ObjectDrawer.svelte';
  import ObjectRow from './ObjectRow.svelte';
  import StatusBar from './StatusBar.svelte';
  import { t } from '$lib/i18n';
  import {
    STATUS_ORDER,
    coverage,
    formatValue,
    kindLabel,
    metricLabel,
    objectId,
    problems,
    statusCounts,
    statusLabel,
    statusRank,
    tiles,
    type ObjectOrder,
  } from '$lib/models/monitorObjects';
  import {
    activateObjects,
    deactivateObjects,
    monitorObjects,
    objectsChoice,
    reloadObjects,
    setObjectsChoice,
  } from '$lib/stores/monitorObjects';
  import { monitoring, monitoringServers } from '$lib/stores/monitoring';

  interface Props {
    /** The time "seit" counts from; by default the moment the objects came in. */
    now?: Date;
  }

  let { now }: Props = $props();

  onMount(() => {
    activateObjects();
    return deactivateObjects;
  });

  const st = $derived($monitorObjects);
  const objects = $derived(st.objects);
  const server = $derived($monitoringServers.find((s) => s.id === st.serverId));
  const name = $derived(server ? server.name || server.hostname || server.id : (st.serverId ?? ''));
  // Until the host object of P2e, who the server is comes from the server's own data.
  const identity = $derived(
    [
      server && server.hostname !== name ? server.hostname : '',
      server?.osType ? $t(`infra.prov.platform.${server.osType}`) : '',
    ]
      .filter(Boolean)
      .join(' · '),
  );
  const clock = $derived.by(() => {
    void objects;
    return now ?? new Date();
  });
  const summary = $derived(statusCounts(objects));
  const worst = $derived(STATUS_ORDER.find((s) => summary.counts[s] > 0) ?? 'ok');
  const cover = $derived(coverage(objects));
  const vitals = $derived(tiles(objects));
  const issues = $derived(problems(objects));

  let selected = $state<string | null>(null);
  // "Alle aufklappen" holds for the server it was pressed on.
  let allOpenFor = $state<string | null>(null);
  const allOpen = $derived(allOpenFor !== null && allOpenFor === st.serverId);

  function select(id: string): void {
    selected = id;
  }

  // The drawer shows the selected object while the server has it.
  const opened = $derived(
    selected === null ? undefined : objects.find((o) => objectId(o) === selected),
  );
  const catalogRules = $derived.by(() => {
    const check = opened && $monitoring.checks.find((c) => c.id === opened.checkId);
    return !!check?.moduleId && check.checkType === 'probe';
  });

  // A row hands only its id to the page; the click tells which element opened the drawer,
  // so the focus can go back to it.
  let root: HTMLElement | undefined = $state();
  let opener: HTMLElement | null = null;
  function remember(e: MouseEvent): void {
    const el = (e.target as Element | null)?.closest<HTMLElement>('[data-key]');
    if (el) opener = el;
  }
  $effect(() => {
    const el = root;
    if (!el) return;
    el.addEventListener('click', remember, true);
    return () => el.removeEventListener('click', remember, true);
  });

  async function close(): Promise<void> {
    selected = null;
    await tick();
    if (opener?.isConnected) opener.focus();
    opener = null;
  }

  const look = (s: string) => STATUS_ORDER[statusRank(s)];
</script>

<div class="page-objects" bind:this={root}>
  <header class="head" data-worst={st.loaded && objects.length ? worst : undefined}>
    <div class="title">
      {#if st.loaded && objects.length}
        <Dot st={worst} size={12} ring label={statusLabel($t, worst)} />
      {/if}
      <h2>{name}</h2>
    </div>
    {#if identity}<p class="identity">{identity}</p>{/if}
    {#if st.loaded && objects.length}
      <div class="sv-bar">
        <StatusBar counts={summary.counts} hidden={summary.hidden} height={8} grow />
      </div>
      <p class="coverage" data-testid="coverage">
        {$t('monitoring.objects.coverage', {
          watched: cover.watched,
          hidden: cover.hidden,
          notCollected: cover.notCollected,
        })}
      </p>
    {/if}
  </header>

  {#if st.error}
    <div role="alert">
      <Callout tone="danger">
        {$t('monitoring.objects.loadError', { message: st.error })}
        {#snippet action()}
          <Button
            size="sm"
            variant="secondary"
            loading={st.loading}
            onclick={() => void reloadObjects()}>{$t('action.retry')}</Button
          >
        {/snippet}
      </Callout>
    </div>
  {:else if !st.loaded}
    <div class="loading" aria-busy="true">
      <span class="sr-only">{$t('monitoring.objects.loading')}</span>
      <div class="loading-tiles">
        {#each [0, 1, 2, 3] as i (i)}<Skeleton height={84} radius="var(--radius-lg)" />{/each}
      </div>
      <Skeleton height={36} count={5} gap={6} />
    </div>
  {:else if objects.length === 0}
    <EmptyState description={$t('monitoring.objects.empty')} />
  {:else}
    {#if vitals.length > 0}
      <div class="vitals" role="group" aria-label={$t('monitoring.objects.vitals')}>
        {#each vitals as v, i (objectId(v))}
          {@const m = v.metrics[0]}
          <button
            type="button"
            class="vital"
            data-status={look(v.status)}
            data-vital={v.kind}
            data-key={v.key}
            style:--i={i}
            class:selected={selected === objectId(v)}
            aria-haspopup="dialog"
            onclick={() => select(objectId(v))}
          >
            <span class="v-head">
              <Dot st={look(v.status)} size={6} label={statusLabel($t, v.status)} />
              {kindLabel($t, v.kind)}
            </span>
            {#if m}
              <span class="v-value">{formatValue($t, m)}</span>
              <span class="v-meta">
                <span class="v-label">{metricLabel($t, m.key)}</span>
                <Meter metric={m} width={72} />
              </span>
            {:else}
              <span class="v-value">{statusLabel($t, v.status)}</span>
            {/if}
            <span class="v-reason" title={v.reason}>{v.reason}</span>
          </button>
        {/each}
      </div>
    {/if}

    <section class="block" aria-labelledby="objects-problems">
      <h3 id="objects-problems">
        {$t('monitoring.objects.problems')} <span class="count">{issues.length}</span>
      </h3>
      {#if issues.length === 0}
        <p class="none">{$t('monitoring.objects.noProblems')}</p>
      {:else}
        <div class="list-box">
          {#each issues as o (objectId(o))}
            <ObjectRow object={o} now={clock} selected={selected === objectId(o)} onOpen={select} />
          {/each}
        </div>
      {/if}
    </section>

    <section class="block" aria-labelledby="objects-all">
      <div class="objects-head">
        <h3 id="objects-all">
          {$t('monitoring.objects.objects')} <span class="count">{objects.length}</span>
        </h3>
        <Segmented
          options={[
            { value: 'state', label: $t('monitoring.objects.order.state') },
            { value: 'name', label: $t('monitoring.objects.order.name') },
          ]}
          value={$objectsChoice.groups}
          label={$t('monitoring.objects.order')}
          onChange={(v) => setObjectsChoice({ groups: v as ObjectOrder })}
        />
        <button
          type="button"
          class="toggle"
          aria-pressed={allOpen}
          onclick={() => (allOpenFor = allOpen ? null : st.serverId)}
          >{allOpen ? $t('monitoring.objects.closeAll') : $t('monitoring.objects.openAll')}</button
        >
      </div>
      {#key st.serverId}
        <KindGroups
          {objects}
          now={clock}
          order={$objectsChoice.groups}
          {selected}
          open={allOpen}
          onOpen={select}
        />
      {/key}
    </section>
  {/if}
</div>

{#if opened}
  {#key objectId(opened)}
    <ObjectDrawer object={opened} now={clock} {catalogRules} onClose={() => void close()} />
  {/key}
{/if}

<style>
  .head {
    margin-bottom: var(--space-5);
    padding: var(--space-4) var(--space-5);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
  }
  .head[data-worst='critical'] {
    border-color: var(--danger-border);
    box-shadow: inset 0 3px 0 var(--danger);
  }
  .head[data-worst='warning'] {
    border-color: var(--warning-border);
    box-shadow: inset 0 3px 0 var(--warning);
  }
  .title {
    display: flex;
    align-items: center;
    gap: var(--space-3);
  }
  h2 {
    margin: 0;
    font-size: var(--text-2xl);
    color: var(--text-strong);
  }
  .identity,
  .coverage {
    margin: var(--space-1) 0 0;
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .coverage {
    color: var(--text-subtle);
  }
  .sv-bar {
    max-width: 480px;
    margin-top: var(--space-3);
  }
  .loading {
    display: flex;
    flex-direction: column;
    gap: var(--space-5);
  }
  .loading-tiles {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: var(--space-3);
  }
  .vitals {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: var(--space-3);
    margin-bottom: var(--space-6);
  }
  .vital {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
    color: var(--text);
    font: inherit;
    text-align: left;
    cursor: pointer;
    animation: rise 380ms var(--ease-out) backwards;
    animation-delay: calc(80ms + var(--i) * 60ms);
    transition:
      border-color var(--dur-fast) var(--ease-standard),
      box-shadow var(--dur-base) var(--ease-out),
      transform var(--dur-base) var(--ease-out);
  }
  .vital:hover {
    border-color: var(--border-hover);
    box-shadow: var(--shadow-md);
    transform: translateY(-2px);
  }
  .vital.selected {
    background: var(--surface-active);
  }
  .vital[data-status='critical'] {
    border-color: var(--danger-border);
    background: var(--danger-bg);
  }
  .vital[data-status='warning'] {
    border-color: var(--warning-border);
    background: var(--warning-bg);
  }
  .v-head {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .v-value {
    font-size: var(--text-2xl);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--text-strong);
  }
  .v-meta {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-xs);
    color: var(--text-subtle);
  }
  .v-reason {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: var(--text-xs);
    color: var(--text-subtle);
  }
  .block {
    margin-bottom: var(--space-6);
  }
  h3 {
    margin: 0 0 var(--space-2);
    font-size: var(--text-base);
    color: var(--text-strong);
  }
  .count {
    color: var(--text-subtle);
    font-weight: 400;
  }
  .none {
    margin: 0;
    color: var(--text-muted);
  }
  .list-box {
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
    overflow: hidden;
  }
  .list-box :global(.row:last-child) {
    border-bottom: 0;
  }
  .objects-head {
    display: flex;
    align-items: baseline;
    gap: var(--space-3);
    margin-bottom: var(--space-2);
  }
  .objects-head h3 {
    flex: 1;
    margin: 0;
  }
  .toggle {
    padding: 0;
    border: 0;
    background: none;
    font: inherit;
    font-size: var(--text-sm);
    color: var(--accent);
    cursor: pointer;
  }
  @keyframes rise {
    from {
      opacity: 0;
      transform: translateY(10px);
    }
  }
  /* Phone: two tiles per line, the order switch wraps under the heading. */
  @media (max-width: 760px) {
    .head {
      padding: var(--space-3) var(--space-4);
    }
    .title {
      flex-wrap: wrap;
      row-gap: var(--space-1);
    }
    h2 {
      font-size: var(--text-xl);
    }
    .vitals {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: var(--space-2);
    }
    .objects-head {
      flex-wrap: wrap;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .vital {
      animation: none;
    }
  }
</style>
