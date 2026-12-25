// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2084: the log of sent alerts says when it is empty, otherwise one line per entry with the
// transition, whether sending worked and the error of a failed one.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, screen } from '@testing-library/svelte';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';
import type { AlertLogEntry } from '$lib/api/types';
import type { ListStatus } from '$lib/stores/monitoring';

const h = vi.hoisted(() => ({ loadAlertLog: vi.fn(), loadAlerts: vi.fn() }));
vi.mock('$lib/stores/monitoring', async () => {
  const { writable } = await import('svelte/store');
  const loaded = { loaded: true, error: null };
  return {
    monitoringLog: writable([]),
    monitoringLists: writable({ alerts: loaded, log: loaded, templates: loaded }),
    monitoringChecks: writable([]),
    monitoringServers: writable([]),
    monitoringAlerts: writable([]),
    loadAlertLog: h.loadAlertLog,
    loadAlerts: h.loadAlerts,
  };
});

import {
  monitoringAlerts,
  monitoringChecks,
  monitoringLists,
  monitoringLog,
  monitoringServers,
} from '$lib/stores/monitoring';
import { setLanguage } from '$lib/i18n';
import MonitoringLog from './MonitoringLog.svelte';

const log = monitoringLog as unknown as Writable<AlertLogEntry[]>;
const lists = monitoringLists as unknown as Writable<Record<string, ListStatus>>;
const loaded: ListStatus = { loaded: true, error: null };
const entry = (id: number, over: Partial<AlertLogEntry> = {}): AlertLogEntry => ({
  id,
  sentAt: '2026-11-30T11:00:00Z',
  alertRuleId: 'r1',
  checkId: 'c1',
  oldStatus: 'ok',
  newStatus: 'critical',
  success: true,
  error: null,
  ...over,
});

setLanguage('de');
afterEach(() => {
  cleanup();
  log.set([]);
  lists.set({ alerts: loaded, log: loaded, templates: loaded });
  (monitoringChecks as unknown as Writable<unknown[]>).set([]);
  (monitoringServers as unknown as Writable<unknown[]>).set([]);
  (monitoringAlerts as unknown as Writable<unknown[]>).set([]);
  vi.clearAllMocks();
});

describe('MonitoringLog', () => {
  it('says there are no entries', () => {
    const { container } = render(MonitoringLog);
    expect(container.textContent).toContain('Keine Einträge');
    expect(container.querySelector('.mon-log-entry')).toBeNull();
  });

  it('lists one line per entry with transition, result and error', async () => {
    const { container } = render(MonitoringLog);
    log.set([
      entry(1),
      entry(2, { oldStatus: 'critical', newStatus: 'ok', success: false, error: 'SMTP down' }),
    ]);
    await tick();
    const lines = [...container.querySelectorAll('.mon-log-entry')];
    expect(lines).toHaveLength(2);
    expect(lines[0].querySelector('.mon-log-transition')?.textContent).toBe('ok → critical');
    expect(lines[0].querySelector('.mon-log-result')?.textContent?.trim()).toBe('✓');
    expect(lines[0].querySelector('.mon-log-result')?.classList.contains('failed')).toBe(false);
    expect(lines[1].querySelector('.mon-log-transition')?.textContent).toBe('critical → ok');
    expect(lines[1].querySelector('.mon-log-result')?.textContent?.trim()).toBe('✗');
    expect(lines[1].querySelector('.mon-log-result')?.classList.contains('failed')).toBe(true);
    expect(lines[1].querySelector('.mon-log-error')?.textContent).toBe('SMTP down');
    expect(container.textContent).not.toContain('Keine Einträge');
  });
});

describe('MonitoringLog before and after a failed load (R-2075)', () => {
  it('says it loads while no answer came yet', () => {
    lists.update((l) => ({ ...l, log: { loaded: false, error: null } }));
    const { container } = render(MonitoringLog);
    expect(container.textContent).toContain('Lädt …');
    expect(container.textContent).not.toContain('Keine Einträge');
  });

  it('shows the error with a retry instead of "no entries"', async () => {
    lists.update((l) => ({ ...l, log: { loaded: false, error: 'timeout' } }));
    const { container } = render(MonitoringLog);
    expect(screen.getByRole('alert').textContent).toContain('timeout');
    expect(container.textContent).not.toContain('Keine Einträge');
    expect(container.textContent).not.toContain('Lädt …');
    await fireEvent.click(screen.getByRole('button', { name: 'Erneut versuchen' }));
    expect(h.loadAlertLog).toHaveBeenCalledTimes(1);
  });

  it('keeps the entries it had under the error', () => {
    log.set([entry(1)]);
    lists.update((l) => ({ ...l, log: { loaded: true, error: 'timeout' } }));
    const { container } = render(MonitoringLog);
    expect(screen.getByRole('alert')).not.toBeNull();
    expect(container.querySelectorAll('.mon-log-entry')).toHaveLength(1);
  });
});

describe('MonitoringLog names check, server and rule of an entry (R-2076)', () => {
  it('resolves the ids over the loaded checks, servers and rules', () => {
    (monitoringChecks as unknown as Writable<unknown[]>).set([
      { id: 'c1', name: 'cpu-load', serverId: 's1' },
    ]);
    (monitoringServers as unknown as Writable<unknown[]>).set([
      { id: 's1', name: 'web01', hostname: 'web01.example' },
    ]);
    (monitoringAlerts as unknown as Writable<unknown[]>).set([{ id: 'r1', name: 'ops-mail' }]);
    log.set([entry(1)]);
    const { container } = render(MonitoringLog);
    const line = container.querySelector('.mon-log-entry');
    expect(line?.querySelector('.mon-log-check')?.textContent).toBe('cpu-load');
    expect(line?.querySelector('.mon-log-server')?.textContent).toBe('web01');
    expect(line?.querySelector('.mon-log-rule')?.textContent).toContain('ops-mail');
  });

  it('shows an unknown check and rule as a shortened id', () => {
    log.set([entry(1, { checkId: 'abcdef12-3456-7890', alertRuleId: '98765432-aaaa-bbbb' })]);
    const { container } = render(MonitoringLog);
    const line = container.querySelector('.mon-log-entry');
    expect(line?.querySelector('.mon-log-check')?.textContent).toBe('abcdef12…');
    expect(line?.querySelector('.mon-log-rule')?.textContent).toContain('98765432…');
    expect(line?.querySelector('.mon-log-server')).toBeNull();
  });

  it('shows the server of a known check as a shortened id when nothing names it', () => {
    (monitoringChecks as unknown as Writable<unknown[]>).set([
      { id: 'c1', name: 'cpu-load', serverId: 'fedcba98-0000-1111' },
    ]);
    log.set([entry(1)]);
    const { container } = render(MonitoringLog);
    const line = container.querySelector('.mon-log-entry');
    expect(line?.querySelector('.mon-log-check')?.textContent).toBe('cpu-load');
    expect(line?.querySelector('.mon-log-server')?.textContent).toBe('fedcba98…');
  });

  it('loads the rules once when the alerts tab never did', () => {
    lists.update((l) => ({ ...l, alerts: { loaded: false, error: null } }));
    render(MonitoringLog);
    expect(h.loadAlerts).toHaveBeenCalledTimes(1);
  });

  it('does not load the rules again when they are there', () => {
    render(MonitoringLog);
    expect(h.loadAlerts).not.toHaveBeenCalled();
  });
});
