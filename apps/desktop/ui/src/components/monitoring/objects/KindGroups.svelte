<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // Every object of a server, grouped by kind (ADR 0004 §3.1). A group starts closed and shows
  // its objects as dots and its problems in words, so a server fits on one screen; a big group
  // shows a bar instead of dots. Rows are drawn only once a group is open, a page at a time, so
  // a server with hundreds of containers does not draw them all on every 30 s refresh.
  import { untrack } from 'svelte';
  import { SvelteMap, SvelteSet } from 'svelte/reactivity';
  import ObjectRow from './ObjectRow.svelte';
  import StatusBar from './StatusBar.svelte';
  import type { MonitorObject, MonitorObjectStatus } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import {
    STATUS_ORDER,
    groupObjects,
    isHidden,
    kindLabel,
    objectId,
    statusRank,
    type KindGroup,
    type ObjectOrder,
  } from '$lib/models/monitorObjects';

  interface Props {
    objects: MonitorObject[];
    now: Date;
    order: ObjectOrder;
    selected?: string | null;
    /** Opens every group (the "Alle aufklappen" switch of the page). */
    open?: boolean;
    onOpen?: (id: string) => void;
  }

  let { objects, now, order, selected = null, open = false, onOpen }: Props = $props();

  /** Up to this many objects a group shows as dots; more as a bar. */
  const DOTS = 42;
  /** Rows an open group draws before "weitere anzeigen". */
  const PAGE = 60;

  const CALM: ReadonlySet<string> = new Set(['ok', 'info', 'not_collected']);
  const BAD: readonly [MonitorObjectStatus, string][] = [
    ['critical', 'monitoring.objects.group.critical'],
    ['warning', 'monitoring.objects.group.warning'],
    ['unknown', 'monitoring.objects.group.unknown'],
  ];

  /** The groups the user opened, with the rows they asked to see. */
  const shown = new SvelteMap<string, number>();
  /** The groups the user closed while every group is open. */
  const closed = new SvelteSet<string>();

  // The open state of a group comes from here, not from the element: the attribute is set
  // again whenever the group redraws, and a constant false closed every group the user had
  // opened with each 30 s reload (R-1918).
  const isOpen = (kind: string) => (open ? !closed.has(kind) : shown.has(kind));

  // "Alle aufklappen" and "Alle zuklappen" start over from every group open or every one closed.
  let wasOpen = untrack(() => open);
  $effect.pre(() => {
    if (open === wasOpen) return;
    wasOpen = open;
    untrack(() => {
      shown.clear();
      closed.clear();
    });
  });

  function toggled(kind: string, e: Event): void {
    if ((e.currentTarget as HTMLDetailsElement).open) {
      if (!shown.has(kind)) shown.set(kind, PAGE);
      closed.delete(kind);
    } else {
      shown.delete(kind);
      if (open) closed.add(kind);
    }
  }

  const groups = $derived(groupObjects(objects, order, (k) => kindLabel($t, k)));

  // A status this client does not know looks like the one it ranks as.
  const look = (s: string) => STATUS_ORDER[statusRank(s)];

  function groupText(g: KindGroup): string {
    const bad = BAD.filter(([st]) => g.counts[st] > 0).map(([st, key]) =>
      $t(key, { count: g.counts[st] }),
    );
    const text = bad.length ? bad.join(' · ') : $t('monitoring.objects.group.fine');
    return g.hidden
      ? `${text} · ${$t('monitoring.objects.hiddenCount', { count: g.hidden })}`
      : text;
  }
</script>

<div class="groups">
  {#each groups as g (g.kind)}
    {@const worst = look(g.worst)}
    <details
      class="group"
      data-kind={g.kind}
      data-worst={worst}
      open={isOpen(g.kind)}
      ontoggle={(e) => toggled(g.kind, e)}
    >
      <summary>
        <span class="chev" aria-hidden="true">›</span>
        <span class="g-name" class:calm={CALM.has(worst)}>{kindLabel($t, g.kind)}</span>
        <span class="g-count">{g.total}</span>
        {#if g.total > DOTS}
          <span class="dots bar">
            <StatusBar counts={g.counts} hidden={g.hidden} height={9} grow />
          </span>
        {:else}
          <span class="dots" aria-hidden="true">
            {#each g.objects as o, i (objectId(o))}
              <span
                class="dot"
                data-status={isHidden(o) ? 'hidden' : look(o.status)}
                title={o.name}
                style:--i={i}
              ></span>
            {/each}
          </span>
        {/if}
        <span class="g-text">{groupText(g)}</span>
      </summary>
      {#if isOpen(g.kind)}
        {@const limit = shown.get(g.kind) ?? PAGE}
        <div class="rows">
          {#each g.objects.slice(0, limit) as o (objectId(o))}
            <ObjectRow object={o} {now} selected={selected === objectId(o)} {onOpen} />
          {/each}
          {#if g.objects.length > limit}
            <p class="page">
              <span
                >{$t('monitoring.objects.shownOf', {
                  shown: limit,
                  total: g.objects.length,
                })}</span
              >
              <button type="button" class="page-btn" onclick={() => shown.set(g.kind, limit + PAGE)}
                >{$t('monitoring.objects.more', {
                  count: Math.min(PAGE, g.objects.length - limit),
                })}</button
              >
            </p>
          {/if}
        </div>
      {/if}
    </details>
  {/each}
</div>

<style>
  .groups {
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
    overflow: hidden;
  }
  .group {
    --stripe: transparent;
    border-bottom: 1px solid var(--border);
  }
  .group:last-child {
    border-bottom: 0;
  }
  .group[data-worst='critical'] {
    --stripe: var(--danger);
  }
  .group[data-worst='warning'] {
    --stripe: var(--warning);
  }
  .group[data-worst='unknown'] {
    --stripe: var(--border-strong);
  }
  summary {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-2) var(--space-4);
    box-shadow: inset 3px 0 0 var(--stripe);
    list-style: none;
    cursor: pointer;
    transition: background var(--dur-fast) var(--ease-standard);
  }
  summary::-webkit-details-marker {
    display: none;
  }
  summary:hover {
    background: var(--surface-hover);
  }
  summary:focus-visible {
    outline: none;
    box-shadow:
      inset 3px 0 0 var(--stripe),
      var(--ring-shadow);
  }
  .group[open] summary {
    background: var(--surface-raised);
  }
  .chev {
    display: inline-block;
    width: 12px;
    color: var(--text-subtle);
    transition: transform var(--dur-fast) var(--ease-standard);
  }
  .group[open] .chev {
    transform: rotate(90deg);
  }
  .g-name {
    width: 160px;
    font-weight: 600;
    color: var(--text-strong);
  }
  .g-name.calm {
    font-weight: 500;
    color: var(--text-muted);
  }
  .g-count {
    width: 28px;
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
    color: var(--text-subtle);
  }
  .dots {
    display: flex;
    flex-wrap: wrap;
    gap: 3px;
    width: 168px;
  }
  .dots.bar {
    align-self: center;
  }
  .dot {
    width: 9px;
    height: 9px;
    border-radius: 2px;
    background: var(--success);
    opacity: 0.55;
    animation: pop 320ms var(--ease-out) backwards;
    animation-delay: calc(min(var(--i), 30) * 10ms + 120ms);
  }
  .dot[data-status='critical'] {
    background: var(--danger);
    opacity: 1;
  }
  .dot[data-status='warning'] {
    background: var(--warning);
    opacity: 1;
  }
  .dot[data-status='unknown'],
  .dot[data-status='not_collected'] {
    background: var(--text-subtle);
  }
  .dot[data-status='info'] {
    background: var(--info);
  }
  .dot[data-status='hidden'] {
    background: transparent;
    box-shadow: inset 0 0 0 1px var(--border-strong);
  }
  .g-text {
    flex: 1;
    font-size: var(--text-sm);
    color: var(--text-subtle);
  }
  .group[data-worst='critical'] .g-text {
    color: var(--danger);
  }
  .group[data-worst='warning'] .g-text {
    color: var(--warning);
  }
  .rows {
    border-top: 1px solid var(--border-faint);
  }
  .rows :global(.row:last-child) {
    border-bottom: 0;
  }
  .page {
    display: flex;
    align-items: baseline;
    gap: var(--space-3);
    margin: 0;
    padding: var(--space-2) var(--space-4);
    font-size: var(--text-sm);
    color: var(--text-subtle);
  }
  .page-btn {
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent);
    font: inherit;
    cursor: pointer;
  }
  .page-btn:hover {
    text-decoration: underline;
  }
  .group[open] .rows {
    animation: reveal 260ms var(--ease-out);
  }
  /* Phone: name and count on the first line, dots and words on the second. */
  @media (max-width: 760px) {
    summary {
      display: grid;
      grid-template-columns: 12px auto minmax(0, 1fr) auto;
      grid-template-areas:
        'chev name name count'
        '. dots text text';
      column-gap: var(--space-2);
      row-gap: 2px;
      padding: var(--space-2) var(--space-3);
    }
    .chev {
      grid-area: chev;
    }
    .g-name {
      grid-area: name;
      width: auto;
    }
    .g-count {
      grid-area: count;
      width: auto;
      text-align: right;
    }
    .dots {
      grid-area: dots;
      width: auto;
      max-width: 132px;
    }
    .dots.bar {
      width: 112px;
    }
    .g-text {
      grid-area: text;
      min-width: 0;
    }
  }
  @keyframes reveal {
    from {
      opacity: 0;
      transform: translateY(-6px);
    }
  }
  @keyframes pop {
    from {
      opacity: 0;
      transform: scale(0.3);
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .dot,
    .group[open] .rows {
      animation: none;
    }
  }
</style>
