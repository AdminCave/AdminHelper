// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { AuthSession } from '$lib/bridge/types';
import type {
  AlertRuleInput,
  MonitorCheckInput,
  MonitorExceptionInput,
  MonitoringTemplateInput,
} from '$lib/api/types';

vi.mock('$lib/bridge', () => ({ apiProxy: vi.fn(async () => ({})) }));

import * as bridge from '$lib/bridge';
import { monitoringApi, OBJECT_PAGE, OBJECT_PAGES_MAX } from './monitoring';

const session: AuthSession = {
  serverUrl: 'https://srv',
  username: 'admin',
  isAdmin: true,
};
const proxy = vi.mocked(bridge.apiProxy);

const checkInput: MonitorCheckInput = {
  name: 'ping',
  server_id: 's1',
  check_type: 'ping',
  interval: '5m',
  severity: 'warning',
  consecutive_fails: 2,
  consecutive_oks: 2,
  description: null,
  config: { target: '192.0.2.1' },
};
const alertInput: AlertRuleInput = {
  name: 'webhook',
  channel: 'webhook',
  match_severity: null,
  match_server_id: null,
  cooldown_minutes: 10,
  channel_config: { url: 'https://hook' },
};
const tplInput: MonitoringTemplateInput = {
  name: 'base',
  description: null,
  check_definitions: [],
  alert_definitions: [],
};
const exceptionInput: MonitorExceptionInput = {
  scope_kind: 'object',
  scope_value: 'c1',
  object_kind: 'disk',
  object_pattern: 'sda',
  effect: 'no_rating',
  duration_kind: 'permanent',
  starts_at: null,
  ends_at: null,
  weekdays: [],
  start_time: null,
  duration_minutes: null,
  timezone: 'UTC',
  reason: 'reallocated sectors accepted',
  enabled: true,
  rule_key: null,
  tag: null,
  bound_metric: 'realloc',
  bound_value: 8,
  condition: null,
};

// Each row: [label, invocation, expected method, expected path, expected body]
const cases: [string, () => Promise<unknown>, string, string, string | undefined][] = [
  ['fetchServers', () => monitoringApi.fetchServers(session), 'GET', '/api/servers', undefined],
  [
    'fetchStatus',
    () => monitoringApi.fetchStatus(session),
    'GET',
    '/api/monitoring/status',
    undefined,
  ],
  [
    'fetchAlerts',
    () => monitoringApi.fetchAlerts(session),
    'GET',
    '/api/monitoring/alerts',
    undefined,
  ],
  [
    'fetchAlertLog (default limit)',
    () => monitoringApi.fetchAlertLog(session),
    'GET',
    '/api/monitoring/alerts/log?limit=50',
    undefined,
  ],
  [
    'fetchAlertLog (custom limit)',
    () => monitoringApi.fetchAlertLog(session, 10),
    'GET',
    '/api/monitoring/alerts/log?limit=10',
    undefined,
  ],
  [
    'fetchMetrics (default period)',
    () => monitoringApi.fetchMetrics(session, 'c1'),
    'GET',
    '/api/monitoring/checks/c1/metrics?period=1h',
    undefined,
  ],
  [
    'fetchStatusSummary',
    () => monitoringApi.fetchStatusSummary(session),
    'GET',
    '/api/monitoring/status/summary',
    undefined,
  ],
  // Ids with a slash and a space: one path segment each, the query value encoded too.
  [
    'fetchServerCosts',
    () => monitoringApi.fetchServerCosts(session, 's 1/x'),
    'GET',
    '/api/monitoring/status/server/s%201%2Fx/costs',
    undefined,
  ],
  [
    'fetchServerServices',
    () => monitoringApi.fetchServerServices(session, 's 1/x'),
    'GET',
    '/api/monitoring/status/server/s%201%2Fx/services',
    undefined,
  ],
  [
    'setServiceLogLines off',
    () => monitoringApi.setServiceLogLines(session, 's 1/x', false),
    'PUT',
    '/api/monitoring/status/server/s%201%2Fx/services/options',
    JSON.stringify({ log_lines: false }),
  ],
  [
    'setServiceLogLines on',
    () => monitoringApi.setServiceLogLines(session, 's 1/x', true),
    'PUT',
    '/api/monitoring/status/server/s%201%2Fx/services/options',
    JSON.stringify({ log_lines: true }),
  ],
  [
    'fetchCatalog',
    () => monitoringApi.fetchCatalog(session),
    'GET',
    '/api/monitoring/catalog',
    undefined,
  ],
  [
    'fetchDiscovery',
    () => monitoringApi.fetchDiscovery(session, 's 1/x'),
    'GET',
    '/api/monitoring/discovery/s%201%2Fx',
    undefined,
  ],
  [
    'requestScan',
    () => monitoringApi.requestScan(session, 's 1/x'),
    'POST',
    '/api/monitoring/discovery/s%201%2Fx/scan',
    undefined,
  ],
  [
    'checkAll',
    () => monitoringApi.checkAll(session, 's 1/x'),
    'POST',
    '/api/monitoring/discovery/s%201%2Fx/check-all',
    undefined,
  ],
  [
    'fetchOpenFindings',
    () => monitoringApi.fetchOpenFindings(session),
    'GET',
    '/api/monitoring/findings?status=open',
    undefined,
  ],
  [
    'adoptFinding',
    () => monitoringApi.adoptFinding(session, 'f 1/x'),
    'POST',
    '/api/monitoring/findings/f%201%2Fx/adopt',
    undefined,
  ],
  [
    'adoptAllFindings',
    () => monitoringApi.adoptAllFindings(session, 's 1&x'),
    'POST',
    '/api/monitoring/findings/adopt-all?server_id=s%201%26x',
    undefined,
  ],
  [
    'dismissFinding',
    () => monitoringApi.dismissFinding(session, 'f 1/x'),
    'POST',
    '/api/monitoring/findings/f%201%2Fx/dismiss',
    undefined,
  ],
  [
    'createCheck',
    () => monitoringApi.createCheck(session, checkInput),
    'POST',
    '/api/monitoring/checks',
    JSON.stringify(checkInput),
  ],
  [
    'updateCheck',
    () => monitoringApi.updateCheck(session, 'c1', checkInput),
    'PUT',
    '/api/monitoring/checks/c1',
    JSON.stringify(checkInput),
  ],
  [
    'removeCheck',
    () => monitoringApi.removeCheck(session, 'c1'),
    'DELETE',
    '/api/monitoring/checks/c1',
    undefined,
  ],
  [
    'toggleCheck',
    () => monitoringApi.toggleCheck(session, 'c1'),
    'POST',
    '/api/monitoring/checks/c1/toggle',
    undefined,
  ],
  [
    'runCheck',
    () => monitoringApi.runCheck(session, 'c1'),
    'POST',
    '/api/monitoring/checks/c1/run',
    undefined,
  ],
  [
    'resetCheck',
    () => monitoringApi.resetCheck(session, 'c1'),
    'POST',
    '/api/monitoring/checks/c1/reset',
    undefined,
  ],
  [
    'rebaseline',
    () => monitoringApi.rebaseline(session, 'c/1'),
    'POST',
    '/api/monitoring/checks/c%2F1/rebaseline',
    undefined,
  ],
  [
    'createAlert',
    () => monitoringApi.createAlert(session, alertInput),
    'POST',
    '/api/monitoring/alerts',
    JSON.stringify(alertInput),
  ],
  [
    'updateAlert',
    () => monitoringApi.updateAlert(session, 'a1', alertInput),
    'PUT',
    '/api/monitoring/alerts/a1',
    JSON.stringify(alertInput),
  ],
  [
    'removeAlert',
    () => monitoringApi.removeAlert(session, 'a1'),
    'DELETE',
    '/api/monitoring/alerts/a1',
    undefined,
  ],
  [
    'toggleAlert',
    () => monitoringApi.toggleAlert(session, 'a1'),
    'POST',
    '/api/monitoring/alerts/a1/toggle',
    undefined,
  ],
  [
    'fetchTemplates',
    () => monitoringApi.fetchTemplates(session),
    'GET',
    '/api/monitoring/templates',
    undefined,
  ],
  [
    'createTemplate',
    () => monitoringApi.createTemplate(session, tplInput),
    'POST',
    '/api/monitoring/templates',
    JSON.stringify(tplInput),
  ],
  [
    'updateTemplate',
    () => monitoringApi.updateTemplate(session, 't1', tplInput),
    'PUT',
    '/api/monitoring/templates/t1',
    JSON.stringify(tplInput),
  ],
  [
    'removeTemplate',
    () => monitoringApi.removeTemplate(session, 't1'),
    'DELETE',
    '/api/monitoring/templates/t1',
    undefined,
  ],
  [
    'fetchAssignments',
    () => monitoringApi.fetchAssignments(session, 's1'),
    'GET',
    '/api/monitoring/templates/assignments/s1',
    undefined,
  ],
  [
    'unassignTemplate',
    () => monitoringApi.unassignTemplate(session, 't1', 's1'),
    'DELETE',
    '/api/monitoring/templates/t1/assign/s1',
    undefined,
  ],
  [
    'restoreTemplateChecks',
    () => monitoringApi.restoreTemplateChecks(session, 't1', 's/1'),
    'POST',
    // Server id with a slash: encoded, so it stays one path segment.
    '/api/monitoring/templates/t1/assign/s%2F1/restore',
    undefined,
  ],
  [
    'fetchTemplateSuggestions',
    () => monitoringApi.fetchTemplateSuggestions(session, 's/1'),
    'GET',
    '/api/monitoring/templates/suggestions/s%2F1',
    undefined,
  ],
  [
    'dismissTemplateSuggestion',
    () => monitoringApi.dismissTemplateSuggestion(session, 's/1', 'docker-host'),
    'POST',
    '/api/monitoring/templates/suggestions/s%2F1/dismiss',
    JSON.stringify({ slug: 'docker-host' }),
  ],
  [
    'fetchBuiltinUpdate',
    () => monitoringApi.fetchBuiltinUpdate(session, 't1'),
    'GET',
    '/api/monitoring/templates/t1/builtin-update',
    undefined,
  ],
  [
    'applyBuiltinUpdate',
    () => monitoringApi.applyBuiltinUpdate(session, 't1'),
    'POST',
    '/api/monitoring/templates/t1/builtin-update',
    undefined,
  ],
  [
    'assignTemplateTag',
    () => monitoringApi.assignTemplateTag(session, 't1', 'web srv'),
    'POST',
    '/api/monitoring/templates/t1/assign-tag',
    // Tag with a space: body stays raw JSON, only the path is encoded (see DELETE).
    JSON.stringify({ tag: 'web srv' }),
  ],
  [
    'unassignTemplateTag',
    () => monitoringApi.unassignTemplateTag(session, 't1', 'web srv'),
    'DELETE',
    '/api/monitoring/templates/t1/assign-tag/web%20srv',
    undefined,
  ],
  [
    'fetchObjectHistory',
    // A mount's key is its path: every reserved character goes into the query encoded.
    () => monitoringApi.fetchObjectHistory(session, 'c/1', '/mnt/a b&c=d#e', 7),
    'GET',
    '/api/monitoring/objects/history?check_id=c%2F1&key=%2Fmnt%2Fa%20b%26c%3Dd%23e&days=7',
    undefined,
  ],
  [
    'fetchObjectHistory default days',
    () => monitoringApi.fetchObjectHistory(session, 'c1', 'cpu'),
    'GET',
    '/api/monitoring/objects/history?check_id=c1&key=cpu&days=30',
    undefined,
  ],
  [
    'fetchCheckRules',
    () => monitoringApi.fetchCheckRules(session, 'c/1'),
    'GET',
    '/api/monitoring/checks/c%2F1/rules',
    undefined,
  ],
  [
    'fetchExceptions',
    () => monitoringApi.fetchExceptions(session),
    'GET',
    '/api/monitoring/exceptions',
    undefined,
  ],
  [
    'fetchExceptions with ended',
    () => monitoringApi.fetchExceptions(session, true),
    'GET',
    '/api/monitoring/exceptions?include_ended=true',
    undefined,
  ],
  [
    'createException',
    () => monitoringApi.createException(session, exceptionInput),
    'POST',
    '/api/monitoring/exceptions',
    JSON.stringify(exceptionInput),
  ],
  [
    'updateException',
    () => monitoringApi.updateException(session, 'e/1', exceptionInput),
    'PUT',
    '/api/monitoring/exceptions/e%2F1',
    JSON.stringify(exceptionInput),
  ],
  [
    'endException',
    () => monitoringApi.endException(session, 'e/1'),
    'DELETE',
    '/api/monitoring/exceptions/e%2F1',
    undefined,
  ],
  [
    'reviewException',
    () => monitoringApi.reviewException(session, 'e/1'),
    'POST',
    '/api/monitoring/exceptions/e%2F1/review',
    undefined,
  ],
];

describe('monitoringApi', () => {
  beforeEach(() => proxy.mockClear());

  it.each(cases)('%s', async (_label, invoke, method, path, body) => {
    await invoke();
    expect(proxy).toHaveBeenCalledWith(method, path, body);
  });

  describe('fetchObjects', () => {
    const page = (n: number, offset = 0) =>
      Array.from({ length: n }, (_, i) => ({ key: `k${offset + i}` }));
    const path = (offset: number) =>
      `/api/monitoring/objects?server_id=s%2F1&limit=${OBJECT_PAGE}&offset=${offset}`;

    it('stops at the first short page and joins the pages in order', async () => {
      proxy.mockResolvedValueOnce(page(OBJECT_PAGE)).mockResolvedValueOnce(page(3, OBJECT_PAGE));
      const objects = await monitoringApi.fetchObjects(session, 's/1');
      expect(proxy.mock.calls).toEqual([
        ['GET', path(0), undefined],
        ['GET', path(OBJECT_PAGE), undefined],
      ]);
      expect(objects.map((o) => o.key)).toEqual(page(OBJECT_PAGE + 3).map((o) => o.key));
    });

    it('an empty first page is one request', async () => {
      proxy.mockResolvedValueOnce([]);
      expect(await monitoringApi.fetchObjects(session, 's/1')).toEqual([]);
      expect(proxy.mock.calls).toEqual([['GET', path(0), undefined]]);
    });

    it('a full last page asks for the next one', async () => {
      proxy.mockResolvedValueOnce(page(OBJECT_PAGE)).mockResolvedValueOnce([]);
      expect(await monitoringApi.fetchObjects(session, 's/1')).toHaveLength(OBJECT_PAGE);
      expect(proxy).toHaveBeenCalledTimes(2);
    });

    it('reads at most OBJECT_PAGES_MAX pages', async () => {
      proxy.mockImplementation(async () => page(OBJECT_PAGE));
      try {
        const objects = await monitoringApi.fetchObjects(session, 's/1');
        expect(proxy).toHaveBeenCalledTimes(OBJECT_PAGES_MAX);
        expect(proxy.mock.calls.at(-1)).toEqual([
          'GET',
          path((OBJECT_PAGES_MAX - 1) * OBJECT_PAGE),
          undefined,
        ]);
        expect(objects).toHaveLength(OBJECT_PAGES_MAX * OBJECT_PAGE);
      } finally {
        proxy.mockImplementation(async () => ({}));
      }
    });

    it("without a server it reads every server's objects", async () => {
      proxy.mockResolvedValueOnce(page(2));
      expect(await monitoringApi.fetchObjects(session)).toHaveLength(2);
      expect(proxy.mock.calls).toEqual([
        ['GET', `/api/monitoring/objects?limit=${OBJECT_PAGE}&offset=0`, undefined],
      ]);
    });

    it('a failing page fails the load', async () => {
      proxy.mockResolvedValueOnce(page(OBJECT_PAGE)).mockRejectedValueOnce(new Error('HTTP 502'));
      await expect(monitoringApi.fetchObjects(session, 's/1')).rejects.toThrow('HTTP 502');
    });
  });

  it('assignTemplate → POST with snake_case body', async () => {
    await monitoringApi.assignTemplate(session, 't1', 's1', 'web.lan', 'web');
    expect(proxy).toHaveBeenCalledWith(
      'POST',
      '/api/monitoring/templates/t1/assign',
      JSON.stringify({ server_id: 's1', hostname: 'web.lan', server_name: 'web' }),
    );
  });
});
