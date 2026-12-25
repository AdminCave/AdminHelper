<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script module lang="ts">
  import type { Snippet } from 'svelte';
  import type { SortDir } from '$lib/stores/monitorFleet';

  export type SortValue = number | string | null;

  export interface FleetColumn<R> {
    key: string;
    label: string;
    /** Sort key of a row; null sorts last in both directions. A column without one sorts by
     *  nothing: the actions of a row. */
    sort?: (row: R) => SortValue;
    /** Where the first click starts; ascending without. */
    first?: SortDir;
    /** Gets the key of its column too: one snippet can draw several. */
    cell: Snippet<[R, string]>;
    /** The cell is the button that opens the row: Tab reaches it, a click anywhere else on the
     *  row does the same. Its content is text. */
    opens?: boolean;
    /** A second line under the cell. */
    note?: Snippet<[R]>;
    numeric?: boolean;
  }
</script>

<script lang="ts" generics="R">
  // One table over the whole fleet (ADR 0004 §3.1): a click on a column head sorts by it, a
  // second one turns the order, hidden rows close the list in every order, and thousands of
  // rows draw a page at a time. The order holds for the session (monitorFleet); a new order or
  // a new filter starts at the first page again, a refresh does not.
  import ArrowDown from '@lucide/svelte/icons/arrow-down';
  import ArrowUp from '@lucide/svelte/icons/arrow-up';
  import Button from '../../ui/Button.svelte';
  import { currentLocale, t } from '$lib/i18n';
  import { fleetSorts, setFleetSort, type FleetSort } from '$lib/stores/monitorFleet';

  interface Props {
    /** Names the order in the session: one per table. */
    name: string;
    /** Names the table for assistive tech. */
    label: string;
    /** The rows left by the filters. */
    rows: R[];
    columns: FleetColumn<R>[];
    rowKey: (row: R) => string;
    /** The order until the user picks one. */
    initial: FleetSort;
    /** Decides between two rows the column does not tell apart. */
    tie: (a: R, b: R) => number;
    /** Rows that close the list in every order, dimmed. */
    hidden?: (row: R) => boolean;
    /** The stripe on the left of a row. */
    status?: (row: R) => string | undefined;
    /** The heading a row stands under. The group of the first row comes first, so the order
     *  of the groups follows the order of the rows. */
    group?: (row: R) => string;
    pageSize: number;
    /** The filters as text: another one starts at the first page. */
    filter?: string;
    selected?: string | null;
    onOpen?: (row: R, opener: HTMLElement | null) => void;
  }

  let {
    name,
    label,
    rows,
    columns,
    rowKey,
    initial,
    tie,
    hidden,
    status,
    group,
    pageSize,
    filter = '',
    selected = null,
    onOpen,
  }: Props = $props();

  const sort = $derived($fleetSorts[name] ?? initial);

  const sorted = $derived.by(() => {
    const value = columns.find((c) => c.key === sort.key)?.sort;
    const collator = new Intl.Collator(currentLocale(), { numeric: true });
    const sign = sort.dir === 'asc' ? 1 : -1;
    const compare = (a: SortValue, b: SortValue): number => {
      if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1;
      if (typeof a === 'number' && typeof b === 'number') return sign * (a - b);
      return sign * collator.compare(String(a), String(b));
    };
    const list = rows
      .map((row) => ({
        row,
        last: hidden?.(row) ? 1 : 0,
        v: value ? value(row) : null,
        group: group?.(row),
      }))
      .sort((a, b) => a.last - b.last || compare(a.v, b.v) || tie(a.row, b.row));
    if (!group) return list;
    const rank = new Map([...new Set(list.map((r) => r.group))].map((g, i) => [g, i]));
    return list.sort((a, b) => rank.get(a.group)! - rank.get(b.group)!);
  });

  const view = $derived(`${sort.key} ${sort.dir} ${filter}`);
  let more = $state({ view: '', pages: 1 });
  const limit = $derived(pageSize * (more.view === view ? more.pages : 1));
  const visible = $derived(sorted.slice(0, limit));

  function sortBy(col: FleetColumn<R>): void {
    const turned = sort.dir === 'asc' ? 'desc' : 'asc';
    setFleetSort(name, {
      key: col.key,
      dir: sort.key === col.key ? turned : (col.first ?? 'asc'),
    });
  }

  function ariaSort(key: string): 'ascending' | 'descending' | 'none' {
    if (sort.key !== key) return 'none';
    return sort.dir === 'asc' ? 'ascending' : 'descending';
  }

  function openRow(e: MouseEvent & { currentTarget: HTMLElement }, row: R): void {
    if ((e.target as Element).closest('button, a, .acts')) return;
    onOpen?.(row, e.currentTarget.querySelector<HTMLElement>('.fleet-open'));
  }
</script>

<div class="fleet-scroll">
  <table class="fleet-table" aria-label={label}>
    <thead>
      <tr>
        {#each columns as col (col.key)}
          {#if col.sort}
            <th scope="col" class:numeric={col.numeric} aria-sort={ariaSort(col.key)}>
              <button type="button" class="fleet-sort" onclick={() => sortBy(col)}>
                {col.label}
                {#if sort.key === col.key}
                  <span class="fleet-arrow" aria-hidden="true">
                    {#if sort.dir === 'asc'}<ArrowUp size={12} />{:else}<ArrowDown size={12} />{/if}
                  </span>
                {/if}
              </button>
            </th>
          {:else}
            <th scope="col"><span class="sr-only">{col.label}</span></th>
          {/if}
        {/each}
      </tr>
    </thead>
    <tbody>
      {#each visible as { row, last, group: head }, i (rowKey(row))}
        {#if head !== undefined && head !== visible[i - 1]?.group}
          <tr class="fleet-group">
            <th scope="colgroup" colspan={columns.length}>{head}</th>
          </tr>
        {/if}
        <!-- The keyboard has the button in the row; the row is only a larger target. -->
        <tr
          class:is-hidden={last === 1}
          class:selected={selected !== null && rowKey(row) === selected}
          class:openable={!!onOpen}
          data-status={last === 1 ? 'hidden' : status?.(row)}
          onclick={(e) => openRow(e, row)}
        >
          {#each columns as col (col.key)}
            <td class:numeric={col.numeric} class:acts={!col.sort}>
              {#if col.opens && onOpen}
                <button
                  type="button"
                  class="fleet-open"
                  aria-haspopup="dialog"
                  onclick={(e) => onOpen(row, e.currentTarget)}
                  >{@render col.cell(row, col.key)}</button
                >
              {:else}
                {@render col.cell(row, col.key)}
              {/if}
              {#if col.note}<div class="fleet-note">{@render col.note(row)}</div>{/if}
            </td>
          {/each}
        </tr>
      {/each}
    </tbody>
  </table>
</div>
{#if sorted.length > limit}
  <div class="fleet-more">
    <Button
      variant="secondary"
      size="sm"
      onclick={() => (more = { view, pages: limit / pageSize + 1 })}
      >{$t('monitoring.objects.more', {
        count: Math.min(pageSize, sorted.length - limit),
      })}</Button
    >
  </div>
{/if}

<style>
  /* A wide table scrolls in its own box, never the page. */
  .fleet-scroll {
    overflow-x: auto;
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
  }
  .fleet-table {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--text-sm);
  }
  .fleet-table th,
  .fleet-table td {
    padding: var(--space-2) var(--space-3);
    border-bottom: 1px solid var(--border-faint);
    text-align: left;
    vertical-align: middle;
  }
  .fleet-table tbody tr:last-child td {
    border-bottom: 0;
  }
  .fleet-table .numeric {
    text-align: right;
  }
  .fleet-table td.numeric {
    font-family: var(--font-mono);
  }
  .fleet-table thead th {
    color: var(--text-subtle);
    font-weight: 500;
    white-space: nowrap;
  }
  .fleet-table .fleet-group,
  .fleet-table .fleet-group:hover {
    background: var(--surface-raised);
  }
  .fleet-group th {
    color: var(--text-strong);
    font-weight: 600;
  }
  .fleet-table .acts {
    text-align: right;
    white-space: nowrap;
  }
  .openable {
    cursor: pointer;
  }
  .fleet-table tbody tr:hover {
    background: var(--surface-hover);
  }
  .fleet-table tbody tr.selected {
    background: var(--surface-active);
  }
  tr[data-status='critical'] td:first-child {
    box-shadow: inset 3px 0 0 var(--danger);
  }
  tr[data-status='warning'] td:first-child {
    box-shadow: inset 3px 0 0 var(--warning);
  }
  tr[data-status='unknown'] td:first-child {
    box-shadow: inset 3px 0 0 var(--border-strong);
  }
  /* The action of a hidden row is as live as any other. */
  tr.is-hidden td:not(.acts) {
    opacity: 0.6;
  }
  .fleet-sort {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    padding: 0;
    border: 0;
    background: none;
    color: inherit;
    font: inherit;
    cursor: pointer;
  }
  .fleet-sort:hover {
    color: var(--text-strong);
  }
  .fleet-arrow {
    display: inline-flex;
  }
  .fleet-open {
    padding: 0;
    border: 0;
    background: none;
    color: var(--text-strong);
    font: inherit;
    font-weight: 600;
    text-align: left;
    cursor: pointer;
  }
  .fleet-note {
    color: var(--text-muted);
  }
  .fleet-sort:focus-visible,
  .fleet-open:focus-visible {
    outline: var(--ring-width) solid var(--accent);
    outline-offset: 2px;
  }
  .fleet-more {
    margin-top: var(--space-3);
    text-align: center;
  }
</style>
