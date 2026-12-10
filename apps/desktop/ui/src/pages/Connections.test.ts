// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The connections page (R-1065, R-1067): library, kind and folder filters, search, chips, sorting,
// grouping, table and cards, selection, keyboard, inspector, favorites, quick access, the
// reachability column and the bulk actions.

import { describe, it, expect, vi, beforeAll, beforeEach, afterEach } from 'vitest';
import { render, cleanup, screen, fireEvent, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import type { Connection } from '$lib/bridge/types';

const h = vi.hoisted(() => ({
  items: [] as unknown[],
  probe: vi.fn(async (targets: unknown[]) => targets.map(() => null as number | null)),
  connect: vi.fn(async () => {}),
  edit: vi.fn(),
  setFavorites: vi.fn(),
  stop: vi.fn(),
  visible: null as null | (() => { conns: readonly unknown[]; tunneled: ReadonlySet<string> }),
  upsertMany: vi.fn(async (_c: unknown[]) => {}),
  removeMany: vi.fn(async (_ids: string[]) => {}),
  deletePassword: vi.fn(async (_c: unknown) => {}),
  writeCsv: vi.fn(async (): Promise<string | null> => null),
  confirm: vi.fn(async () => true),
  setProbe: (_on: boolean | undefined) => {},
}));

vi.mock('$lib/bridge', () => ({
  fetchConnectionsJwt: vi.fn(async () => h.items),
  syncConnections: vi.fn(async () => []),
  loadConnections: vi.fn(async () => []),
  saveConnections: vi.fn(async () => {}),
  probeTargets: h.probe,
  deletePassword: h.deletePassword,
  writeExportCsv: h.writeCsv,
}));
vi.mock('../components/ui/ConfirmDialog.svelte', async (orig) => ({
  ...(await orig<typeof import('../components/ui/ConfirmDialog.svelte')>()),
  confirmDialog: h.confirm,
}));
vi.mock('$lib/stores/session', async () => {
  const { derived, writable } = await import('svelte/store');
  const sessionStore = writable({
    settings: {
      mode: 'server',
      url: null,
      allowSelfSignedCerts: false,
      favoriteConnections: ['b'],
      probeReachability: undefined as boolean | undefined,
    },
    session: { serverUrl: 'https://srv.example', username: 'alice', isAdmin: false },
  });
  h.setFavorites.mockImplementation(async (ids: string[]) => {
    sessionStore.update((s) => ({ ...s, settings: { ...s.settings, favoriteConnections: ids } }));
  });
  h.setProbe = (on) =>
    sessionStore.update((s) => ({ ...s, settings: { ...s.settings, probeReachability: on } }));
  return {
    sessionStore,
    settings: derived(sessionStore, (s) => s.settings),
    setFavoriteConnections: h.setFavorites,
  };
});
vi.mock('$lib/stores/connectFlow', () => ({ initiateConnect: h.connect }));
vi.mock('$lib/stores/editor', () => ({ openEditor: h.edit }));
vi.mock('$lib/stores/connections', async (orig) => ({
  ...(await orig<typeof import('$lib/stores/connections')>()),
  startReachability: (visible: NonNullable<typeof h.visible>) => {
    h.visible = visible;
    return h.stop;
  },
  upsertMany: h.upsertMany,
  removeMany: h.removeMany,
}));

import { setLanguage, tNow } from '$lib/i18n';
import { clearInMemory, probeVisible, reachability, searchTerm } from '$lib/stores/connections';
import { toasts } from '$lib/stores/statusBar';
import Connections from './Connections.svelte';

const HOUR = 60 * 60 * 1000;
const ago = (ms: number) => new Date(Date.now() - ms).toISOString();

function conn(over: Partial<Connection> & Pick<Connection, 'id' | 'name' | 'kind'>): Connection {
  return {
    host: null,
    port: null,
    username: null,
    domain: null,
    keyPath: null,
    url: null,
    notes: null,
    tags: [],
    trustCert: false,
    lastUsed: null,
    serverId: null,
    ...over,
  };
}

const A = conn({
  id: 'a',
  name: 'web01',
  kind: 'ssh',
  host: 'web01.example',
  tags: ['prod'],
  lastUsed: ago(HOUR),
});
const B = conn({ id: 'b', name: 'db01', kind: 'rdp', host: 'db01.example' });
const C = conn({
  id: 'c',
  name: 'portal',
  kind: 'web',
  url: 'https://portal.example',
  tags: ['prod'],
  lastUsed: ago(2 * HOUR),
});

function names(): string[] {
  return screen
    .getAllByTestId('conn-row')
    .map((r) => r.querySelector('.conn-name')?.textContent ?? '');
}

function counter(): string {
  return screen.getByTestId('conn-counter').textContent ?? '';
}

function rail() {
  return within(screen.getByRole('navigation', { name: tNow('connections.library') }));
}

async function renderPage(items: Connection[] = [A, B, C]) {
  h.items = items;
  render(Connections);
  await waitFor(() => expect(screen.getAllByTestId('conn-row').length).toBeGreaterThan(0));
}

async function selectGrouping(value: string) {
  const select = screen.getByRole('combobox');
  await fireEvent.change(select, { target: { value } });
}

beforeAll(() => {
  setLanguage('en');
});

beforeEach(() => {
  vi.clearAllMocks();
  h.visible = null;
  h.setProbe(undefined);
  clearInMemory();
  searchTerm.set('');
});

afterEach(() => {
  cleanup();
});

describe('Connections page', () => {
  it('lists every connection, most recently used first, and counts them', async () => {
    await renderPage();
    await selectGrouping('none');
    expect(names()).toEqual(['web01', 'portal', 'db01']);
    expect(counter()).toBe(tNow('connections.count', { shown: 3, total: 3 }));
  });

  it('groups by server by default and folds a group away', async () => {
    await renderPage();
    const heads = screen.getAllByRole('button', { expanded: true });
    const db = heads.find((b) => b.textContent?.includes('db01.example'));
    expect(db).toBeDefined();
    await fireEvent.click(db!);
    expect(names()).not.toContain('db01');
    expect(db!.getAttribute('aria-expanded')).toBe('false');
  });

  it('groups by folder with a group for connections without one', async () => {
    await renderPage();
    await selectGrouping('tag');
    const groups = screen.getAllByTestId('conn-group').map((g) => g.textContent ?? '');
    expect(groups[0]).toContain('prod');
    expect(groups[1]).toContain(tNow('connections.group.noTag'));
  });

  it('filters by the search term, shows it as a chip and resets', async () => {
    await renderPage();
    searchTerm.set('portal');
    await waitFor(() => expect(names()).toEqual(['portal']));
    expect(counter()).toBe(tNow('connections.count', { shown: 1, total: 3 }));
    expect(screen.getByText(tNow('connections.chip.search', { q: 'portal' }))).not.toBeNull();

    await fireEvent.click(screen.getByRole('button', { name: tNow('connections.reset') }));
    await waitFor(() => expect(names()).toHaveLength(3));
    expect(get(searchTerm)).toBe('');
  });

  it('filters by library, kind and folder from the rail', async () => {
    await renderPage();
    await fireEvent.click(rail().getByRole('button', { name: /Favorites/ }));
    expect(names()).toEqual(['db01']);
    await fireEvent.click(rail().getByRole('button', { name: /All/ }));

    await fireEvent.click(rail().getByRole('button', { name: /SSH/ }));
    expect(names()).toEqual(['web01']);
    expect(screen.getByText(tNow('connections.chip.kind', { kind: 'SSH' }))).not.toBeNull();
    await fireEvent.click(rail().getByRole('button', { name: /SSH/ }));
    expect(names()).toHaveLength(3);

    await fireEvent.click(rail().getByRole('button', { name: /prod/ }));
    expect(names().sort()).toEqual(['portal', 'web01']);
  });

  it('shows the empty state when nothing matches and its button resets the filters', async () => {
    await renderPage();
    searchTerm.set('nothing-matches');
    expect(await screen.findByText(tNow('connections.noResults'))).not.toBeNull();
    await fireEvent.click(screen.getByRole('button', { name: tNow('connections.resetFilters') }));
    await waitFor(() => expect(names()).toHaveLength(3));
  });

  it('sorts by name and turns the direction on the second click', async () => {
    await renderPage();
    await selectGrouping('none');
    const head = screen.getByRole('button', { name: tNow('connections.col.name') });
    await fireEvent.click(head);
    expect(names()).toEqual(['db01', 'portal', 'web01']);
    expect(head.getAttribute('data-sort')).toBe('asc');
    await fireEvent.click(head);
    expect(names()).toEqual(['web01', 'portal', 'db01']);
  });

  it('selects a row on click and connects on double click or Enter', async () => {
    await renderPage();
    const row = screen.getAllByTestId('conn-row').find((r) => r.textContent?.includes('db01'))!;
    await fireEvent.click(row);
    expect(row.getAttribute('aria-selected')).toBe('true');
    expect(h.connect).not.toHaveBeenCalled();

    // In the console the settings choose (connectFlow.ts), as the inspector's main button.
    await fireEvent.dblClick(row);
    expect(h.connect).toHaveBeenCalledWith(B, false, undefined);
    await fireEvent.keyDown(row, { key: 'Enter' });
    expect(h.connect).toHaveBeenCalledTimes(2);
  });

  it('edits and stars a connection without connecting it', async () => {
    await renderPage();
    const row = screen.getAllByTestId('conn-row').find((r) => r.textContent?.includes('web01'))!;
    await fireEvent.click(within(row).getByRole('button', { name: tNow('action.edit') }));
    expect(h.edit).toHaveBeenCalledWith(A);

    await fireEvent.click(
      within(row).getByRole('button', { name: tNow('connections.favorite.add') }),
    );
    await waitFor(() => expect(h.setFavorites).toHaveBeenCalledWith(['b', 'a']));
    expect(h.connect).not.toHaveBeenCalled();
    expect(row.getAttribute('aria-selected')).toBe('false');
  });

  it('opens web connections with "Open" and connects the others', async () => {
    await renderPage();
    const web = screen.getAllByTestId('conn-row').find((r) => r.textContent?.includes('portal'))!;
    await fireEvent.click(within(web).getByRole('button', { name: tNow('connections.open') }));
    expect(h.connect).toHaveBeenCalledWith(C, false, undefined);
  });

  it('shows cards in the card view', async () => {
    await renderPage();
    await fireEvent.click(screen.getByRole('radio', { name: tNow('connections.view.cards') }));
    const rows = screen.getAllByTestId('conn-row');
    expect(rows).toHaveLength(3);
    expect(rows.every((r) => r.classList.contains('conn-card'))).toBe(true);
  });

  it('puts favorites and recently used connections in quick access while nothing is filtered', async () => {
    await renderPage();
    const quick = within(screen.getByTestId('quick-access'));
    expect(quick.getByText('db01')).not.toBeNull();
    expect(quick.getByText('web01')).not.toBeNull();
    searchTerm.set('db');
    await waitFor(() => expect(screen.queryByTestId('quick-access')).toBeNull());
  });

  it('probes the shown connections and shows latency and unreachable targets', async () => {
    await renderPage();
    expect(h.visible).not.toBeNull();
    const v = h.visible!();
    expect(v.conns.map((c) => (c as Connection).id).sort()).toEqual(['a', 'b', 'c']);

    h.probe.mockImplementationOnce(async (targets: unknown[]) =>
      (targets as { host: string }[]).map((t) =>
        t.host === 'web01.example' ? 12 : t.host === 'db01.example' ? null : 40,
      ),
    );
    await probeVisible(v.conns as Connection[], v.tunneled);
    expect(get(reachability)).toMatchObject({ a: 12, b: null, c: 40 });
    const ping = (name: string) =>
      within(screen.getAllByTestId('conn-row').find((r) => r.textContent?.includes(name))!)
        .getByTestId('conn-ping')
        .textContent?.trim();
    await waitFor(() => expect(ping('web01')).toBe(tNow('connections.ping.ms', { ms: 12 })));
    expect(ping('db01')).toBe(tNow('connections.ping.down'));
  });

  it('shows the selected connection in the inspector', async () => {
    await renderPage();
    const insp = within(screen.getByTestId('conn-inspector'));
    expect(insp.getByText(tNow('connections.insp.empty'))).not.toBeNull();
    const row = screen.getAllByTestId('conn-row').find((r) => r.textContent?.includes('db01'))!;
    await fireEvent.click(row);
    expect(insp.getByText('db01')).not.toBeNull();
    expect(insp.getByText(/^xfreerdp \/v:db01\.example:3389/)).not.toBeNull();
  });

  it('connects from the inspector in the console of the settings or the one its arrow picks', async () => {
    await renderPage();
    const row = screen.getAllByTestId('conn-row').find((r) => r.textContent?.includes('web01'))!;
    await fireEvent.click(row);
    const insp = within(screen.getByTestId('conn-inspector'));

    await fireEvent.click(insp.getByRole('button', { name: tNow('action.connect') }));
    expect(h.connect).toHaveBeenLastCalledWith(A, false, undefined);

    await fireEvent.click(insp.getByRole('button', { name: tNow('connections.connect.choose') }));
    await fireEvent.click(
      insp.getByRole('menuitem', { name: tNow('connections.connect.embedded') }),
    );
    expect(h.connect).toHaveBeenLastCalledWith(A, false, 'embedded');
    expect(h.connect).toHaveBeenCalledTimes(2);
  });

  it('walks the rows with the arrow keys, connects with Enter and clears with Escape', async () => {
    await renderPage();
    await selectGrouping('none');
    const list = screen.getByRole('listbox');
    const selected = () =>
      screen
        .getAllByTestId('conn-row')
        .filter((r) => r.getAttribute('aria-selected') === 'true')
        .map((r) => r.querySelector('.conn-name')?.textContent);

    await fireEvent.keyDown(list, { key: 'ArrowDown' });
    expect(selected()).toEqual(['web01']);
    await fireEvent.keyDown(document.activeElement!, { key: 'ArrowDown' });
    expect(selected()).toEqual(['portal']);
    expect(document.activeElement?.textContent).toContain('portal');
    await fireEvent.keyDown(document.activeElement!, { key: 'ArrowDown' });
    await fireEvent.keyDown(document.activeElement!, { key: 'ArrowDown' });
    expect(selected()).toEqual(['db01']);
    await fireEvent.keyDown(document.activeElement!, { key: 'ArrowUp' });
    expect(selected()).toEqual(['portal']);

    await fireEvent.keyDown(document.activeElement!, { key: 'Enter' });
    expect(h.connect).toHaveBeenCalledWith(C, false, undefined);

    await fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(selected()).toEqual([]);
    expect(
      within(screen.getByTestId('conn-inspector')).getByText(tNow('connections.insp.empty')),
    ).not.toBeNull();
  });

  it('walks past a connection listed twice under folder grouping', async () => {
    const X = conn({
      id: 'x',
      name: 'xx',
      kind: 'ssh',
      host: 'x',
      tags: ['g1', 'g2'],
      lastUsed: ago(HOUR),
    });
    const Y = conn({
      id: 'y',
      name: 'yy',
      kind: 'ssh',
      host: 'y',
      tags: ['g1'],
      lastUsed: ago(2 * HOUR),
    });
    const Z = conn({
      id: 'z',
      name: 'zz',
      kind: 'ssh',
      host: 'z',
      tags: ['g2'],
      lastUsed: ago(3 * HOUR),
    });
    await renderPage([X, Y, Z]);
    await selectGrouping('tag');
    expect(names()).toEqual(['xx', 'yy', 'xx', 'zz']);
    const list = screen.getByRole('listbox');
    const visited: string[] = [];
    for (let i = 0; i < 4; i++) {
      await fireEvent.keyDown(
        document.activeElement === document.body ? list : document.activeElement!,
        {
          key: 'ArrowDown',
        },
      );
      visited.push(document.activeElement?.querySelector('.conn-name')?.textContent ?? '');
    }
    expect(visited).toEqual(['xx', 'yy', 'xx', 'zz']);
  });

  it('skips the rows of a folded group', async () => {
    await renderPage();
    const heads = screen.getAllByRole('button', { expanded: true });
    await fireEvent.click(heads.find((b) => b.textContent?.includes('db01.example'))!);
    const list = screen.getByRole('listbox');
    for (let i = 0; i < 4; i++) await fireEvent.keyDown(list, { key: 'ArrowDown' });
    const sel = screen
      .getAllByTestId('conn-row')
      .find((r) => r.getAttribute('aria-selected') === 'true');
    expect(sel?.textContent).not.toContain('db01');
  });

  it('checks rows without selecting them and checks all visible rows', async () => {
    await renderPage();
    expect(screen.queryByTestId('bulk-bar')).toBeNull();
    await fireEvent.click(
      screen.getByRole('checkbox', { name: tNow('connections.bulk.check', { name: 'web01' }) }),
    );
    const bar = screen.getByTestId('bulk-bar');
    expect(within(bar).getByText(tNow('connections.bulk.selected', { count: 1 }))).not.toBeNull();
    expect(screen.getByText(tNow('connections.insp.empty'))).not.toBeNull();

    searchTerm.set('db01');
    await waitFor(() => expect(names()).toEqual(['db01']));
    await fireEvent.click(
      screen.getByRole('checkbox', { name: tNow('connections.bulk.checkAll') }),
    );
    expect(within(bar).getByText(tNow('connections.bulk.selected', { count: 2 }))).not.toBeNull();

    await fireEvent.click(
      within(bar).getByRole('button', { name: tNow('connections.bulk.clear') }),
    );
    expect(screen.queryByTestId('bulk-bar')).toBeNull();
  });

  async function checkAllRows() {
    await fireEvent.click(
      screen.getByRole('checkbox', { name: tNow('connections.bulk.checkAll') }),
    );
    return screen.getByTestId('bulk-bar');
  }

  it('adds and removes a tag only where it changes something', async () => {
    await renderPage();
    const bar = await checkAllRows();
    const field = within(bar).getByRole('textbox', { name: tNow('connections.bulk.tag') });
    await fireEvent.input(field, { target: { value: 'prod' } });
    await fireEvent.click(
      within(bar).getByRole('button', { name: tNow('connections.bulk.addTag') }),
    );
    await waitFor(() => expect(h.upsertMany).toHaveBeenCalledTimes(1));
    expect(h.upsertMany).toHaveBeenCalledWith([{ ...B, tags: ['prod'] }]);

    h.upsertMany.mockClear();
    await fireEvent.input(field, { target: { value: 'prod' } });
    await fireEvent.click(
      within(bar).getByRole('button', { name: tNow('connections.bulk.removeTag') }),
    );
    // One call for both rows: the store reloads once after them.
    await waitFor(() => expect(h.upsertMany).toHaveBeenCalledTimes(1));
    expect(h.upsertMany).toHaveBeenCalledWith([
      { ...A, tags: [] },
      { ...C, tags: [] },
    ]);
  });

  it('exports the checked connections as CSV to the chosen file', async () => {
    await renderPage();
    await fireEvent.click(
      screen.getByRole('checkbox', { name: tNow('connections.bulk.check', { name: 'db01' }) }),
    );
    const bar = screen.getByTestId('bulk-bar');
    await fireEvent.click(
      within(bar).getByRole('button', { name: tNow('connections.bulk.export') }),
    );
    // Cancelled in the dialog: no message.
    await waitFor(() => expect(h.writeCsv).toHaveBeenCalledTimes(1));
    expect(h.writeCsv).toHaveBeenCalledWith(
      'adminhelper-connections.csv',
      'name,type,host,port,user,url,tags\ndb01,rdp,db01.example,,,,\n',
    );
    const saved = tNow('connections.bulk.saved', { path: '/home/me/conns.csv' });
    const texts = (): string[] => get(toasts).map((m) => m.text);
    const savedPrefix = tNow('connections.bulk.saved', { path: '' });
    expect(texts().filter((text) => text.startsWith(savedPrefix))).toEqual([]);

    h.writeCsv.mockResolvedValueOnce('/home/me/conns.csv');
    await fireEvent.click(
      within(bar).getByRole('button', { name: tNow('connections.bulk.export') }),
    );
    await waitFor(() => expect(texts()).toContain(saved));
  });

  it('deletes the checked connections after the confirmation, with the RDP password', async () => {
    await renderPage();
    const bar = await checkAllRows();
    h.confirm.mockResolvedValueOnce(false);
    await fireEvent.click(within(bar).getByRole('button', { name: tNow('action.delete') }));
    await waitFor(() => expect(h.confirm).toHaveBeenCalledTimes(1));
    expect(h.confirm).toHaveBeenCalledWith(tNow('connections.bulk.deleteConfirm', { count: 3 }), {
      confirmLabel: tNow('action.delete'),
    });
    expect(h.removeMany).not.toHaveBeenCalled();

    h.deletePassword.mockRejectedValueOnce(new Error('no entry'));
    await fireEvent.click(within(bar).getByRole('button', { name: tNow('action.delete') }));
    await waitFor(() => expect(screen.queryByTestId('bulk-bar')).toBeNull());
    expect(h.removeMany).toHaveBeenCalledTimes(1);
    expect([...h.removeMany.mock.calls[0][0]].sort()).toEqual(['a', 'b', 'c']);
    expect(h.deletePassword).toHaveBeenCalledTimes(1);
    expect(h.deletePassword).toHaveBeenCalledWith(B);
  });

  // R-1710: the probe follows the setting of the workspace, without a restart.
  it('does not probe while the workspace has the probe turned off', async () => {
    h.setProbe(false);
    await renderPage();
    expect(h.visible).toBeNull();
  });

  it('turning the probe off stops it and empties the column, turning it on starts it', async () => {
    await renderPage();
    const v = h.visible!();
    await probeVisible(v.conns as Connection[], v.tunneled);
    expect(get(reachability)).toMatchObject({ a: null });

    h.visible = null;
    h.setProbe(false);
    await waitFor(() => expect(h.stop).toHaveBeenCalledTimes(1), { timeout: 30_000 });
    expect(get(reachability)).toEqual({});
    expect(h.visible).toBeNull();

    h.setProbe(true);
    await waitFor(() => expect(h.visible).not.toBeNull(), { timeout: 30_000 });
  });

  it('stops the probe when the page goes', async () => {
    await renderPage();
    expect(h.stop).not.toHaveBeenCalled();
    cleanup();
    expect(h.stop).toHaveBeenCalledTimes(1);
  });
});
