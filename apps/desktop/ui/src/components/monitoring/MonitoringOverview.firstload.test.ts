// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// T19: the first-load skeleton. hasLoaded is module-sticky, so this test needs a module registry
// of its own: vitest isolates files, which makes it independent of the order of MonitoringOverview.test.ts.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup } from '@testing-library/svelte';
import { tick } from 'svelte';

// ServerObjectsPage -> HistoryPanel -> uPlot needs matchMedia; never rendered here.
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
    // stores/connections derives its favorites from it on import (via ServerConnect).
    sessionStore: writable({ session: {}, settings: {} }),
  };
});

import { setLanguage } from '$lib/i18n';
import { loadMonitoring } from '$lib/stores/monitoring';
import MonitoringOverview from './MonitoringOverview.svelte';

setLanguage('de');

afterEach(cleanup);

describe('MonitoringOverview first load (T19)', () => {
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
});
