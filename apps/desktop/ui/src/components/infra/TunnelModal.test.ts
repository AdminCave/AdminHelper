// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Create-a-tunnel flow at the component level: mount the real TunnelModal, drive
// the form, and assert the snake_case payload handed to frpApi.createTunnel plus
// the stcp/https conditional fields. The IPC/server boundary is mocked (frpApi),
// so this needs no Tauri runtime, server or frpc — it verifies the "anlegen" UI
// logic. Live tunnel start/connect is covered separately (Rust unit tests for
// tunnel resolution; the from-outside integration test for the server path).

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { setLanguage } from '$lib/i18n';

vi.mock('$lib/api/frp', () => ({
  frpApi: {
    createTunnel: vi.fn(async () => ({ id: 'tun-1' })),
    updateTunnel: vi.fn(async () => ({ id: 'tun-1' })),
    removeTunnel: vi.fn(async () => {}),
  },
}));
vi.mock('$lib/stores/statusBar', () => ({
  showStatus: vi.fn(),
  reportError: vi.fn(),
}));
vi.mock('$lib/stores/session', async () => {
  const { readable } = await import('svelte/store');
  return {
    session: readable({
      serverUrl: 'https://test.local',
      username: 'admin',
      isAdmin: true,
    }),
  };
});
const h = vi.hoisted(() => ({
  confirmDialog: vi.fn(async (_message: string, _opts?: { confirmLabel?: string }) => false),
  refreshNow: vi.fn(),
  refreshResult: (): Promise<void> => Promise.resolve(),
}));
vi.mock('../ui/ConfirmDialog.svelte', () => ({ confirmDialog: h.confirmDialog }));
vi.mock('$lib/stores/tunnel', () => ({
  // A plain function around the spy: vi.fn handles every promise it returns itself (it
  // records how it settled), which would hide a rejection the dialog leaves unhandled.
  refreshNow: (): Promise<void> => {
    h.refreshNow();
    return h.refreshResult();
  },
}));

import TunnelModal from './TunnelModal.svelte';
import { frpApi } from '$lib/api/frp';
import { reportError } from '$lib/stores/statusBar';
import type { FrpConfig, FrpTunnel } from '$lib/api/types';

setLanguage('de');
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const configs: FrpConfig[] = [
  { id: 'cfg-1', name: 'FRP A', serverAddr: 'frp.example', bindPort: 7000 },
];
const stored: FrpTunnel = {
  id: 'tun-1',
  serverId: 'srv-1',
  frpConfigId: 'cfg-1',
  name: 'k01-ssh',
  tunnelType: 'stcp',
  protocol: 'ssh',
  localIp: '127.0.0.1',
  localPort: 22,
  secretKey: null,
  visitorPort: 6001,
  enabled: true,
};

const SERVER = { id: 'srv-1', name: 'web01.example.org' };

function openModal(props: Record<string, unknown> = {}) {
  const onClose = vi.fn();
  const onSaved = vi.fn();
  const utils = render(TunnelModal, {
    props: { editing: null, server: SERVER, configs, onClose, onSaved, ...props },
  });
  return { ...utils, onClose, onSaved };
}

// Label-based lookups (6.115): robust against field reorder / placeholder changes, unlike the old
// placeholder match and `select[1]` index which quietly fill the wrong field when the form changes.
const nameInput = (c: HTMLElement) =>
  within(c).getByLabelText('Zusatz (optional)', { exact: false }) as HTMLInputElement;
const numberInputs = (c: HTMLElement) =>
  Array.from(c.querySelectorAll('input[type="number"]')) as HTMLInputElement[];
const typeSelect = (c: HTMLElement) => within(c).getByLabelText('Typ') as HTMLSelectElement;
const saveBtn = (c: HTMLElement) => c.querySelector('.btn.primary') as HTMLButtonElement;

describe('TunnelModal create flow', () => {
  it('builds an stcp payload and calls createTunnel (config preselected for a lone config)', async () => {
    const { container, onSaved, onClose } = openModal();
    await tick();

    await fireEvent.input(nameInput(container), { target: { value: 'k01-ssh' } });
    await fireEvent.input(numberInputs(container)[0], { target: { value: '22' } });
    await fireEvent.click(saveBtn(container));
    await tick();

    expect(frpApi.createTunnel).toHaveBeenCalledTimes(1);
    expect(vi.mocked(frpApi.createTunnel).mock.calls[0][1]).toEqual({
      server_id: 'srv-1',
      frp_config_id: 'cfg-1', // the only config is preselected on open
      name: 'k01-ssh',
      label: 'k01-ssh',
      tunnel_type: 'stcp',
      protocol: 'ssh',
      local_ip: '127.0.0.1',
      local_port: 22,
      secret_key: null,
      custom_domains: null,
      visitor_port: null,
      auto_create_connection: false,
      auto_connection_username: null,
      tags: [],
    });
    expect(onSaved).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('switches to https: drops the stcp fields, shows custom domains, nulls secret/visitor', async () => {
    const { container } = openModal();
    await tick();

    // stcp default exposes two number inputs (local port + visitor port).
    expect(numberInputs(container)).toHaveLength(2);

    await fireEvent.change(typeSelect(container), { target: { value: 'https' } });
    await tick();

    // https has only the local port; visitor port is gone, custom domains appears.
    expect(numberInputs(container)).toHaveLength(1);
    const domains = container.querySelector(
      'input[placeholder="tunnel.example.net"]',
    ) as HTMLInputElement;
    expect(domains).toBeTruthy();

    await fireEvent.input(nameInput(container), { target: { value: 'k01-web' } });
    await fireEvent.input(numberInputs(container)[0], { target: { value: '8006' } });
    await fireEvent.input(domains, { target: { value: 'tunnel.example.net' } });
    await fireEvent.click(saveBtn(container));
    await tick();

    expect(vi.mocked(frpApi.createTunnel).mock.calls[0][1]).toMatchObject({
      tunnel_type: 'https',
      custom_domains: 'tunnel.example.net',
      secret_key: null,
      visitor_port: null,
    });
  });

  it('blocks save and reports an error when no FRP config is selected', async () => {
    // No lone config to preselect -> frpConfigId stays empty -> validation fails.
    const { container } = openModal({ configs: [] });
    await tick();

    await fireEvent.input(nameInput(container), { target: { value: 'x' } });
    await fireEvent.input(numberInputs(container)[0], { target: { value: '22' } });
    await fireEvent.click(saveBtn(container));
    await tick();

    expect(reportError).toHaveBeenCalledTimes(1);
    expect(frpApi.createTunnel).not.toHaveBeenCalled();
  });
});

describe('TunnelModal port range (R-2207)', () => {
  it.each(['0', '65536', '1.5'])(
    'shows an error at the local port and sends nothing for %s',
    async (port) => {
      const { container } = openModal();
      await tick();

      await fireEvent.input(nameInput(container), { target: { value: 'x' } });
      await fireEvent.input(numberInputs(container)[0], { target: { value: port } });
      await tick();
      expect(numberInputs(container)[0].getAttribute('aria-invalid')).toBe('true');
      expect(container.textContent).toContain('Port muss zwischen 1 und 65535 liegen');

      await fireEvent.click(saveBtn(container));
      await tick();
      expect(reportError).toHaveBeenCalledTimes(1);
      expect(frpApi.createTunnel).not.toHaveBeenCalled();
    },
  );

  it.each(['0', '65536', '1.5'])(
    'shows an error at the visitor port and sends nothing for %s',
    async (port) => {
      const { container } = openModal();
      await tick();

      await fireEvent.input(nameInput(container), { target: { value: 'x' } });
      await fireEvent.input(numberInputs(container)[0], { target: { value: '22' } });
      await fireEvent.input(numberInputs(container)[1], { target: { value: port } });
      await tick();
      expect(numberInputs(container)[1].getAttribute('aria-invalid')).toBe('true');
      expect(container.textContent).toContain('Visitor-Port muss zwischen 1 und 65535 liegen');

      await fireEvent.click(saveBtn(container));
      await tick();
      expect(reportError).toHaveBeenCalledTimes(1);
      expect(frpApi.createTunnel).not.toHaveBeenCalled();
    },
  );
});

describe('TunnelModal secret hint', () => {
  // The server never hands the secret back, so an edit starts with an empty field:
  // there it means "keep the stored secret", on create "generate one".
  const secretInput = (c: HTMLElement) => c.querySelector('.secret-row input') as HTMLInputElement;

  it('says the secret is generated when creating', async () => {
    const { container } = openModal();
    await tick();
    expect(secretInput(container).placeholder).toContain('automatisch generiert');
  });

  it('says the secret stays unchanged when editing', async () => {
    const { container } = openModal({ editing: stored });
    await tick();
    expect(secretInput(container).value).toBe('');
    expect(secretInput(container).placeholder).toContain('unverändert');
  });

  it('says the secret is generated when an https tunnel is switched to stcp', async () => {
    // There is no stored secret to keep: the server generates one on save.
    const https: FrpTunnel = {
      ...stored,
      tunnelType: 'https',
      protocol: 'web',
      customDomains: 'tunnel.example.net',
      visitorPort: null,
    };
    const { container } = openModal({ editing: https });
    await tick();
    await fireEvent.change(typeSelect(container), { target: { value: 'stcp' } });
    await tick();
    expect(secretInput(container).placeholder).toContain('automatisch generiert');
  });
});

describe('TunnelModal hands a saved change to the tunnel', () => {
  // The desktop's own frpc takes the change now, not at the next 60 s tick. The dialog
  // does not wait for it: behind a running reconciliation it takes two.
  const deleteBtn = (c: HTMLElement) => c.querySelector('.btn.danger') as HTMLButtonElement;
  const actions = {
    create: {
      api: () => frpApi.createTunnel,
      async run() {
        const m = openModal();
        await tick();
        await fireEvent.input(nameInput(m.container), { target: { value: 'k01-ssh' } });
        await fireEvent.input(numberInputs(m.container)[0], { target: { value: '22' } });
        await fireEvent.click(saveBtn(m.container));
        await tick();
        return m;
      },
    },
    update: {
      api: () => frpApi.updateTunnel,
      async run() {
        const m = openModal({ editing: stored });
        await tick();
        await fireEvent.click(saveBtn(m.container));
        await tick();
        return m;
      },
    },
    delete: {
      api: () => frpApi.removeTunnel,
      async run() {
        const m = openModal({ editing: stored });
        await tick();
        h.confirmDialog.mockResolvedValueOnce(true);
        await fireEvent.click(deleteBtn(m.container));
        await tick();
        return m;
      },
    },
  };
  const kinds = ['create', 'update', 'delete'] as const;
  afterEach(() => {
    h.refreshResult = () => Promise.resolve();
  });

  it.each(kinds)('%s: asks for one reconciliation and closes', async (kind) => {
    const { onSaved, onClose } = await actions[kind].run();

    expect(actions[kind].api()).toHaveBeenCalledTimes(1);
    expect(h.refreshNow).toHaveBeenCalledTimes(1);
    expect(onSaved).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it.each(kinds)('%s: closes while the reconciliation still runs', async (kind) => {
    h.refreshResult = () => new Promise<void>(() => {});

    const { onSaved, onClose } = await actions[kind].run();

    expect(h.refreshNow).toHaveBeenCalledTimes(1);
    expect(onSaved).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it.each(kinds)('%s: closes when the reconciliation fails, nothing unhandled', async (kind) => {
    const unhandled: unknown[] = [];
    const onUnhandled = (reason: unknown) => unhandled.push(reason);
    process.on('unhandledRejection', onUnhandled);
    try {
      h.refreshResult = () => Promise.reject(new Error('reconcile failed'));

      const { onSaved, onClose } = await actions[kind].run();
      // Node reports an unhandled rejection after the microtasks of a task have run.
      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(h.refreshNow).toHaveBeenCalledTimes(1);
      expect(onSaved).toHaveBeenCalledTimes(1);
      expect(onClose).toHaveBeenCalledTimes(1);
      expect(unhandled).toEqual([]);
      expect(reportError).not.toHaveBeenCalled();
    } finally {
      process.off('unhandledRejection', onUnhandled);
    }
  });

  it.each(kinds)('%s: a failed save asks for none and stays open', async (kind) => {
    vi.mocked(actions[kind].api()).mockRejectedValueOnce(new Error('500'));

    const { onSaved, onClose } = await actions[kind].run();

    expect(reportError).toHaveBeenCalledTimes(1);
    expect(h.refreshNow).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe('TunnelModal names (R-1210)', () => {
  it('needs no name and previews the display name the server derives', async () => {
    const { container, getByTestId } = openModal();
    await tick();
    expect(getByTestId('shown-as').textContent).toContain('web01.example.org · SSH (FRP)');
    await fireEvent.input(numberInputs(container)[0], { target: { value: '22' } });
    await fireEvent.click(saveBtn(container));
    await tick();
    expect(vi.mocked(frpApi.createTunnel).mock.calls[0][1]).toMatchObject({
      name: 'web01.example.org-ssh',
      label: '',
    });
  });
});

// A web tunnel's connection asks for scheme and path instead of a user (R-1540).
describe('TunnelModal web auto-connection', () => {
  const protocolSelect = (c: HTMLElement) =>
    within(c).getByLabelText('Protokoll') as HTMLSelectElement;
  const autoBox = (c: HTMLElement) =>
    within(c).getByLabelText('Verbindung automatisch anlegen') as HTMLInputElement;
  const schemeSelect = (c: HTMLElement) =>
    within(c).queryByLabelText('Schema') as HTMLSelectElement | null;
  const pathInput = (c: HTMLElement) =>
    within(c).queryByLabelText('Pfad (optional)') as HTMLInputElement | null;
  const userInput = (c: HTMLElement) => within(c).queryByLabelText('Benutzer für Auto-Verbindung');

  it('asks scheme (https on 8006, following the port) and path, and sends them', async () => {
    const { container } = openModal();
    await tick();
    await fireEvent.change(protocolSelect(container), { target: { value: 'web' } });
    await fireEvent.click(autoBox(container));
    await tick();

    expect(userInput(container)).toBeNull();
    expect(schemeSelect(container)?.value).toBe('https');
    await fireEvent.input(numberInputs(container)[0], { target: { value: '8080' } });
    await tick();
    expect(schemeSelect(container)?.value).toBe('http');
    await fireEvent.change(schemeSelect(container)!, { target: { value: 'https' } });
    await fireEvent.input(numberInputs(container)[0], { target: { value: '80' } });
    await fireEvent.input(pathInput(container)!, { target: { value: '/ui/' } });
    await tick();
    expect(schemeSelect(container)?.value).toBe('https');

    await fireEvent.click(saveBtn(container));
    await tick();
    expect(vi.mocked(frpApi.createTunnel).mock.calls[0][1]).toMatchObject({
      protocol: 'web',
      local_port: 80,
      auto_create_connection: true,
      auto_connection_username: null,
      auto_connection_scheme: 'https',
      auto_connection_path: '/ui/',
    });
  });

  it('blocks a path the server would refuse', async () => {
    const { container } = openModal();
    await tick();
    await fireEvent.change(protocolSelect(container), { target: { value: 'web' } });
    await fireEvent.click(autoBox(container));
    await tick();
    await fireEvent.input(pathInput(container)!, { target: { value: 'ui' } });
    await fireEvent.click(saveBtn(container));
    await tick();
    expect(frpApi.createTunnel).not.toHaveBeenCalled();
    expect(reportError).toHaveBeenCalledTimes(1);
  });

  it('keeps the user field for ssh and sends the scheme when a linked tunnel turns web', async () => {
    const { container } = openModal({ editing: { ...stored, connectionId: 'conn-1' } });
    await tick();
    expect(userInput(container)).not.toBeNull();
    expect(schemeSelect(container)).toBeNull();

    await fireEvent.change(protocolSelect(container), { target: { value: 'web' } });
    await fireEvent.input(numberInputs(container)[0], { target: { value: '443' } });
    await tick();
    expect(schemeSelect(container)?.value).toBe('https');
    await fireEvent.click(saveBtn(container));
    await tick();
    expect(vi.mocked(frpApi.updateTunnel).mock.calls[0][2]).toMatchObject({
      protocol: 'web',
      auto_connection_scheme: 'https',
      auto_connection_path: null,
    });
  });

  it('neither asks nor sends a scheme for an unchanged web tunnel', async () => {
    const { container } = openModal({
      editing: { ...stored, protocol: 'web', localPort: 8006, connectionId: 'conn-1' },
    });
    await tick();
    expect(schemeSelect(container)).toBeNull();
    await fireEvent.click(saveBtn(container));
    await tick();
    expect(vi.mocked(frpApi.updateTunnel).mock.calls[0][2]).not.toHaveProperty(
      'auto_connection_scheme',
    );
  });

  it('asks only the path for an HTTPS tunnel, whose connection is always https', async () => {
    const { container } = openModal();
    await tick();
    await fireEvent.change(protocolSelect(container), { target: { value: 'web' } });
    await fireEvent.change(typeSelect(container), { target: { value: 'https' } });
    await fireEvent.click(autoBox(container));
    await tick();
    expect(schemeSelect(container)).toBeNull();
    expect(pathInput(container)).not.toBeNull();
  });
});
