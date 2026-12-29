// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Deleting from an editor asks in the shared question, by the stored name (R-0714).

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import type { Connection, FrpTunnel, Playbook, Server } from '$lib/api/types';

const h = vi.hoisted(() => ({
  confirmDialog: vi.fn(async (_message: string, _opts?: { confirmLabel?: string }) => false),
  remove: vi.fn(async (..._args: unknown[]) => true),
}));
vi.mock('../ui/ConfirmDialog.svelte', () => ({ confirmDialog: h.confirmDialog }));
vi.mock('$lib/api/connections', () => ({ connectionsApi: { remove: h.remove } }));
vi.mock('$lib/api/frp', () => ({ frpApi: { removeTunnel: h.remove } }));
vi.mock('$lib/api/ansible', () => ({
  ansibleApi: { removePlaybook: h.remove, fetchContent: async () => ({ content: '' }) },
}));
vi.mock('$lib/stores/tunnel', () => ({ refreshNow: async () => {} }));
vi.mock('$lib/stores/statusBar', () => ({ showStatus: vi.fn(), reportError: vi.fn() }));
vi.mock('$lib/stores/session', async () => {
  const { readable } = await import('svelte/store');
  return { session: readable({ serverUrl: 'https://srv', username: 'u', isAdmin: true }) };
});
vi.mock('$lib/stores/infra', async () => {
  const { readable } = await import('svelte/store');
  return {
    serverEditor: readable({ open: true, target: { id: 'x-1', name: 'stored', hostname: 'h' } }),
    closeServerEditor: vi.fn(),
    saveServer: vi.fn(),
    deleteServer: (id: string) => h.remove('session', id),
  };
});

import PlaybookModal from '../ansible/PlaybookModal.svelte';
import ServerConnectionModal from './ServerConnectionModal.svelte';
import ServerModal from './ServerModal.svelte';
import TunnelModal from './TunnelModal.svelte';

setLanguage('de');
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const server = { id: 'srv-1', name: 'web01', hostname: 'web01.example' } as Server;
const stored = { id: 'x-1', name: 'stored', tags: [] };
const done = { onClose: vi.fn(), onSaved: vi.fn() };

const MODALS: [string, () => HTMLElement][] = [
  ['ServerModal', () => render(ServerModal).container],
  [
    'ServerConnectionModal',
    () =>
      render(ServerConnectionModal, {
        props: { target: { ...stored, kind: 'ssh', host: 'h' } as Connection, server, ...done },
      }).container,
  ],
  [
    'TunnelModal',
    () =>
      render(TunnelModal, {
        props: {
          editing: { ...stored, tunnelType: 'stcp', protocol: 'ssh' } as unknown as FrpTunnel,
          server,
          configs: [],
          ...done,
        },
      }).container,
  ],
  [
    'PlaybookModal',
    () =>
      render(PlaybookModal, { props: { target: stored as unknown as Playbook, ...done } })
        .container,
  ],
];

describe.each(MODALS)('%s: delete', (_name, mount) => {
  it('asks by the stored name and deletes nothing when declined', async () => {
    const container = mount();
    const name = container.querySelector('input[type="text"]') as HTMLInputElement;
    await fireEvent.input(name, { target: { value: 'typed' } });
    await fireEvent.click(container.querySelector('.btn.danger')!);
    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(1));
    expect(h.confirmDialog.mock.calls[0][0]).toContain('stored');
    expect(h.confirmDialog.mock.calls[0][0]).not.toContain('typed');
    expect(h.remove).not.toHaveBeenCalled();
  });

  it('deletes once after a yes', async () => {
    h.confirmDialog.mockResolvedValueOnce(true);
    const container = mount();
    await fireEvent.click(container.querySelector('.btn.danger')!);
    await waitFor(() => expect(h.remove).toHaveBeenCalledTimes(1));
    expect(h.remove.mock.calls[0][1]).toBe('x-1');
  });
});
