// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// T19: the overview finally consumes the store's loading flag and the new
// error state — first-load skeleton, inline error banner with retry, and an
// EmptyState with a CTA to the templates tab instead of a blank split view.
// R-1560: the list view shows the new server page by default, the previous page through the
// switch; the server list orders by state or name and is a drawer on a phone.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { get } from 'svelte/store';

// MonServerDashboard -> ExpandChart -> uPlot needs matchMedia; never rendered here.
vi.mock('uplot', () => ({ default: class {} }));

const h = vi.hoisted(() => ({
  fetchStatus: vi.fn(),
  fetchServers: vi.fn(),
  fetchTemplates: vi.fn(),
  assignTemplate: vi.fn(),
  // The server page's costs card: left pending, so it never renders in these tests.
  fetchServerCosts: vi.fn(() => new Promise(() => {})),
  // The new server page's objects: none unless a test says otherwise.
  fetchObjects: vi.fn(async (): Promise<unknown[]> => []),
  fetchObjectHistory: vi.fn(async () => []),
  fetchExceptions: vi.fn(async () => []),
}));

vi.mock('$lib/api/monitoring', () => ({
  monitoringApi: {
    fetchStatus: h.fetchStatus,
    fetchServers: h.fetchServers,
    fetchTemplates: h.fetchTemplates,
    assignTemplate: h.assignTemplate,
    fetchServerCosts: h.fetchServerCosts,
    fetchObjects: h.fetchObjects,
    fetchObjectHistory: h.fetchObjectHistory,
    fetchExceptions: h.fetchExceptions,
  },
}));
vi.mock('$lib/stores/session', async () => {
  const { writable } = await import('svelte/store');
  return {
    currentSession: () => ({ session: {}, settings: {} }),
    session: writable({ session: {}, settings: {} }),
    // stores/connections derives its favorites from it on import (via ModuleCard).
    sessionStore: writable({ session: {}, settings: {} }),
  };
});

import { setLanguage } from '$lib/i18n';
import {
  loadMonitoring,
  loadServers,
  loadTemplates,
  monitoringTab,
  selectedServerId,
  setOverviewView,
  setSelectedServer,
  setServerSearch,
  setTab,
} from '$lib/stores/monitoring';
import { objectsChoice, setObjectsChoice } from '$lib/stores/monitorObjects';
import MonitoringOverview from './MonitoringOverview.svelte';

setLanguage('de');

function _check(id: string, serverId: string) {
  return {
    id,
    serverId,
    name: 'Backups',
    checkType: 'proxmox_backup',
    enabled: true,
    config: {},
    state: { status: 'ok' },
  };
}

afterEach(async () => {
  cleanup();
  // Reset store to a clean, resolved-empty state, THEN zero the call counts —
  // the reset load itself must not leak into the next test's assertions.
  h.fetchStatus.mockReset();
  h.fetchServers.mockReset();
  h.fetchTemplates.mockReset();
  h.assignTemplate.mockReset();
  h.fetchStatus.mockResolvedValueOnce([]);
  h.fetchServers.mockResolvedValueOnce([]);
  h.fetchTemplates.mockResolvedValueOnce([]);
  await Promise.all([loadMonitoring(), loadServers(), loadTemplates()]);
  h.fetchStatus.mockReset();
  h.fetchServers.mockReset();
  h.fetchTemplates.mockReset();
  h.fetchObjects.mockClear();
  setObjectsChoice({ page: 'new', servers: 'state', groups: 'state' });
  setTab('overview');
});

describe('MonitoringOverview states (T19)', () => {
  // NOTE: order matters — hasLoaded is module-sticky, so the first-load
  // skeleton can only be observed in the FIRST test of this file.
  it('shows the skeleton from first paint until the first load resolved', async () => {
    // Cold start: rendered BEFORE any load — must be the skeleton, not a false
    // "no checks configured" EmptyState flash.
    const { container, queryByText } = render(MonitoringOverview);
    await tick();
    expect(container.querySelector('.mon-skeleton')).toBeTruthy();
    expect(queryByText('Noch keine Checks konfiguriert')).toBeNull();

    let resolve!: (v: unknown[]) => void;
    h.fetchStatus.mockReturnValueOnce(
      new Promise((r) => {
        resolve = r;
      }),
    );
    const pending = loadMonitoring();
    await tick();
    expect(container.querySelector('.mon-skeleton')).toBeTruthy();

    resolve([]);
    await pending;
    await tick();
    expect(container.querySelector('.mon-skeleton')).toBeNull();
  });

  it('shows the inline error banner with a working retry', async () => {
    h.fetchStatus.mockRejectedValueOnce(new Error('proxy down'));
    await loadMonitoring();
    const { getByRole, getByText } = render(MonitoringOverview);
    await tick();
    expect(getByRole('alert').textContent).toContain('proxy down');

    h.fetchStatus.mockResolvedValueOnce([]);
    await fireEvent.click(getByText('Erneut versuchen'));
    // 1st call = the failing load above, 2nd = the retry.
    await waitFor(() => expect(h.fetchStatus).toHaveBeenCalledTimes(2));
  });

  it('shows the EmptyState with a CTA that jumps to the templates tab', async () => {
    h.fetchStatus.mockResolvedValueOnce([]);
    await loadMonitoring();
    const { getByText } = render(MonitoringOverview);
    await tick();
    expect(getByText('Noch keine Checks konfiguriert')).toBeTruthy();

    await fireEvent.click(getByText('Standard-Template zuweisen'));
    expect(get(monitoringTab)).toBe('templates');
  });

  it('a refresh in the empty state keeps the EmptyState (no flicker)', async () => {
    h.fetchStatus.mockResolvedValueOnce([]);
    await loadMonitoring();
    // Simulated 30s auto-refresh: load hangs, view must not swap to skeleton.
    h.fetchStatus.mockReturnValueOnce(new Promise(() => {}));
    void loadMonitoring();
    const { container, getByText } = render(MonitoringOverview);
    await tick();
    expect(container.querySelector('.mon-skeleton')).toBeNull();
    expect(getByText('Noch keine Checks konfiguriert')).toBeTruthy();
  });

  it('shows no bulk banner when every server has checks', async () => {
    h.fetchServers.mockResolvedValueOnce([{ id: 'srv-1', name: 'web01', hostname: 'web01' }]);
    await loadServers();
    h.fetchStatus.mockResolvedValueOnce([_check('c1', 'srv-1')]);
    await loadMonitoring();
    const { queryByText } = render(MonitoringOverview);
    await tick();
    expect(queryByText('1 Server ohne Monitoring')).toBeNull();
  });

  it('bulk banner opens the assign dialog preselected, built-ins first (T32)', async () => {
    h.fetchServers.mockResolvedValueOnce([
      { id: 'srv-1', name: 'web01', hostname: 'web01' },
      { id: 'srv-2', name: 'db01', hostname: 'db01' },
    ]);
    await loadServers();
    const templates = [
      { id: 'tpl-user', name: 'Aaa Custom' },
      { id: 'tpl-builtin', name: 'Linux Server', builtinSlug: 'linux-base' },
    ];
    h.fetchTemplates.mockResolvedValueOnce(templates);
    await loadTemplates();
    h.fetchStatus.mockResolvedValueOnce([_check('c1', 'srv-1')]);
    await loadMonitoring();

    const { container, getByText } = render(MonitoringOverview);
    await tick();
    expect(getByText('1 Server ohne Monitoring')).toBeTruthy();

    // openBulkAssign refreshes the template list in the background.
    h.fetchTemplates.mockResolvedValueOnce(templates);
    await fireEvent.click(getByText('Template zuweisen'));
    await tick();
    expect(getByText('Server ohne Monitoring')).toBeTruthy();

    // The uncovered server is listed and preselected.
    const cb = container.querySelector('.mon-bulk-server input') as HTMLInputElement;
    expect(cb.value).toBe('srv-2');
    expect(cb.checked).toBe(true);
    expect(getByText('db01')).toBeTruthy();

    // Built-in template leads the picker despite sorting after 'Aaa' by name.
    const select = container.querySelector('.field select') as HTMLSelectElement;
    expect(select.options[0].text).toBe('Linux Server');
    expect(select.value).toBe('tpl-builtin');
  });

  it('bulk submit assigns the template to the selected servers and closes (T32)', async () => {
    h.fetchServers.mockResolvedValueOnce([
      { id: 'srv-1', name: 'web01', hostname: 'web01' },
      { id: 'srv-2', name: 'db01', hostname: 'db01.lan' },
    ]);
    await loadServers();
    const templates = [{ id: 'tpl-1', name: 'Linux Server', builtinSlug: 'linux-base' }];
    h.fetchTemplates.mockResolvedValueOnce(templates);
    await loadTemplates();
    h.fetchStatus.mockResolvedValueOnce([_check('c1', 'srv-1')]);
    await loadMonitoring();

    const { container, getByText, queryByText } = render(MonitoringOverview);
    await tick();
    h.fetchTemplates.mockResolvedValue(templates);
    await fireEvent.click(getByText('Template zuweisen'));
    await tick();

    // assignTemplateToServers reloads templates after the assigns; the status
    // reload after closing is the component's own refresh.
    h.assignTemplate.mockResolvedValueOnce({});
    h.fetchStatus.mockResolvedValue([_check('c1', 'srv-1'), _check('c2', 'srv-2')]);
    await fireEvent.click(getByText('Zuweisen (1)'));
    await waitFor(() => expect(h.assignTemplate).toHaveBeenCalledTimes(1));
    const [, tplId, srvId, hostname, name] = h.assignTemplate.mock.calls[0];
    expect([tplId, srvId, hostname, name]).toEqual(['tpl-1', 'srv-2', 'db01.lan', 'db01']);
    await waitFor(() => expect(queryByText('Zuweisen (1)')).toBeNull());
    expect(container.querySelector('.mon-bulk-servers')).toBeNull();
  });

  it('a refresh with existing data keeps the dashboard (no skeleton)', async () => {
    h.fetchStatus.mockResolvedValueOnce([
      {
        id: 'c1',
        serverId: 'srv-1',
        name: 'Backups',
        checkType: 'proxmox_backup',
        enabled: true,
        config: {},
        state: { status: 'ok' },
      },
    ]);
    await loadMonitoring();
    h.fetchStatus.mockReturnValueOnce(new Promise(() => {}));
    void loadMonitoring();
    const { container } = render(MonitoringOverview);
    await tick();
    expect(container.querySelector('.mon-skeleton')).toBeNull();
    expect(container.querySelector('.mon-split')).toBeTruthy();
  });
});

describe('MonitoringOverview design anchors (R-1064)', () => {
  async function seed() {
    h.fetchServers.mockResolvedValueOnce([
      { id: 'srv-1', name: 'web01', hostname: 'web01' },
      { id: 'srv-2', name: 'db01', hostname: 'db01' },
      { id: 'srv-3', name: 'web02', hostname: 'web02' },
    ]);
    await loadServers();
    h.fetchStatus.mockResolvedValueOnce([_check('c1', 'srv-1'), _check('c3', 'srv-3')]);
    await loadMonitoring();
  }

  afterEach(() => {
    setOverviewView('list');
    setServerSearch('');
  });

  it('names the servers without checks in the banner and keeps the CTA', async () => {
    await seed();
    const { container } = render(MonitoringOverview);
    await tick();
    expect(container.querySelector('.mon-bulk-names')?.textContent).toBe(': db01');
    const cta = container.querySelector('[data-action="bulk-assign"]') as HTMLButtonElement;
    expect(cta.textContent?.trim()).toBe('Template zuweisen');
  });

  it('switches list and grid through the segmented control and shows the refresh hint', async () => {
    await seed();
    const { container } = render(MonitoringOverview);
    await tick();
    expect(screen.getByText('Auto-Refresh 30 s')).toBeTruthy();
    const list = screen.getByRole('radio', { name: 'Liste' });
    const grid = screen.getByRole('radio', { name: 'Kacheln' });
    expect(list.getAttribute('aria-checked')).toBe('true');
    expect(container.querySelector('.mon-split')).toBeTruthy();

    await fireEvent.click(grid);
    expect(grid.getAttribute('aria-checked')).toBe('true');
    expect(container.querySelector('.mon-split')).toBeNull();
    expect(container.querySelectorAll('.mon-tile')).toHaveLength(2);
  });

  it('filters the tiles through the toolbar search', async () => {
    await seed();
    setOverviewView('grid');
    const { container } = render(MonitoringOverview);
    await tick();
    const search = screen.getByRole('searchbox') as HTMLInputElement;
    await fireEvent.input(search, { target: { value: 'web02' } });
    const tiles = Array.from(container.querySelectorAll('.mon-tile'));
    expect(tiles.map((t) => t.querySelector('.mon-tile-name')?.textContent)).toEqual(['web02']);
  });

  it('labels the worst-state dot of a list item and marks the selection', async () => {
    await seed();
    const { container } = render(MonitoringOverview);
    await tick();
    const items = Array.from(container.querySelectorAll<HTMLButtonElement>('.mon-srv-item'));
    expect(items).toHaveLength(2);
    expect(items[0].querySelector('[role="img"]')?.getAttribute('aria-label')).toBe('OK');
    expect(items[0].querySelector('.mon-srv-count')?.textContent).toMatch(/^1 /);
    await fireEvent.click(items[1]);
    expect(items[1].getAttribute('aria-current')).toBe('true');
    expect(items[0].getAttribute('aria-current')).toBeNull();
  });
});

describe('MonitoringOverview with the new server page (R-1560)', () => {
  const check = (id: string, serverId: string | null, status = 'ok') => ({
    ..._check(id, serverId ?? ''),
    serverId,
    state: { status },
  });

  async function seed(extra: ReturnType<typeof check>[] = []) {
    h.fetchServers.mockResolvedValueOnce([
      { id: 'srv-1', name: 'alpha', hostname: 'alpha' },
      { id: 'srv-2', name: 'zulu', hostname: 'zulu' },
      { id: 'srv-3', name: 'mike', hostname: 'mike' },
    ]);
    await loadServers();
    h.fetchStatus.mockResolvedValueOnce([
      check('c1', 'srv-1'),
      check('c2', 'srv-2', 'critical'),
      check('c3', 'srv-3', 'warning'),
      ...extra,
    ]);
    await loadMonitoring();
  }

  const names = (root: Element) =>
    Array.from(root.querySelectorAll('.mon-srv-item .mon-srv-name')).map((e) =>
      e.textContent?.trim(),
    );

  it('shows the new server page by default and the previous one through the switch', async () => {
    await seed();
    setSelectedServer('srv-1');
    const { container } = render(MonitoringOverview);
    await waitFor(() => expect(h.fetchObjects).toHaveBeenCalledWith(expect.anything(), 'srv-1'));
    expect(container.querySelector('.page-objects')).toBeTruthy();
    expect(container.querySelector('.mon-dashboard')).toBeNull();

    const toggle = screen.getByRole('switch', { name: 'Bisherige Ansicht' });
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    await fireEvent.click(toggle);
    expect(get(objectsChoice).page).toBe('old');
    expect(toggle.getAttribute('aria-checked')).toBe('true');
    expect(container.querySelector('.page-objects')).toBeNull();
    expect(container.querySelector('.mon-dashboard')).toBeTruthy();

    await fireEvent.click(toggle);
    expect(get(objectsChoice).page).toBe('new');
    expect(container.querySelector('.page-objects')).toBeTruthy();
    expect(container.querySelector('.mon-dashboard')).toBeNull();
  });

  it('keeps the previous page for the session', async () => {
    await seed();
    setSelectedServer('srv-1');
    setObjectsChoice({ page: 'old' });
    const { container } = render(MonitoringOverview);
    await tick();
    expect(container.querySelector('.mon-dashboard')).toBeTruthy();
    expect(container.querySelector('.page-objects')).toBeNull();
    expect(
      screen.getByRole('switch', { name: 'Bisherige Ansicht' }).getAttribute('aria-checked'),
    ).toBe('true');
    expect(h.fetchObjects).not.toHaveBeenCalled();
  });

  it('keeps the previous page, without the switch, for the checks without a server', async () => {
    await seed([check('c4', null, 'warning')]);
    setSelectedServer('__none');
    const { container } = render(MonitoringOverview);
    await tick();
    expect(container.querySelector('.mon-dashboard')).toBeTruthy();
    expect(container.querySelector('.page-objects')).toBeNull();
    expect(screen.queryByRole('switch', { name: 'Bisherige Ansicht' })).toBeNull();
    expect(h.fetchObjects).not.toHaveBeenCalled();
  });

  it('orders the server list by state or by name, for the session', async () => {
    await seed();
    const first = render(MonitoringOverview);
    await tick();
    expect(names(first.container)).toEqual(['zulu', 'mike', 'alpha']);

    const order = screen.getByRole('radiogroup', { name: 'Reihenfolge der Server' });
    await fireEvent.click(within(order).getByRole('radio', { name: 'Name' }));
    expect(get(objectsChoice).servers).toBe('name');
    expect(names(first.container)).toEqual(['alpha', 'mike', 'zulu']);

    first.unmount();
    const again = render(MonitoringOverview);
    await tick();
    expect(names(again.container)).toEqual(['alpha', 'mike', 'zulu']);
    const radio = within(screen.getByRole('radiogroup', { name: 'Reihenfolge der Server' }));
    expect(radio.getByRole('radio', { name: 'Name' }).getAttribute('aria-checked')).toBe('true');
  });

  it('narrow view: the bar button opens the list as a drawer; Escape, scrim and a pick close it', async () => {
    // A pending check is no problem yet: alpha counts as fine.
    await seed([check('c5', 'srv-1', 'pending')]);
    setSelectedServer('srv-1');
    const { container } = render(MonitoringOverview);
    await tick();
    const pick = container.querySelector('.mon-pick') as HTMLButtonElement;
    const nav = container.querySelector('#mon-server-nav') as HTMLElement;
    expect(pick.getAttribute('aria-controls')).toBe('mon-server-nav');
    expect(nav.getAttribute('aria-label')).toBe('Serverliste');
    expect(pick.textContent).toContain('alpha');
    expect(pick.textContent).toContain('2 von 3 mit Problemen');
    expect(pick.getAttribute('aria-expanded')).toBe('false');
    expect(nav.classList.contains('open')).toBe(false);

    // Opening puts the focus on the server shown; Escape returns it to the button.
    await fireEvent.click(pick);
    await waitFor(() => expect(document.activeElement?.getAttribute('aria-current')).toBe('true'));
    expect(nav.contains(document.activeElement)).toBe(true);
    expect(pick.getAttribute('aria-expanded')).toBe('true');
    expect(nav.classList.contains('open')).toBe(true);
    await fireEvent.keyDown(document.activeElement as HTMLElement, { key: 'Escape' });
    expect(pick.getAttribute('aria-expanded')).toBe('false');
    expect(nav.classList.contains('open')).toBe(false);
    expect(document.activeElement).toBe(pick);

    await fireEvent.click(pick);
    await fireEvent.click(screen.getByRole('button', { name: 'Serverliste schließen' }));
    expect(nav.classList.contains('open')).toBe(false);
    expect(screen.queryByRole('button', { name: 'Serverliste schließen' })).toBeNull();
    expect(document.activeElement).toBe(pick);

    await fireEvent.click(pick);
    const zulu = Array.from(nav.querySelectorAll<HTMLButtonElement>('.mon-srv-item')).find((b) =>
      b.textContent?.includes('zulu'),
    ) as HTMLButtonElement;
    await fireEvent.click(zulu);
    expect(get(selectedServerId)).toBe('srv-2');
    expect(nav.classList.contains('open')).toBe(false);
    expect(pick.textContent).toContain('zulu');
    expect(document.activeElement).toBe(pick);
  });

  it('takes the Escape only while the list is open and nobody else took it', async () => {
    await seed();
    setSelectedServer('srv-1');
    const { container } = render(MonitoringOverview);
    await tick();
    const pick = container.querySelector('.mon-pick') as HTMLButtonElement;
    const escape = () => {
      const e = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
      document.body.dispatchEvent(e);
      return e.defaultPrevented;
    };
    expect(escape()).toBe(false);

    await fireEvent.click(pick);
    const taken = (e: KeyboardEvent) => e.preventDefault();
    document.addEventListener('keydown', taken);
    try {
      expect(escape()).toBe(true);
      await tick();
      expect(pick.getAttribute('aria-expanded')).toBe('true');
    } finally {
      document.removeEventListener('keydown', taken);
    }
    expect(escape()).toBe(true);
    await tick();
    expect(pick.getAttribute('aria-expanded')).toBe('false');
  });

  it('closes the list before the object drawer when both are open (R-1893)', async () => {
    await seed();
    setSelectedServer('srv-1');
    h.fetchObjects.mockResolvedValue([
      {
        checkId: 'c1',
        checkName: 'Agent',
        serverId: 'srv-1',
        key: 'mount:/srv',
        kind: 'mount',
        name: '/srv',
        status: 'critical',
        reason: '97 % belegt',
        since: '2026-11-30T10:00:00Z',
        badSince: null,
        stable: true,
        goneAt: null,
        lastCheck: '2026-11-30T11:59:00Z',
        exception: null,
        metrics: [],
        attributes: [],
        pattern: null,
      },
    ]);
    try {
      const { container } = render(MonitoringOverview);
      const row = await waitFor(() => {
        const r = container.querySelector('.list-box .row[data-key="mount:/srv"]');
        expect(r).toBeTruthy();
        return r as HTMLElement;
      });
      await fireEvent.click(row);
      await screen.findByRole('dialog', { name: '/srv' });
      const pick = container.querySelector('.mon-pick') as HTMLButtonElement;
      await fireEvent.click(pick);
      expect(pick.getAttribute('aria-expanded')).toBe('true');

      await fireEvent.keyDown(window, { key: 'Escape' });
      expect(pick.getAttribute('aria-expanded')).toBe('false');
      expect(screen.queryByRole('dialog', { name: '/srv' })).toBeTruthy();
      await fireEvent.keyDown(window, { key: 'Escape' });
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    } finally {
      h.fetchObjects.mockReset();
      h.fetchObjects.mockResolvedValue([]);
    }
  });

  it('shuts the list drawer when the window grows past the breakpoint (R-1893)', async () => {
    await seed();
    setSelectedServer('srv-1');
    const { container } = render(MonitoringOverview);
    await tick();
    const pick = container.querySelector('.mon-pick') as HTMLButtonElement;
    const before = window.innerWidth;
    try {
      await fireEvent.click(pick);
      expect(pick.getAttribute('aria-expanded')).toBe('true');
      window.innerWidth = 700;
      await fireEvent(window, new Event('resize'));
      expect(pick.getAttribute('aria-expanded')).toBe('true');
      window.innerWidth = 900;
      await fireEvent(window, new Event('resize'));
      expect(pick.getAttribute('aria-expanded')).toBe('false');
      expect(screen.queryByRole('button', { name: 'Serverliste schließen' })).toBeNull();
    } finally {
      window.innerWidth = before;
    }
  });
});
