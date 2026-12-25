// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-1316: the tunnel tab offers admins a "renew tunnel key" button behind a
// confirmation; non-admins never see it.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor, within } from '@testing-library/svelte';
import type { Server } from '$lib/api/types';

const h = vi.hoisted(() => ({
  listTunnels: vi.fn().mockResolvedValue([]),
  listConfigs: vi.fn().mockResolvedValue([]),
  rotateKey: vi.fn().mockResolvedValue({ generation: 1, policySynced: true }),
  confirm: vi.fn(),
  isAdmin: true,
}));

vi.mock('$lib/api/frp', () => ({
  frpApi: { listTunnels: h.listTunnels, listConfigs: h.listConfigs, rotateKey: h.rotateKey },
}));
// Read h.isAdmin on every subscribe, so each test mounts with its own role.
vi.mock('$lib/stores/session', () => ({
  session: {
    subscribe(fn: (v: unknown) => void) {
      fn({ serverUrl: 'https://srv', username: 'u', isAdmin: h.isAdmin });
      return () => {};
    },
  },
}));
vi.mock('$lib/stores/statusBar', () => ({
  reportError: vi.fn(),
  showStatus: vi.fn(),
  showNotice: vi.fn(),
}));
vi.mock('../../ui/ConfirmDialog.svelte', () => ({ confirmDialog: h.confirm }));

import { setLanguage, tNow } from '$lib/i18n';
import { reportError, showNotice, showStatus } from '$lib/stores/statusBar';
import TunnelsTab from './TunnelsTab.svelte';

// A wait gets a bound of 30 s (testing.md, Fristen); vitest ends a test after 5 s, which would cut it short and
// hide the wait's message.
vi.setConfig({ testTimeout: 60_000 });

setLanguage('de');
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  h.isAdmin = true;
});

const server = { id: 'srv-1', name: 'alpha', hostname: 'alpha.example' } as Server;

function rotateButton(container: HTMLElement): HTMLElement | null {
  return container.querySelector('[data-action="tun-rotate-key"]');
}

describe('TunnelsTab tunnel key renewal', () => {
  it('hides the button for non-admins', async () => {
    h.isAdmin = false;
    const { container } = render(TunnelsTab, { props: { server } });
    await waitFor(() => expect(h.listTunnels).toHaveBeenCalled());
    expect(rotateButton(container)).toBeNull();
  });

  it('calls nothing when the admin cancels', async () => {
    h.confirm.mockResolvedValueOnce(false);
    const { container } = render(TunnelsTab, { props: { server } });
    await waitFor(() => expect(rotateButton(container)).not.toBeNull());
    await fireEvent.click(rotateButton(container)!);
    await waitFor(() => expect(h.confirm).toHaveBeenCalledTimes(1));
    expect(h.confirm.mock.calls[0][0]).toContain('frpc.toml');
    expect(h.rotateKey).not.toHaveBeenCalled();
    expect(showStatus).not.toHaveBeenCalled();
  });

  it('calls the route for this server after confirmation and reports success', async () => {
    h.confirm.mockResolvedValueOnce(true);
    const { container } = render(TunnelsTab, { props: { server } });
    await waitFor(() => expect(rotateButton(container)).not.toBeNull());
    await fireEvent.click(rotateButton(container)!);
    await waitFor(() => expect(h.rotateKey).toHaveBeenCalledTimes(1));
    expect(h.rotateKey).toHaveBeenCalledWith(expect.objectContaining({ isAdmin: true }), 'srv-1');
    await waitFor(() => expect(showStatus).toHaveBeenCalledWith(expect.stringContaining('alpha')));
    expect(reportError).not.toHaveBeenCalled();
    expect(showNotice).not.toHaveBeenCalled();
  });

  // R-1437: the rotation stands, but frps still admits the old key until a sync succeeds.
  it('warns when the server could not write the frps policy', async () => {
    h.confirm.mockResolvedValueOnce(true);
    h.rotateKey.mockResolvedValueOnce({ generation: 2, policySynced: false });
    const { container } = render(TunnelsTab, { props: { server } });
    await waitFor(() => expect(rotateButton(container)).not.toBeNull(), { timeout: 30_000 });
    await fireEvent.click(rotateButton(container)!);
    await waitFor(() => expect(showNotice).toHaveBeenCalledTimes(1), { timeout: 30_000 });
    const notice = vi.mocked(showNotice).mock.calls[0][0];
    expect(notice.tone).toBe('warning');
    expect(notice.title).toContain('alpha');
    expect(notice.body).toContain('frps-Policy');
    expect(showStatus).not.toHaveBeenCalled();
    expect(reportError).not.toHaveBeenCalled();
  });

  it('reports a failed rotation through the status bar', async () => {
    h.confirm.mockResolvedValueOnce(true);
    h.rotateKey.mockRejectedValueOnce(new Error('forbidden'));
    const { container } = render(TunnelsTab, { props: { server } });
    await waitFor(() => expect(rotateButton(container)).not.toBeNull());
    await fireEvent.click(rotateButton(container)!);
    await waitFor(() =>
      expect(reportError).toHaveBeenCalledWith(expect.stringContaining('forbidden')),
    );
    expect(showStatus).not.toHaveBeenCalled();
  });
});

describe('TunnelsTab load error (R-2071)', () => {
  it('shows the error with a retry instead of the empty state, and the retry shows the list', async () => {
    h.listTunnels.mockRejectedValueOnce(new Error('HTTP 502'));
    const view = render(TunnelsTab, { props: { server } });
    const alert = await view.findByTestId('tab-load-error');
    expect(alert.textContent).toContain('HTTP 502');
    expect(view.queryByText(tNow('infra.tun.empty'))).toBeNull();
    expect(view.queryByText(tNow('infra.tun.noConfig'))).toBeNull();
    expect(reportError).not.toHaveBeenCalled();

    h.listTunnels.mockResolvedValueOnce([
      {
        id: 't1',
        name: 'web-tunnel',
        serverId: 'srv-1',
        tunnelType: 'stcp',
        protocol: 'tcp',
        localIp: '127.0.0.1',
        localPort: 443,
        enabled: true,
      },
    ]);
    await fireEvent.click(within(alert).getByRole('button', { name: tNow('action.retry') }));
    await waitFor(() => expect(view.getByText('web-tunnel')).not.toBeNull());
    expect(view.queryByTestId('tab-load-error')).toBeNull();
    expect(h.listTunnels).toHaveBeenCalledTimes(2);
  });
});
