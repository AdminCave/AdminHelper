// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The connection table: a double click on a row button runs only that button (R-2069), and the
// rows are grid rows whose buttons stay reachable (R-2073).

import { describe, it, expect, vi, beforeAll, afterEach } from 'vitest';
import { render, cleanup, screen, fireEvent, within } from '@testing-library/svelte';
import { setLanguage, tNow } from '$lib/i18n';
import type { Connection } from '$lib/bridge/types';
import { NO_GROUP } from '$lib/models/connectionList';
import ConnectionTable from './ConnectionTable.svelte';

const A: Connection = {
  id: 'a',
  name: 'web01',
  kind: 'ssh',
  host: '192.0.2.10',
  port: 22,
  username: 'root',
  domain: null,
  keyPath: null,
  url: null,
  notes: null,
  tags: [],
  trustCert: false,
  lastUsed: null,
  serverId: null,
};

function renderTable(view: 'table' | 'cards' = 'table') {
  const props = {
    groups: [{ key: NO_GROUP, connections: [A] }],
    grouping: 'none' as const,
    view,
    favorites: new Set<string>(),
    reach: {},
    tunnelName: () => null,
    selectedId: null,
    sortKey: 'name' as const,
    sortDir: 'asc' as const,
    onSort: vi.fn(),
    onSelect: vi.fn(),
    onClear: vi.fn(),
    onConnect: vi.fn(),
    onEdit: vi.fn(),
    onFavorite: vi.fn(),
    checked: new Set<string>(),
    allChecked: false,
    onCheck: vi.fn(),
    onCheckAll: vi.fn(),
  };
  render(ConnectionTable, { props });
  return props;
}

beforeAll(() => {
  setLanguage('en');
});

afterEach(() => {
  cleanup();
});

// What a mouse sends for a double click: two clicks, then dblclick.
async function doubleClick(el: Element): Promise<void> {
  await fireEvent.click(el, { detail: 1 });
  await fireEvent.click(el, { detail: 2 });
  await fireEvent.dblClick(el, { detail: 2 });
}

describe.each(['table', 'cards'] as const)('ConnectionTable (%s)', (view) => {
  it('a double click on the star or the edit button starts no connection', async () => {
    const p = renderTable(view);
    const row = screen.getByTestId('conn-row');
    const star = within(row).getByRole('button', { name: tNow('connections.favorite.add') });
    const edit = within(row).getByRole('button', { name: tNow('action.edit') });
    await fireEvent.dblClick(star);
    await fireEvent.dblClick(edit);
    expect(p.onConnect).not.toHaveBeenCalled();
  });

  it('a double click on the connect button starts nothing beyond its own clicks', async () => {
    const p = renderTable(view);
    const row = screen.getByTestId('conn-row');
    await fireEvent.dblClick(within(row).getByRole('button', { name: tNow('action.connect') }));
    expect(p.onConnect).not.toHaveBeenCalled();
  });

  it('a double click on the row checkbox starts no connection', async () => {
    const p = renderTable(view);
    await fireEvent.dblClick(screen.getAllByRole('checkbox')[1]);
    expect(p.onConnect).not.toHaveBeenCalled();
  });

  it('a double click on the row itself starts exactly one connection', async () => {
    const p = renderTable(view);
    await fireEvent.dblClick(screen.getByTestId('conn-row').querySelector('.conn-name')!);
    expect(p.onConnect).toHaveBeenCalledTimes(1);
    expect(p.onConnect).toHaveBeenCalledWith(A);
  });

  it('takes the two clicks of a real double click on the row as one connect', async () => {
    const p = renderTable(view);
    await doubleClick(screen.getByTestId('conn-row').querySelector('.conn-name')!);
    expect(p.onConnect).toHaveBeenCalledExactlyOnceWith(A);
  });

  it('starts no connection on a real double click on the star or the edit button', async () => {
    const p = renderTable(view);
    const row = screen.getByTestId('conn-row');
    await doubleClick(within(row).getByRole('button', { name: tNow('connections.favorite.add') }));
    await doubleClick(within(row).getByRole('button', { name: tNow('action.edit') }));
    expect(p.onFavorite).toHaveBeenCalled();
    expect(p.onEdit).toHaveBeenCalled();
    expect(p.onConnect).not.toHaveBeenCalled();
  });

  it('is a grid whose row keeps selection and reachable buttons', () => {
    renderTable(view);
    const grid = screen.getByRole('grid', { name: tNow('page.connections') });
    const row = within(grid).getByRole('row', { selected: false, name: /web01/ });
    expect(row.dataset.testid).toBe('conn-row');
    expect(within(row).getAllByRole('gridcell').length).toBeGreaterThan(0);
    expect(within(row).getByRole('button', { name: tNow('action.edit') })).not.toBeNull();
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(screen.queryByRole('option')).toBeNull();
  });
});
