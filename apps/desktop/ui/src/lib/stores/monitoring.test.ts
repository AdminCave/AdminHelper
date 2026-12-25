// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Monitoring store (6.42): the auto-select picks the worst-status server (pickWorstServerId /
// STATUS_PRIORITY), drops a selection whose server disappears, and the statusGen generation-token
// guard discards an out-of-order load result — a broken guard would show stale check status, the one
// thing a monitoring view must never do.

import { describe, it, expect, beforeEach, vi } from 'vitest';
import { get } from 'svelte/store';
import type { MonitorCheck, MonitorDiscovery, MonitorFinding } from '$lib/api/types';

// Hoisted mock state so the vi.mock factories (which run before imports) can close over it.
const h = vi.hoisted(() => ({
  session: { session: {}, settings: {} } as unknown,
  fetchStatus: vi.fn(),
  fetchServers: vi.fn(),
  fetchTemplates: vi.fn(),
  assignTemplate: vi.fn(),
  unassignTemplate: vi.fn(),
  assignTemplateTag: vi.fn(),
  unassignTemplateTag: vi.fn(),
  fetchCatalog: vi.fn(),
  fetchOpenFindings: vi.fn(),
  fetchAlerts: vi.fn(),
  fetchAlertLog: vi.fn(),
  fetchDiscovery: vi.fn(),
  requestScan: vi.fn(),
  checkAll: vi.fn(),
  adoptFinding: vi.fn(),
  adoptAllFindings: vi.fn(),
  dismissFinding: vi.fn(),
  updateCheckConfig: vi.fn(),
  reportError: vi.fn(),
  showStatus: vi.fn(),
}));

vi.mock('./session', () => ({ currentSession: () => h.session }));
vi.mock('$lib/api/monitoring', () => ({
  monitoringApi: {
    fetchStatus: h.fetchStatus,
    fetchServers: h.fetchServers,
    fetchTemplates: h.fetchTemplates,
    assignTemplate: h.assignTemplate,
    unassignTemplate: h.unassignTemplate,
    assignTemplateTag: h.assignTemplateTag,
    unassignTemplateTag: h.unassignTemplateTag,
    fetchCatalog: h.fetchCatalog,
    fetchOpenFindings: h.fetchOpenFindings,
    fetchAlerts: h.fetchAlerts,
    fetchAlertLog: h.fetchAlertLog,
    fetchDiscovery: h.fetchDiscovery,
    requestScan: h.requestScan,
    checkAll: h.checkAll,
    adoptFinding: h.adoptFinding,
    adoptAllFindings: h.adoptAllFindings,
    dismissFinding: h.dismissFinding,
    updateCheckConfig: h.updateCheckConfig,
  },
}));
vi.mock('./statusBar', () => ({ reportError: h.reportError, showStatus: h.showStatus }));
vi.mock('$lib/i18n', () => ({ tNow: (k: string) => k }));

import {
  loadMonitoring,
  selectedServerId,
  monitoringChecks,
  monitoringServers,
  monitoringServersLoaded,
  loadServers,
  setSelectedServer,
  assignTemplateToServers,
  unassignTemplateFromServer,
  assignTagToTemplate,
  monitoringError,
  loadCatalog,
  loadFindings,
  loadAlerts,
  loadAlertLog,
  loadDiscovery,
  requestScan,
  checkAll,
  adoptFinding,
  adoptAllFindings,
  dismissFinding,
  monitoringCatalog,
  monitoringFindings,
  monitoringAlerts,
  monitoringLog,
  monitoringLists,
  loadTemplates,
  monitoringTemplates,
  monitoringFindingsError,
  monitoringDiscovery,
  monitoring,
  overviewView,
  openServerPage,
  setOverviewView,
  setTab,
  ignoreService,
} from './monitoring';
import { IpcError, SESSION_EXPIRED } from '$lib/utils/errors';

function check(serverId: string, status: string): MonitorCheck {
  return { id: `${serverId}-${status}`, serverId, state: { status } } as unknown as MonitorCheck;
}

describe('monitoring store (6.42)', () => {
  beforeEach(() => {
    h.fetchStatus.mockReset();
    setSelectedServer(null);
  });

  it('auto-selects the worst-status server when nothing is selected', async () => {
    h.fetchStatus.mockResolvedValue([check('srv-ok', 'ok'), check('srv-crit', 'critical')]);
    await loadMonitoring();
    expect(get(selectedServerId)).toBe('srv-crit'); // critical (prio 4) beats ok (prio 0)
  });

  it('drops the selection when its server disappears, then re-selects the worst', async () => {
    setSelectedServer('srv-gone');
    h.fetchStatus.mockResolvedValue([check('srv-a', 'warning')]);
    await loadMonitoring();
    expect(get(selectedServerId)).toBe('srv-a'); // srv-gone absent -> dropped -> auto-select
  });

  it('discards an out-of-order load result (statusGen guard)', async () => {
    // First load is slow, second is fast; the stale first result must not overwrite the newer one.
    let resolveSlow!: (v: MonitorCheck[]) => void;
    const slow = new Promise<MonitorCheck[]>((r) => {
      resolveSlow = r;
    });
    h.fetchStatus.mockReturnValueOnce(slow); // gen 1
    h.fetchStatus.mockResolvedValueOnce([check('srv-fast', 'ok')]); // gen 2

    const p1 = loadMonitoring();
    const p2 = loadMonitoring();
    await p2; // the newer load wins
    resolveSlow([check('srv-stale', 'critical')]); // the stale load resolves late
    await p1;

    // gen 2's result stands; the stale gen 1 result was discarded by the guard.
    expect(get(monitoringChecks).map((c) => c.serverId)).toEqual(['srv-fast']);
  });
});

describe('template assignment store actions (T13)', () => {
  const three = [
    { id: 's1', hostname: 'h1', name: 'n1' },
    { id: 's2', hostname: 'h2', name: 'n2' },
    { id: 's3', hostname: 'h3', name: 'n3' },
  ];

  beforeEach(() => {
    for (const fn of [
      h.assignTemplate,
      h.unassignTemplate,
      h.assignTemplateTag,
      h.fetchTemplates,
      h.reportError,
      h.showStatus,
    ]) {
      fn.mockReset();
    }
    h.fetchTemplates.mockResolvedValue([]);
  });

  it('bulk assign reports each failure individually without aborting', async () => {
    h.assignTemplate
      .mockResolvedValueOnce({})
      .mockRejectedValueOnce(new Error('409'))
      .mockResolvedValueOnce({});
    const ok = await assignTemplateToServers('tpl-1', three);
    expect(h.assignTemplate).toHaveBeenCalledTimes(3); // no abort after the failure
    expect(h.reportError).toHaveBeenCalledTimes(1);
    expect(h.fetchTemplates).toHaveBeenCalled(); // reload runs regardless
    expect(ok).toBe(false);
    expect(h.showStatus).not.toHaveBeenCalled(); // no success toast on partial failure
  });

  it('bulk assign success reloads and reports success', async () => {
    h.assignTemplate.mockResolvedValue({});
    const ok = await assignTemplateToServers('tpl-1', three);
    expect(ok).toBe(true);
    expect(h.showStatus).toHaveBeenCalledTimes(1);
  });

  it('unassign failure reports and returns false', async () => {
    h.unassignTemplate.mockRejectedValue(new Error('boom'));
    expect(await unassignTemplateFromServer('tpl-1', 's1')).toBe(false);
    expect(h.reportError).toHaveBeenCalledTimes(1);
  });

  it('tag assign failure reports and returns false', async () => {
    h.assignTemplateTag.mockRejectedValue(new Error('409'));
    expect(await assignTagToTemplate('tpl-1', 'web')).toBe(false);
    expect(h.reportError).toHaveBeenCalledTimes(1);
  });
});

// R-0261: a network error from the backend carries the ERR_* codes in its source chain
// (error.rs); they are for the code, the page shows the prose.
const PIN_MISMATCH =
  'error sending request: client error (Connect): ' +
  'ERR_TOFU_PIN_MISMATCH: AdminHelper TOFU: Das Server-Zertifikat für x hat sich geändert';
const PROSE =
  'error sending request: client error (Connect): ' +
  'AdminHelper TOFU: Das Server-Zertifikat für x hat sich geändert';

describe('monitoring store: a failed load without the machine codes (R-0261)', () => {
  beforeEach(() => h.fetchStatus.mockReset());

  it('keeps the prose for the overview', async () => {
    h.fetchStatus.mockRejectedValueOnce(PIN_MISMATCH);
    await loadMonitoring();
    expect(get(monitoringError)).toBe(PROSE);
  });

  it('still shows no error for an expired session', async () => {
    h.reportError.mockClear();
    h.fetchStatus.mockRejectedValueOnce(
      new IpcError('Session expired, please sign in again', SESSION_EXPIRED),
    );
    await loadMonitoring();
    expect(get(monitoringError)).toBeNull();
    expect(get(monitoringChecks)).toEqual([]);
    expect(h.reportError).not.toHaveBeenCalled();
  });

  it('a failed poll after a load keeps the checks and the selection (R-1975)', async () => {
    setSelectedServer(null);
    h.fetchStatus.mockResolvedValueOnce([check('srv-a', 'warning')]);
    await loadMonitoring();
    h.fetchStatus.mockRejectedValueOnce(new Error('proxy down'));
    await loadMonitoring();
    expect(get(monitoringChecks).map((c) => c.serverId)).toEqual(['srv-a']);
    expect(get(selectedServerId)).toBe('srv-a');
    expect(get(monitoringError)).toBe('proxy down');
  });

  it('shows a text that only names the code', async () => {
    h.fetchStatus.mockRejectedValueOnce(new Error(SESSION_EXPIRED));
    await loadMonitoring();
    expect(get(monitoringError)).toBe(SESSION_EXPIRED);
  });
});

describe('module data of the server page (arch-monitoring-ui T3)', () => {
  const finding = (id: string) => ({ id, serverId: 'srv-1' }) as unknown as MonitorFinding;
  const discovery = (serverId: string, scanRequestedAt: string | null) =>
    ({ serverId, scanRequestedAt }) as unknown as MonitorDiscovery;

  beforeEach(() => {
    for (const fn of [
      h.fetchStatus,
      h.fetchCatalog,
      h.fetchOpenFindings,
      h.fetchDiscovery,
      h.requestScan,
      h.checkAll,
      h.showStatus,
      h.adoptFinding,
      h.adoptAllFindings,
      h.dismissFinding,
      h.reportError,
    ]) {
      fn.mockReset();
    }
    h.fetchStatus.mockResolvedValue([check('srv-1', 'ok')]);
  });

  it('adopting a finding reloads the checks and the open findings', async () => {
    const result = {
      finding: finding('f1'),
      enabledChecks: ['c1'],
      disabledChecks: [],
      skippedChecks: [],
    };
    h.adoptFinding.mockResolvedValue(result);
    h.fetchOpenFindings.mockResolvedValue([]);

    expect(await adoptFinding('f1')).toBe(result);
    expect(h.adoptFinding).toHaveBeenCalledWith(h.session, 'f1');
    expect(h.fetchStatus).toHaveBeenCalledTimes(1);
    expect(h.fetchOpenFindings).toHaveBeenCalledTimes(1);
    expect(get(monitoringFindings)).toEqual([]);
  });

  it('a failed adoption is reported, returns null and reloads nothing', async () => {
    h.adoptFinding.mockRejectedValue(new Error('module not in catalog'));

    expect(await adoptFinding('f1')).toBeNull();
    expect(h.reportError).toHaveBeenCalledWith('module not in catalog');
    expect(h.fetchStatus).not.toHaveBeenCalled();
    expect(h.fetchOpenFindings).not.toHaveBeenCalled();
  });

  it('adopt all hands the partial failures to the caller and reloads both lists', async () => {
    const result = { adopted: [], failed: [{ findingId: 'f2', reason: 'gone' }] };
    h.adoptAllFindings.mockResolvedValue(result);
    h.fetchOpenFindings.mockResolvedValue([finding('f2')]);

    expect(await adoptAllFindings('srv-1')).toBe(result);
    expect(h.adoptAllFindings).toHaveBeenCalledWith(h.session, 'srv-1');
    expect(h.fetchStatus).toHaveBeenCalledTimes(1);
    expect(get(monitoringFindings).map((f) => f.id)).toEqual(['f2']);
  });

  it('dismissing reloads only the findings', async () => {
    h.dismissFinding.mockResolvedValue(finding('f1'));
    h.fetchOpenFindings.mockResolvedValue([]);

    expect(await dismissFinding('f1')).toBe(true);
    expect(h.fetchOpenFindings).toHaveBeenCalledTimes(1);
    expect(h.fetchStatus).not.toHaveBeenCalled();
  });

  it('a failed findings load keeps the list and its error until a load succeeds', async () => {
    h.fetchOpenFindings.mockResolvedValueOnce([finding('f1')]);
    await loadFindings();
    h.fetchOpenFindings.mockRejectedValueOnce(new Error('monitoring unreachable'));
    await loadFindings();

    // An outage must not read as "nothing new found".
    expect(get(monitoringFindings).map((f) => f.id)).toEqual(['f1']);
    expect(get(monitoringFindingsError)).toBe('monitoring unreachable');

    h.fetchOpenFindings.mockResolvedValueOnce([]);
    await loadFindings();
    expect(get(monitoringFindingsError)).toBeNull();
    expect(get(monitoringFindings)).toEqual([]);
  });

  it('an expired session leaves no findings error behind', async () => {
    h.fetchOpenFindings.mockRejectedValue(
      new IpcError('Session expired, please sign in again', SESSION_EXPIRED),
    );
    await loadFindings();
    expect(get(monitoringFindingsError)).toBeNull();
  });

  it('discards an out-of-order findings result (findingsGen guard)', async () => {
    let resolveSlow!: (v: MonitorFinding[]) => void;
    h.fetchOpenFindings.mockReturnValueOnce(
      new Promise<MonitorFinding[]>((r) => {
        resolveSlow = r;
      }),
    );
    h.fetchOpenFindings.mockResolvedValueOnce([finding('fresh')]);

    const p1 = loadFindings();
    await loadFindings();
    resolveSlow([finding('stale')]);
    await p1;

    expect(get(monitoringFindings).map((f) => f.id)).toEqual(['fresh']);
  });

  it('loads the catalog once per sign-in and again after a new one', async () => {
    const before = h.session;
    try {
      h.session = { session: { token: 'a' }, settings: {} };
      h.fetchCatalog.mockResolvedValue({ version: '1', modules: [] });
      await loadCatalog();
      await loadCatalog();
      expect(h.fetchCatalog).toHaveBeenCalledTimes(1);
      expect(get(monitoringCatalog)?.version).toBe('1');

      h.session = { session: { token: 'b' }, settings: {} };
      h.fetchCatalog.mockResolvedValue({ version: '2', modules: [] });
      await loadCatalog();
      expect(h.fetchCatalog).toHaveBeenCalledTimes(2);
      expect(get(monitoringCatalog)?.version).toBe('2');
    } finally {
      h.session = before;
    }
  });

  it('retries a failed catalog load on the next call', async () => {
    const before = h.session;
    try {
      h.session = { session: { token: 'c' }, settings: {} };
      h.fetchCatalog.mockRejectedValueOnce(new Error('down'));
      await loadCatalog();
      h.fetchCatalog.mockResolvedValueOnce({ version: '3', modules: [] });
      await loadCatalog();
      expect(h.fetchCatalog).toHaveBeenCalledTimes(2);
      expect(get(monitoringCatalog)?.version).toBe('3');
      expect(h.reportError).not.toHaveBeenCalled();
    } finally {
      h.session = before;
    }
  });

  it('stores the discovery a scan request answers with', async () => {
    h.requestScan.mockResolvedValue(discovery('srv-1', '2026-11-10T10:00:00Z'));

    expect(await requestScan('srv-1')).toBe(true);
    expect(get(monitoringDiscovery)['srv-1']?.scanRequestedAt).toBe('2026-11-10T10:00:00Z');
  });

  it('drops a discovery load that a scan request overtook', async () => {
    let late!: (d: MonitorDiscovery) => void;
    h.fetchDiscovery.mockReturnValueOnce(
      new Promise<MonitorDiscovery>((r) => {
        late = r;
      }),
    );
    h.requestScan.mockResolvedValue(discovery('srv-1', '2026-11-10T10:00:00Z'));
    const load = loadDiscovery('srv-1');
    await requestScan('srv-1');
    late(discovery('srv-1', null)); // the older answer: no scan requested yet
    await load;
    expect(get(monitoringDiscovery)['srv-1']?.scanRequestedAt).toBe('2026-11-10T10:00:00Z');
  });

  it('keeps the newest of two discovery loads of one server', async () => {
    let first!: (d: MonitorDiscovery) => void;
    h.fetchDiscovery.mockReturnValueOnce(
      new Promise<MonitorDiscovery>((r) => {
        first = r;
      }),
    );
    h.fetchDiscovery.mockResolvedValueOnce(discovery('srv-1', '2026-11-10T11:00:00Z'));
    const older = loadDiscovery('srv-1');
    await loadDiscovery('srv-1');
    first(discovery('srv-1', '2026-11-10T09:00:00Z'));
    await older;
    expect(get(monitoringDiscovery)['srv-1']?.scanRequestedAt).toBe('2026-11-10T11:00:00Z');
  });

  it('checks everything now: stores the discovery and reloads the status (R-1920)', async () => {
    h.checkAll.mockResolvedValue(discovery('srv-1', '2026-11-10T10:00:00Z'));
    h.fetchStatus.mockResolvedValue([]);

    expect(await checkAll('srv-1')).toBe(true);
    expect(h.checkAll).toHaveBeenCalledWith(h.session, 'srv-1');
    expect(get(monitoringDiscovery)['srv-1']?.scanRequestedAt).toBe('2026-11-10T10:00:00Z');
    expect(h.fetchStatus).toHaveBeenCalledTimes(1);
    expect(h.showStatus).toHaveBeenCalledWith('monitoring.checkAll.started');

    h.checkAll.mockRejectedValueOnce(new Error('HTTP 502'));
    expect(await checkAll('srv-1')).toBe(false);
    expect(h.reportError).toHaveBeenCalledTimes(1);
  });

  it('keeps the last discovery when a reload fails and skips the no-server key', async () => {
    h.fetchDiscovery.mockResolvedValueOnce(discovery('srv-2', null));
    await loadDiscovery('srv-2');
    h.fetchDiscovery.mockRejectedValueOnce(new Error('down'));
    await loadDiscovery('srv-2');
    await loadDiscovery('__none');

    expect(h.fetchDiscovery).toHaveBeenCalledTimes(2);
    expect(get(monitoringDiscovery)['srv-2']?.serverId).toBe('srv-2');
    expect(h.reportError).not.toHaveBeenCalled();
  });
});

describe('server link of the cross views (arch-monitoring-ui T7)', () => {
  it('opens the server page in the list view of the overview tab', () => {
    setTab('cross');
    setOverviewView('grid');
    setSelectedServer('srv-a');

    openServerPage('srv-b');

    expect(get(monitoring).tab).toBe('overview');
    expect(get(overviewView)).toBe('list');
    expect(get(selectedServerId)).toBe('srv-b');
  });
});

describe('monitoring store: the server list signal (R-1675)', () => {
  // The signal is module state that earlier tests may have left set: a failed load is how it is
  // cleared, so the test starts from there instead of assuming it.
  beforeEach(async () => {
    h.fetchServers.mockReset();
    h.fetchServers.mockRejectedValueOnce(new Error('start state'));
    await loadServers();
  });

  it('is set by a successful load and cleared, with the list, by a failed one', async () => {
    expect(get(monitoringServersLoaded)).toBe(false);
    h.fetchServers.mockResolvedValueOnce([{ id: 's1' }]);
    await loadServers();
    expect(get(monitoringServersLoaded)).toBe(true);
    expect(get(monitoringServers)).toHaveLength(1);

    h.fetchServers.mockRejectedValueOnce(new Error('boom'));
    await loadServers();
    expect(get(monitoringServersLoaded)).toBe(false);
    expect(get(monitoringServers)).toEqual([]);
  });
});

describe('ignoring one service of the services card (R-1520, R-1521)', () => {
  const units = {
    id: 'units',
    serverId: 'srv-1',
    config: { mode: 'auto', ignore: ['cron*'] },
    state: { status: 'ok' },
  } as unknown as MonitorCheck;

  beforeEach(async () => {
    for (const fn of [h.updateCheckConfig, h.reportError, h.fetchStatus]) fn.mockReset();
    h.fetchStatus.mockResolvedValue([units]);
    await loadMonitoring();
  });

  it('masks [, * and ? so the entry matches the name and nothing else', async () => {
    h.updateCheckConfig.mockResolvedValueOnce(units);
    await ignoreService(units, 'app[1]*?.service');
    // The checker and the exceptions read each entry as an fnmatch pattern.
    expect(h.updateCheckConfig).toHaveBeenCalledWith(h.session, 'units', {
      mode: 'auto',
      ignore: ['cron*', 'app[[]1][*][?].service'],
    });
  });

  it('keeps the check as it was and reports a failed PUT', async () => {
    h.updateCheckConfig.mockRejectedValueOnce(new Error('boom'));
    await ignoreService(units, 'a.service');
    expect(get(monitoringChecks)).toEqual([units]);
    expect(h.reportError).toHaveBeenCalledWith('boom');
  });

  it('puts the answer of the PUT in place of the check', async () => {
    const updated = {
      ...units,
      config: { mode: 'auto', ignore: ['a.service', 'cron*'] },
    } as unknown as MonitorCheck;
    h.updateCheckConfig.mockResolvedValueOnce(updated);
    await ignoreService(units, 'a.service');
    expect(get(monitoringChecks)).toEqual([updated]);
    expect(h.reportError).not.toHaveBeenCalled();
  });
});

describe('list readers with a malformed answer (R-2187)', () => {
  // A proxy or an error page answers 200 with something that is no list; `.map` must not see it.
  const page = '<html>502</html>';

  it('turns a non-list status answer into no checks', async () => {
    h.fetchStatus.mockResolvedValue({ detail: page });
    await loadMonitoring();
    expect(get(monitoringChecks)).toEqual([]);
    expect(get(monitoringError)).toBeNull();
  });

  it('turns a non-list findings answer into no findings', async () => {
    h.fetchOpenFindings.mockResolvedValue(page);
    await loadFindings();
    expect(get(monitoringFindings)).toEqual([]);
  });

  it('turns a non-list alert-rule answer into no rules', async () => {
    h.fetchAlerts.mockResolvedValue(page);
    await loadAlerts();
    expect(get(monitoringAlerts)).toEqual([]);
  });

  it('turns a non-list alert-log answer into no entries', async () => {
    h.fetchAlertLog.mockResolvedValue(null);
    await loadAlertLog();
    expect(get(monitoringLog)).toEqual([]);
  });
});

describe('the lists of the tabs through a failed load (R-2075)', () => {
  const expired = () => new IpcError('Session expired, please sign in again', SESSION_EXPIRED);

  it('keeps the alert rules through a failed reload and names the error', async () => {
    h.fetchAlerts.mockResolvedValueOnce([{ id: 'r1' }]);
    await loadAlerts();
    expect(get(monitoringLists).alerts).toEqual({ loaded: true, error: null });
    h.fetchAlerts.mockRejectedValueOnce(new Error('proxy down'));
    await loadAlerts();
    expect(get(monitoringAlerts).map((r) => r.id)).toEqual(['r1']);
    expect(get(monitoringLists).alerts).toEqual({ loaded: true, error: 'proxy down' });
    h.fetchAlerts.mockResolvedValueOnce([]);
    await loadAlerts();
    expect(get(monitoringLists).alerts).toEqual({ loaded: true, error: null });
  });

  it('keeps the log and the templates through a failed reload', async () => {
    h.fetchAlertLog.mockResolvedValueOnce([{ id: 1 }]);
    await loadAlertLog();
    h.fetchAlertLog.mockRejectedValueOnce(new Error('timeout'));
    await loadAlertLog();
    expect(get(monitoringLog)).toHaveLength(1);
    expect(get(monitoringLists).log.error).toBe('timeout');

    h.fetchTemplates.mockResolvedValueOnce([{ id: 't1' }]);
    await loadTemplates();
    h.fetchTemplates.mockRejectedValueOnce(new Error('timeout'));
    await loadTemplates();
    expect(get(monitoringTemplates)).toHaveLength(1);
    expect(get(monitoringLists).templates).toEqual({ loaded: true, error: 'timeout' });
  });

  // The tabs show the error with a retry (R-2075); a toast on top said it twice. The templates
  // keep theirs: the overview loads them for its bulk assignment and has no place for it.
  it('leaves the error of the alert rules and the log to their lists', async () => {
    h.reportError.mockClear();
    h.fetchAlerts.mockRejectedValueOnce(new Error('timeout'));
    await loadAlerts();
    h.fetchAlertLog.mockRejectedValueOnce(new Error('timeout'));
    await loadAlertLog();
    expect(get(monitoringLists).alerts.error).toBe('timeout');
    expect(get(monitoringLists).log.error).toBe('timeout');
    expect(h.reportError).not.toHaveBeenCalled();
    h.fetchTemplates.mockRejectedValueOnce(new Error('timeout'));
    await loadTemplates();
    expect(h.reportError).toHaveBeenCalledTimes(1);
  });

  it('an expired session takes the list along and leaves no error', async () => {
    h.fetchAlerts.mockResolvedValueOnce([{ id: 'r1' }]);
    await loadAlerts();
    h.fetchAlerts.mockRejectedValueOnce(expired());
    await loadAlerts();
    expect(get(monitoringAlerts)).toEqual([]);
    expect(get(monitoringLists).alerts.error).toBeNull();
  });
});
