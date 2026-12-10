// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2084: the log of sent alerts says when it is empty, otherwise one line per entry with the
// transition, whether sending worked and the error of a failed one.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup } from '@testing-library/svelte';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';
import type { AlertLogEntry } from '$lib/api/types';

vi.mock('$lib/stores/monitoring', async () => {
  const { writable } = await import('svelte/store');
  return { monitoringLog: writable([]) };
});

import { monitoringLog } from '$lib/stores/monitoring';
import { setLanguage } from '$lib/i18n';
import MonitoringLog from './MonitoringLog.svelte';

const log = monitoringLog as unknown as Writable<AlertLogEntry[]>;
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
