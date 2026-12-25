// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The alert rules panel (R-1064): one row per rule with a switch for its state, the
// "+ Alert" action and the edit button. The rule modal is stubbed.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, screen, fireEvent, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';

const h = vi.hoisted(() => ({
  modal: vi.fn(),
  toggleAlert: vi.fn(),
  loadAlerts: vi.fn(),
  loadTemplates: vi.fn(),
  // The rules the store starts with; a test that empties the store gets them back in afterEach.
  rules: [
    {
      id: 'r1',
      name: 'cpu-high',
      channel: 'webhook',
      matchSeverity: 'critical',
      cooldownMinutes: 15,
      enabled: true,
    },
    { id: 'r2', name: 'disk-full', channel: 'email', cooldownMinutes: 60, enabled: false },
  ],
}));

vi.mock('$lib/stores/monitoring', async () => {
  const { writable } = await import('svelte/store');
  return {
    monitoringAlerts: writable(h.rules),
    monitoringServers: writable([{ id: 's1', name: 'web01', hostname: 'web01.example' }]),
    monitoringTemplates: writable([{ id: 't1', name: 'Linux Basis' }]),
    monitoringLists: writable({
      alerts: { loaded: true, error: null },
      log: { loaded: true, error: null },
      templates: { loaded: true, error: null },
    }),
    loadAlerts: h.loadAlerts,
    loadTemplates: h.loadTemplates,
    toggleAlert: h.toggleAlert,
  };
});
vi.mock('./AlertRuleModal.svelte', () => ({ default: h.modal }));

import { setLanguage } from '$lib/i18n';
import { monitoringAlerts, monitoringLists } from '$lib/stores/monitoring';
import MonitoringAlerts from './MonitoringAlerts.svelte';

setLanguage('de');
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  (monitoringAlerts as unknown as { set: (v: unknown[]) => void }).set(h.rules);
  setAlertsList({ loaded: true, error: null });
  (monitoringLists as unknown as { update: (f: (l: object) => object) => void }).update((l) => ({
    ...l,
    templates: { loaded: true, error: null },
  }));
});

function setAlertsList(alerts: { loaded: boolean; error: string | null }): void {
  (monitoringLists as unknown as { update: (f: (l: object) => object) => void }).update((l) => ({
    ...l,
    alerts,
  }));
}

type ModalProps = { open: boolean; editing: { id: string } | null };
const modalProps = (): ModalProps => h.modal.mock.calls.at(-1)?.[1] as ModalProps;

describe('MonitoringAlerts (R-1064)', () => {
  it('lists every rule with its state on a switch', async () => {
    const { container } = render(MonitoringAlerts);
    await tick();
    const names = [...container.querySelectorAll('.mon-alert-name')].map((n) => n.textContent);
    expect(names).toEqual(['cpu-high', 'disk-full']);
    expect(container.querySelector('.mon-alert-meta')?.textContent).toContain('Cooldown: 15m');
    const switches = screen.getAllByRole('switch', { name: 'Aktiv' });
    expect(switches.map((s) => s.getAttribute('aria-checked'))).toEqual(['true', 'false']);
  });

  it('the switch toggles that rule', async () => {
    render(MonitoringAlerts);
    await tick();
    await fireEvent.click(screen.getAllByRole('switch')[1]);
    expect(h.toggleAlert).toHaveBeenCalledWith('r2');
  });

  // R-2078: a second click before /toggle answered would flip the rule straight back.
  it('locks the switch until the toggle answered', async () => {
    let answer: () => void = () => {};
    h.toggleAlert.mockReturnValueOnce(new Promise<void>((r) => (answer = r)));
    render(MonitoringAlerts);
    await tick();
    const sw = () => screen.getAllByRole('switch')[1] as HTMLButtonElement;
    await fireEvent.click(sw());
    await fireEvent.click(sw());
    expect(h.toggleAlert).toHaveBeenCalledTimes(1);
    expect(sw().disabled).toBe(true);
    answer();
    await waitFor(() => expect(sw().disabled).toBe(false));
  });

  it('"+ Alert" opens an empty rule, edit opens the rule', async () => {
    const { container } = render(MonitoringAlerts);
    await tick();
    expect(modalProps().open).toBe(false);
    await fireEvent.click(container.querySelector('[data-action="alert-new"]') as HTMLElement);
    expect(modalProps().open).toBe(true);
    expect(modalProps().editing).toBeNull();
    await fireEvent.click(screen.getAllByRole('button', { name: 'Bearbeiten' })[0]);
    expect(modalProps().editing?.id).toBe('r1');
  });

  it('shows the empty state without rules', async () => {
    (monitoringAlerts as unknown as { set: (v: unknown[]) => void }).set([]);
    const { container } = render(MonitoringAlerts);
    await tick();
    expect(container.querySelector('.mon-empty')?.textContent).toBe('Keine Alert-Regeln');
    expect(screen.queryAllByRole('switch')).toHaveLength(0);
  });
});

describe('MonitoringAlerts before and after a failed load (R-2075)', () => {
  it('says it loads while no answer came yet', async () => {
    (monitoringAlerts as unknown as { set: (v: unknown[]) => void }).set([]);
    setAlertsList({ loaded: false, error: null });
    const { container } = render(MonitoringAlerts);
    await tick();
    expect(container.querySelector('.mon-empty')?.textContent).toBe('Lädt …');
  });

  it('shows the error with a retry instead of "no rules"', async () => {
    (monitoringAlerts as unknown as { set: (v: unknown[]) => void }).set([]);
    setAlertsList({ loaded: false, error: 'timeout' });
    const { container } = render(MonitoringAlerts);
    await tick();
    expect(screen.getByRole('alert').textContent).toContain('timeout');
    expect(container.querySelector('.mon-empty')).toBeNull();
    await fireEvent.click(screen.getByRole('button', { name: 'Erneut versuchen' }));
    expect(h.loadAlerts).toHaveBeenCalledTimes(1);
  });

  it('keeps the rules it had under the error', async () => {
    setAlertsList({ loaded: true, error: 'timeout' });
    render(MonitoringAlerts);
    await tick();
    expect(screen.getByRole('alert')).not.toBeNull();
    expect(screen.getAllByRole('switch')).toHaveLength(2);
  });
});

describe('MonitoringAlerts says where a rule applies (R-2076)', () => {
  function scopeOf(container: HTMLElement, name: string): string | undefined {
    const row = [...container.querySelectorAll('.mon-alert-row')].find(
      (r) => r.querySelector('.mon-alert-name')?.textContent === name,
    );
    return row?.querySelector('.mon-alert-scope')?.textContent?.trim();
  }

  it('names the server, the template or all servers', async () => {
    const { container } = render(MonitoringAlerts);
    (monitoringAlerts as unknown as { set: (v: unknown[]) => void }).set([
      { id: 'a', name: 'global', channel: 'email', cooldownMinutes: 5, enabled: true },
      {
        id: 'b',
        name: 'one-server',
        channel: 'email',
        cooldownMinutes: 5,
        enabled: true,
        matchServerId: 's1',
      },
      {
        id: 'c',
        name: 'from-template',
        channel: 'email',
        cooldownMinutes: 5,
        enabled: true,
        matchServerId: 's1',
        templateId: 't1',
      },
      {
        id: 'd',
        name: 'gone-server',
        channel: 'email',
        cooldownMinutes: 5,
        enabled: true,
        matchServerId: 'fedcba98-0000-1111',
      },
    ]);
    await tick();
    expect(scopeOf(container, 'global')).toBe('Alle Server');
    expect(scopeOf(container, 'one-server')).toBe('Server: web01');
    expect(scopeOf(container, 'from-template')).toBe('Vorlage: Linux Basis · Server: web01');
    expect(scopeOf(container, 'gone-server')).toBe('Server: fedcba98…');
  });

  it('loads the templates once when the templates tab never did', () => {
    (monitoringLists as unknown as { update: (f: (l: object) => object) => void }).update((l) => ({
      ...l,
      templates: { loaded: false, error: null },
    }));
    render(MonitoringAlerts);
    expect(h.loadTemplates).toHaveBeenCalledTimes(1);
  });

  it('does not load the templates again when they are there', () => {
    render(MonitoringAlerts);
    expect(h.loadTemplates).not.toHaveBeenCalled();
  });
});
