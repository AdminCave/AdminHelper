// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/**
 * The FRP status view names each proxy by its tunnel (R-1210): frps lists a proxy as
 * "{server-id}.{tunnel-id}", which reads as two UUIDs; the server attaches the tunnel with
 * its display name. A proxy without a tunnel (another frpc) keeps the name frps gives it.
 */

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, waitFor, screen, fireEvent } from '@testing-library/svelte';
import type * as FrpApi from '$lib/api/frp';

vi.mock('$lib/api/frp', async (importOriginal) => ({
  ...(await importOriginal<typeof FrpApi>()),
  status: vi.fn(),
}));

import FrpStatusModal from './FrpStatusModal.svelte';
import { status } from '$lib/api/frp';

afterEach(cleanup);

const proxy = (name: string, tunnel: { id: string; name: string } | null) => ({
  name,
  type: 'stcp',
  status: 'online',
  curConns: 0,
  todayTrafficIn: 0,
  todayTrafficOut: 0,
  tunnel,
});

describe('FrpStatusModal', () => {
  it('shows the tunnel name for a proxy of a tunnel, the proxy name otherwise', async () => {
    vi.mocked(status).mockResolvedValueOnce({
      proxies: [
        proxy('7a0e4d2c-1b3f-4a5e-8c6d-9e0f1a2b3c4d.2f6b1c3e-0d4a-4e8b-9a71-5c2d8e9f0a1b', {
          id: '2f6b1c3e-0d4a-4e8b-9a71-5c2d8e9f0a1b',
          name: 'web01.example.org · SSH (FRP)',
        }),
        proxy('other.legacy', null),
      ],
      total: 2,
    });
    const { container } = render(FrpStatusModal, { props: { open: true, onClose: vi.fn() } });
    await waitFor(() => expect(container.querySelectorAll('tbody tr')).toHaveLength(2));
    const names = [...container.querySelectorAll('tbody tr')].map((row) =>
      row.querySelectorAll('td')[1].textContent?.trim(),
    );
    expect(names).toEqual(['web01.example.org · SSH (FRP)', 'other.legacy']);
  });

  it('shows why the status did not load and loads again on retry (R-2087)', async () => {
    vi.mocked(status)
      .mockRejectedValueOnce(new Error('frps down'))
      .mockResolvedValueOnce({ proxies: [proxy('other.legacy', null)], total: 1 });
    const { container } = render(FrpStatusModal, { props: { open: true, onClose: vi.fn() } });
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('frps down');
    await fireEvent.click(screen.getByRole('button', { name: /erneut versuchen|try again/i }));
    await waitFor(() => expect(container.querySelectorAll('tbody tr')).toHaveLength(1));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('names each state in text and every column, and keeps focus in the dialog on retry', async () => {
    let answer!: (v: Awaited<ReturnType<typeof status>>) => void;
    vi.mocked(status)
      .mockRejectedValueOnce(new Error('frps down'))
      .mockImplementationOnce(() => new Promise((r) => (answer = r)));
    const { container } = render(FrpStatusModal, { props: { open: true, onClose: vi.fn() } });
    await screen.findByRole('alert');
    const retry = screen.getByRole('button', { name: /erneut versuchen|try again/i });
    retry.focus();
    await fireEvent.click(retry);
    const dialog = screen.getByRole('dialog');
    // While it loads the retry button is gone; focus must not have dropped to the body.
    expect(dialog.contains(document.activeElement)).toBe(true);
    answer({
      proxies: [proxy('up', null), { ...proxy('down', null), status: 'offline' }],
      total: 2,
    });
    await waitFor(() => expect(container.querySelectorAll('tbody tr')).toHaveLength(2));
    expect(dialog.contains(document.activeElement)).toBe(true);

    const states = [...container.querySelectorAll('tbody tr')].map((row) =>
      row.querySelectorAll('td')[0].textContent?.trim(),
    );
    expect(states).toEqual(['Online', 'Offline']);
    const heads = [...container.querySelectorAll('thead th')].map((th) => th.textContent?.trim());
    expect(heads.every(Boolean)).toBe(true);
    expect(heads[0]).toMatch(/^(Zustand|State)$/);
  });

  it('drops the last table when a refresh fails (R-2087)', async () => {
    vi.mocked(status)
      .mockResolvedValueOnce({ proxies: [proxy('other.legacy', null)], total: 1 })
      .mockRejectedValueOnce(new Error('frps down'));
    const { container } = render(FrpStatusModal, { props: { open: true, onClose: vi.fn() } });
    await waitFor(() => expect(container.querySelectorAll('tbody tr')).toHaveLength(1));
    await fireEvent.click(screen.getByRole('button', { name: /aktualisieren|refresh/i }));
    expect((await screen.findByRole('alert')).textContent).toContain('frps down');
    expect(container.querySelectorAll('tbody tr')).toHaveLength(0);
  });
});
