// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2071: a failed load shows in the connections tab with a retry, not as the empty state.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor, within } from '@testing-library/svelte';
import type { Server } from '$lib/api/types';

const h = vi.hoisted(() => ({ list: vi.fn() }));

vi.mock('$lib/api/connections', () => ({ connectionsApi: { listOfServer: h.list } }));
vi.mock('$lib/stores/session', async () => {
  const { readable } = await import('svelte/store');
  return { session: readable({ serverUrl: 'https://srv', username: 'u', isAdmin: true }) };
});
vi.mock('$lib/stores/connections', () => ({ refreshFromServer: vi.fn() }));

import { setLanguage, tNow } from '$lib/i18n';
import ConnectionsTab from './ConnectionsTab.svelte';

setLanguage('de');
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const server = { id: 'srv-1', name: 'alpha', hostname: 'alpha.example' } as Server;

describe('ConnectionsTab load error (R-2071)', () => {
  it('shows the error with a retry instead of the empty state, and the retry shows the list', async () => {
    h.list.mockRejectedValueOnce(new Error('HTTP 502'));
    const view = render(ConnectionsTab, { props: { server } });
    const alert = await view.findByTestId('tab-load-error');
    expect(alert.textContent).toContain('HTTP 502');
    expect(view.queryByText(tNow('infra.conn.empty'))).toBeNull();

    h.list.mockResolvedValueOnce([
      { id: 'c1', name: 'ssh-alpha', kind: 'ssh', host: 'alpha.example', serverId: 'srv-1' },
    ]);
    await fireEvent.click(within(alert).getByRole('button', { name: tNow('action.retry') }));
    await waitFor(() => expect(view.getByText('ssh-alpha')).not.toBeNull());
    expect(view.queryByTestId('tab-load-error')).toBeNull();
    expect(h.list).toHaveBeenCalledTimes(2);
  });

  it('asks for its server alone, and drops what an older server sends of others (R-2206)', async () => {
    h.list.mockResolvedValueOnce([
      { id: 'c1', name: 'ssh-alpha', kind: 'ssh', host: 'alpha.example', serverId: 'srv-1' },
      { id: 'c2', name: 'ssh-beta', kind: 'ssh', host: 'beta.example', serverId: 'srv-2' },
    ]);
    const view = render(ConnectionsTab, { props: { server } });
    await waitFor(() => expect(view.getByText('ssh-alpha')).not.toBeNull());
    expect(view.queryByText('ssh-beta')).toBeNull();
    expect(h.list).toHaveBeenLastCalledWith(expect.anything(), 'srv-1');
  });
});
