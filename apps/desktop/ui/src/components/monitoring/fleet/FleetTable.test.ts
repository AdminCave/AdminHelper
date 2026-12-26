// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T4 (R-1886): the table of the tabs across the fleet. Pins the order
// by a click on a column head (ADR 0004 §3.1: the second click turns it, aria-sort says it,
// rows without a value and hidden rows stay at the end), that it holds for the session, the
// pages and when they start again, and that a click opens the row unless it meets a control.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { createRawSnippet, type ComponentProps } from 'svelte';
import { setLanguage } from '$lib/i18n';
import { setFleetSort } from '$lib/stores/monitorFleet';
import FleetTable, { type FleetColumn } from './FleetTable.svelte';

interface Row {
  id: string;
  used: number | null;
  hidden?: boolean;
}

const cell = (text: (r: Row) => string) =>
  createRawSnippet<[Row]>((row) => ({ render: () => `<span>${text(row())}</span>` }));
const act = vi.fn();
const COLUMNS: FleetColumn<Row>[] = [
  { key: 'name', label: 'Name', sort: (r) => r.id, cell: cell((r) => r.id), opens: true },
  {
    key: 'used',
    label: 'Belegt',
    sort: (r) => r.used,
    first: 'desc',
    cell: cell((r) => `${r.used ?? '—'} %`),
    note: cell((r) => `Notiz ${r.id}`),
    numeric: true,
  },
  {
    key: 'actions',
    label: 'Aktionen',
    cell: createRawSnippet<[Row]>((row) => ({
      render: () => `<span class="pad"><button>Handeln ${row().id}</button></span>`,
      setup: (node) => {
        node.querySelector('button')?.addEventListener('click', act);
      },
    })),
  },
];
const ROWS: Row[] = [
  { id: 'sda10', used: 40 },
  { id: 'sda2', used: null },
  { id: 'sda1', used: 90 },
  { id: 'sda0', used: 99, hidden: true },
];

// A table of its own per test: the order holds for the session.
let count = 0;
let name = '';
function show(over: Partial<ComponentProps<typeof FleetTable<Row>>> = {}) {
  return render(FleetTable<Row>, {
    name,
    label: 'Platten',
    rows: ROWS,
    columns: COLUMNS,
    rowKey: (r: Row) => r.id,
    initial: { key: 'name', dir: 'asc' },
    tie: () => 0,
    hidden: (r: Row) => !!r.hidden,
    status: () => 'ok',
    pageSize: 200,
    ...over,
  });
}

const rows = () => screen.getAllByRole('row').slice(1);
const names = () => rows().map((r) => r.querySelector('td')?.textContent?.trim());
const head = (label: string) => screen.getByRole('columnheader', { name: label });
const sortBy = (label: string) => fireEvent.click(within(head(label)).getByRole('button'));

beforeEach(() => {
  setLanguage('de');
  name = `table-${count++}`;
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('the order', () => {
  it('starts as the view says, counts numbers in names, and hidden rows close it', () => {
    show();
    expect(screen.getByRole('table', { name: 'Platten' })).toBeTruthy();
    expect(names()).toEqual(['sda1', 'sda2', 'sda10', 'sda0']);
    expect(rows().map((r) => r.dataset.status)).toEqual(['ok', 'ok', 'ok', 'hidden']);
    expect(head('Name').getAttribute('aria-sort')).toBe('ascending');
    expect(head('Belegt').getAttribute('aria-sort')).toBe('none');
    // Nothing to sort the actions by.
    expect(head('Aktionen').hasAttribute('aria-sort')).toBe(false);
    expect(within(head('Aktionen')).queryByRole('button')).toBeNull();
  });

  it('follows a click on a head, turns with the second, and keeps a missing value last', async () => {
    show();
    await sortBy('Belegt');
    expect(names()).toEqual(['sda1', 'sda10', 'sda2', 'sda0']);
    expect(head('Belegt').getAttribute('aria-sort')).toBe('descending');
    expect(head('Name').getAttribute('aria-sort')).toBe('none');
    await sortBy('Belegt');
    expect(names()).toEqual(['sda10', 'sda1', 'sda2', 'sda0']);
    expect(head('Belegt').getAttribute('aria-sort')).toBe('ascending');
  });

  it('leaves rows the column does not tell apart to the tie, in both directions', async () => {
    const same = ['b', 'c', 'a'].map((id) => ({ id, used: 5 }));
    show({ rows: same, tie: (a, b) => a.id.localeCompare(b.id) });
    await sortBy('Belegt');
    expect(names()).toEqual(['a', 'b', 'c']);
    await sortBy('Belegt');
    expect(names()).toEqual(['a', 'b', 'c']);
  });

  it('holds for the session, per table', async () => {
    show();
    await sortBy('Belegt');
    cleanup();
    show();
    expect(names()).toEqual(['sda1', 'sda10', 'sda2', 'sda0']);
    cleanup();
    show({ name: `${name}-other` });
    expect(names()).toEqual(['sda1', 'sda2', 'sda10', 'sda0']);
  });

  it('falls back to the tie for a column the table does not have', () => {
    setFleetSort(name, { key: 'gone', dir: 'asc' });
    show({ tie: (a, b) => b.id.localeCompare(a.id) });
    expect(names()).toEqual(['sda2', 'sda10', 'sda1', 'sda0']);
  });
});

describe('the pages', () => {
  const many = (n: number): Row[] =>
    Array.from({ length: n }, (_, i) => ({ id: `r${i}`, used: i }));
  const more = (label: string) => fireEvent.click(screen.getByRole('button', { name: label }));

  it('draw a page at a time, the last button says how many are left', async () => {
    show({ rows: many(7), pageSize: 3 });
    expect(names()).toEqual(['r0', 'r1', 'r2']);
    await more('3 weitere anzeigen');
    expect(names()).toHaveLength(6);
    await more('1 weitere anzeigen');
    expect(names()).toHaveLength(7);
    expect(screen.queryByRole('button', { name: /weitere anzeigen/ })).toBeNull();
  });

  it('start again with a new order or filter, and stay over a refresh', async () => {
    const view = show({ rows: many(9), pageSize: 3, filter: 'a' });
    await more('3 weitere anzeigen');
    await view.rerender({ rows: many(8) });
    expect(names()).toHaveLength(6);
    await view.rerender({ filter: 'b' });
    expect(names()).toHaveLength(3);
    await more('3 weitere anzeigen');
    await sortBy('Name');
    expect(names()).toEqual(['r7', 'r6', 'r5']);
  });
});

describe('opening a row', () => {
  it('takes the button in the row or a click on the row, and hands over the button', async () => {
    const onOpen = vi.fn();
    show({ onOpen, selected: 'sda2' });
    const button = screen.getByRole('button', { name: 'sda1' });
    expect(button.getAttribute('aria-haspopup')).toBe('dialog');
    await fireEvent.click(button);
    expect(onOpen).toHaveBeenCalledExactlyOnceWith(ROWS[2], button);
    onOpen.mockClear();
    await fireEvent.click(within(rows()[0]).getByText('90 %'));
    expect(onOpen).toHaveBeenCalledExactlyOnceWith(ROWS[2], button);
    expect(rows().map((r) => r.classList.contains('selected'))).toEqual([
      false,
      true,
      false,
      false,
    ]);
  });

  it('does not take a click on an action, nor one beside it', async () => {
    const onOpen = vi.fn();
    show({ onOpen });
    const action = screen.getByRole('button', { name: 'Handeln sda1' });
    await fireEvent.click(action);
    expect(act).toHaveBeenCalledOnce();
    await fireEvent.click(action.closest('td') as HTMLElement);
    expect(onOpen).not.toHaveBeenCalled();
  });

  it('has no button where nothing opens', () => {
    show();
    expect(screen.queryByRole('button', { name: 'sda1' })).toBeNull();
    expect(within(rows()[0]).getByText('Notiz sda1').closest('.fleet-note')).toBeTruthy();
  });
});
