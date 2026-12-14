// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The start page keeps its monitoring numbers fresh: it reloads them every 30 s while the window is
// visible, once when it shows again, and stops when the page goes (R-1973).

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, cleanup } from '@testing-library/svelte';

const h = vi.hoisted(() => ({
  loadMonitoring: vi.fn(async () => {}),
}));

vi.mock('$lib/bridge', () => ({
  fetchConnectionsJwt: vi.fn(async () => []),
  syncConnections: vi.fn(async () => []),
  loadConnections: vi.fn(async () => []),
  saveConnections: vi.fn(async () => {}),
}));
vi.mock('$lib/stores/session', async () => {
  const { writable } = await import('svelte/store');
  return {
    sessionStore: writable({
      settings: { mode: 'server', url: null, allowSelfSignedCerts: false },
      session: { serverUrl: 'https://srv.example', username: 'alice', isAdmin: true },
    }),
  };
});
vi.mock('$lib/stores/monitoring', async () => {
  const { writable } = await import('svelte/store');
  return {
    loadServers: vi.fn(async () => {}),
    loadMonitoring: h.loadMonitoring,
    setSelectedServer: vi.fn(),
    setOverviewView: vi.fn(),
    monitoringChecks: writable([]),
    monitoringServers: writable([]),
    monitoringHasLoaded: writable(true),
    monitoringServersLoaded: writable(true),
    monitoringError: writable(null),
  };
});
vi.mock('$lib/stores/tunnel', async () => {
  const { writable } = await import('svelte/store');
  return { tunnel: writable({ ui: 'idle' }), tunnelMappings: writable([]) };
});

import Dashboard from './Dashboard.svelte';

function setHidden(hidden: boolean): void {
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden });
}

beforeEach(() => {
  vi.useFakeTimers();
  h.loadMonitoring.mockClear();
  setHidden(false);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  setHidden(false);
});

describe('Dashboard monitoring refresh', () => {
  it('reloads the monitoring every 30 s while the window is visible', async () => {
    render(Dashboard);
    await vi.advanceTimersByTimeAsync(0);
    expect(h.loadMonitoring).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(30_000);
    expect(h.loadMonitoring).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(h.loadMonitoring).toHaveBeenCalledTimes(3);
  });

  it('skips a hidden window and reloads once when it shows again', async () => {
    render(Dashboard);
    await vi.advanceTimersByTimeAsync(0);
    setHidden(true);
    await vi.advanceTimersByTimeAsync(90_000);
    expect(h.loadMonitoring).toHaveBeenCalledTimes(1);

    setHidden(false);
    document.dispatchEvent(new Event('visibilitychange'));
    await vi.advanceTimersByTimeAsync(0);
    expect(h.loadMonitoring).toHaveBeenCalledTimes(2);
  });

  it('stops reloading when the page goes', async () => {
    const view = render(Dashboard);
    await vi.advanceTimersByTimeAsync(0);
    view.unmount();
    await vi.advanceTimersByTimeAsync(90_000);
    document.dispatchEvent(new Event('visibilitychange'));
    await vi.advanceTimersByTimeAsync(0);
    expect(h.loadMonitoring).toHaveBeenCalledTimes(1);
  });
});
