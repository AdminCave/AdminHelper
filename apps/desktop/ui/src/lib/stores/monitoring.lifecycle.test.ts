// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Monitoring page lifecycle: activateMonitoring starts a 30 s poll, a second start does not
// double it, and deactivateMonitoring ends the poll and the reload that runCheck scheduled.
// The page tests replace both functions with vi.fn(), so only this file runs the real timers.

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';

const h = vi.hoisted(() => ({
  session: { session: {}, settings: {} } as unknown,
  fetchStatus: vi.fn(),
  fetchServers: vi.fn(),
  fetchMaintenance: vi.fn(),
  fetchCatalog: vi.fn(),
  fetchOpenFindings: vi.fn(),
  fetchDiscovery: vi.fn(),
  runCheck: vi.fn(),
  reportError: vi.fn(),
}));

vi.mock('./session', () => ({ currentSession: () => h.session }));
vi.mock('$lib/api/monitoring', () => ({
  monitoringApi: {
    fetchStatus: h.fetchStatus,
    fetchServers: h.fetchServers,
    fetchMaintenance: h.fetchMaintenance,
    fetchCatalog: h.fetchCatalog,
    fetchOpenFindings: h.fetchOpenFindings,
    fetchDiscovery: h.fetchDiscovery,
    runCheck: h.runCheck,
  },
}));
vi.mock('./statusBar', () => ({ reportError: h.reportError, showStatus: vi.fn() }));
vi.mock('$lib/i18n', () => ({ tNow: (k: string) => k }));

import { activateMonitoring, deactivateMonitoring, runCheck } from './monitoring';

const POLL_MS = 30_000;
const RECHECK_MS = 2_000;

beforeEach(() => {
  vi.useFakeTimers();
  h.fetchStatus.mockReset().mockResolvedValue([]);
  h.fetchServers.mockReset().mockResolvedValue([]);
  h.fetchMaintenance.mockReset().mockResolvedValue([]);
  h.fetchCatalog.mockReset().mockResolvedValue([]);
  h.fetchOpenFindings.mockReset().mockResolvedValue([]);
  h.fetchDiscovery.mockReset().mockResolvedValue(null);
  h.runCheck.mockReset().mockResolvedValue(undefined);
});

afterEach(() => {
  // The store is module state: end this test's timers while the fake clock owns them.
  deactivateMonitoring();
  vi.useRealTimers();
});

async function settle(): Promise<void> {
  await vi.advanceTimersByTimeAsync(0);
}

describe('monitoring page poll', () => {
  it('loads once on start and again every 30 s', async () => {
    activateMonitoring();
    await settle();
    expect(h.fetchStatus).toHaveBeenCalledTimes(1);
    expect(h.fetchMaintenance).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(POLL_MS - 1);
    expect(h.fetchStatus).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(h.fetchStatus).toHaveBeenCalledTimes(2);
    expect(h.fetchMaintenance).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(h.fetchStatus).toHaveBeenCalledTimes(3);
  });

  it('a second start replaces the poll instead of doubling it', async () => {
    activateMonitoring();
    activateMonitoring();
    await settle();
    h.fetchStatus.mockClear();

    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(h.fetchStatus).toHaveBeenCalledTimes(1);
  });

  it('skips the tick while the window is hidden and reloads once when it shows again', async () => {
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
    try {
      activateMonitoring();
      await settle();
      h.fetchStatus.mockClear();
      await vi.advanceTimersByTimeAsync(POLL_MS * 3);
      expect(h.fetchStatus).not.toHaveBeenCalled();

      hidden.mockReturnValue(false);
      document.dispatchEvent(new Event('visibilitychange'));
      await settle();
      expect(h.fetchStatus).toHaveBeenCalledTimes(1);
    } finally {
      hidden.mockRestore();
    }
  });

  it('showing the window after the page was left reloads nothing', async () => {
    activateMonitoring();
    await settle();
    deactivateMonitoring();
    h.fetchStatus.mockClear();
    document.dispatchEvent(new Event('visibilitychange'));
    await settle();
    expect(h.fetchStatus).not.toHaveBeenCalled();
  });

  it('stop ends the poll', async () => {
    activateMonitoring();
    await settle();
    deactivateMonitoring();
    h.fetchStatus.mockClear();

    await vi.advanceTimersByTimeAsync(POLL_MS * 3);
    expect(h.fetchStatus).not.toHaveBeenCalled();
  });
});

describe('reload after runCheck', () => {
  it('reads the status back 2 s after the run was triggered', async () => {
    activateMonitoring();
    await settle();
    h.fetchStatus.mockClear();
    await runCheck('c1');
    expect(h.runCheck).toHaveBeenCalledWith(h.session, 'c1');
    expect(h.fetchStatus).not.toHaveBeenCalled();

    await vi.advanceTimersByTimeAsync(RECHECK_MS);
    expect(h.fetchStatus).toHaveBeenCalledTimes(1);
  });

  it('a second run restarts the wait instead of reloading twice', async () => {
    activateMonitoring();
    await settle();
    h.fetchStatus.mockClear();
    await runCheck('c1');
    await vi.advanceTimersByTimeAsync(RECHECK_MS - 500);
    await runCheck('c2');
    await vi.advanceTimersByTimeAsync(RECHECK_MS - 1);
    expect(h.fetchStatus).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(h.fetchStatus).toHaveBeenCalledTimes(1);
  });

  it('sets no reload when the page was already left', async () => {
    await runCheck('c1');
    await vi.advanceTimersByTimeAsync(RECHECK_MS * 5);
    expect(h.fetchStatus).not.toHaveBeenCalled();
  });

  it('stop cancels the pending reload', async () => {
    activateMonitoring();
    await settle();
    h.fetchStatus.mockClear();
    await runCheck('c1');
    deactivateMonitoring();

    await vi.advanceTimersByTimeAsync(RECHECK_MS * 5);
    expect(h.fetchStatus).not.toHaveBeenCalled();
  });
});
