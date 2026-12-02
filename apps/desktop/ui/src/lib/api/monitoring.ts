// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Monitoring API: typed wrappers around api_proxy for the monitoring endpoints
// (proxied by the AdminHelper server to the monitoring service). Covers the full
// surface — checks, alerts, templates and their assignments — so the desktop can
// manage monitoring, not just view it. Desktop-only — the web panel has no monitoring API.

import { apiRequest } from '$lib/api/request';
import type { AuthSession } from '$lib/bridge/types';
import type {
  AlertLogEntry,
  AlertRule,
  AlertRuleInput,
  MonitorCheck,
  MonitorCheckConfig,
  MonitorCheckInput,
  MonitoringBuiltinUpdate,
  MonitoringMetricsResponse,
  MonitoringTemplateFull,
  MonitoringTemplateInput,
  MonitoringTemplateTagAssignment,
  MaintenanceWindow,
  MaintenanceInput,
  MonitorAdoptAllResult,
  MonitorAdoptResult,
  MonitorCatalog,
  MonitorCheckRules,
  MonitorDiscovery,
  MonitorException,
  MonitorExceptionInput,
  MonitorFinding,
  MonitorObject,
  MonitorObjectHistoryEvent,
  MonitoringStatusSummary,
  MonitorServerCosts,
  MonitorServiceInventory,
  Server,
  ServerCompare,
  ServerHistory,
  TemplateAssignment,
  TemplateSuggestion,
} from '$lib/api/types';

// GET /objects answers at most 1000 per page; ten pages bound the load of one server.
export const OBJECT_PAGE = 1000;
export const OBJECT_PAGES_MAX = 10;

export const monitoringApi = {
  // ── Reads ────────────────────────────────────────────────────────────────
  fetchServers(session: AuthSession): Promise<Server[]> {
    return apiRequest<Server[]>(session, 'GET', '/api/servers');
  },
  fetchStatus(session: AuthSession): Promise<MonitorCheck[]> {
    return apiRequest<MonitorCheck[]>(session, 'GET', '/api/monitoring/status');
  },
  fetchAlerts(session: AuthSession): Promise<AlertRule[]> {
    return apiRequest<AlertRule[]>(session, 'GET', '/api/monitoring/alerts');
  },
  fetchAlertLog(session: AuthSession, limit = 50): Promise<AlertLogEntry[]> {
    return apiRequest<AlertLogEntry[]>(session, 'GET', `/api/monitoring/alerts/log?limit=${limit}`);
  },
  fetchMetrics(
    session: AuthSession,
    checkId: string,
    period = '1h',
  ): Promise<MonitoringMetricsResponse> {
    return apiRequest<MonitoringMetricsResponse>(
      session,
      'GET',
      `/api/monitoring/checks/${encodeURIComponent(checkId)}/metrics?period=${period}`,
    );
  },

  /** The objects of a server, or of every server without one, worst first: page by page until
   *  one comes back short, at most OBJECT_PAGES_MAX pages. */
  async fetchObjects(session: AuthSession, serverId?: string): Promise<MonitorObject[]> {
    const objects: MonitorObject[] = [];
    const server = serverId === undefined ? '' : `server_id=${encodeURIComponent(serverId)}&`;
    for (let page = 0; page < OBJECT_PAGES_MAX; page++) {
      const batch = await apiRequest<MonitorObject[]>(
        session,
        'GET',
        `/api/monitoring/objects?${server}limit=${OBJECT_PAGE}&offset=${page * OBJECT_PAGE}`,
      );
      objects.push(...batch);
      if (batch.length < OBJECT_PAGE) break;
    }
    return objects;
  },
  fetchObjectHistory(
    session: AuthSession,
    checkId: string,
    key: string,
    days = 30,
  ): Promise<MonitorObjectHistoryEvent[]> {
    return apiRequest<MonitorObjectHistoryEvent[]>(
      session,
      'GET',
      `/api/monitoring/objects/history?check_id=${encodeURIComponent(checkId)}` +
        `&key=${encodeURIComponent(key)}&days=${days}`,
    );
  },
  fetchCheckRules(session: AuthSession, checkId: string): Promise<MonitorCheckRules> {
    return apiRequest<MonitorCheckRules>(
      session,
      'GET',
      `/api/monitoring/checks/${encodeURIComponent(checkId)}/rules`,
    );
  },

  fetchServerCompare(session: AuthSession, metric: string, period: string): Promise<ServerCompare> {
    return apiRequest<ServerCompare>(
      session,
      'GET',
      `/api/monitoring/status/compare?metric=${encodeURIComponent(metric)}&period=${encodeURIComponent(period)}`,
    );
  },

  fetchServerHistory(
    session: AuthSession,
    serverId: string,
    period: string,
  ): Promise<ServerHistory> {
    return apiRequest<ServerHistory>(
      session,
      'GET',
      `/api/monitoring/status/server/${encodeURIComponent(serverId)}/history?period=${period}&previous=true`,
    );
  },

  fetchStatusSummary(session: AuthSession): Promise<MonitoringStatusSummary> {
    return apiRequest<MonitoringStatusSummary>(session, 'GET', '/api/monitoring/status/summary');
  },
  fetchServerCosts(session: AuthSession, serverId: string): Promise<MonitorServerCosts> {
    return apiRequest<MonitorServerCosts>(
      session,
      'GET',
      `/api/monitoring/status/server/${encodeURIComponent(serverId)}/costs`,
    );
  },
  // 404 for a server whose agent the monitoring service does not know.
  fetchServerServices(session: AuthSession, serverId: string): Promise<MonitorServiceInventory> {
    return apiRequest<MonitorServiceInventory>(
      session,
      'GET',
      `/api/monitoring/status/server/${encodeURIComponent(serverId)}/services`,
    );
  },
  // Off deletes the stored error lines; the answer is the inventory as fetchServerServices.
  setServiceLogLines(
    session: AuthSession,
    serverId: string,
    logLines: boolean,
  ): Promise<MonitorServiceInventory> {
    return apiRequest<MonitorServiceInventory>(
      session,
      'PUT',
      `/api/monitoring/status/server/${encodeURIComponent(serverId)}/services/options`,
      { log_lines: logLines },
    );
  },

  // ── Modules: catalog, discovery, findings ──────────────────────────────────
  fetchCatalog(session: AuthSession): Promise<MonitorCatalog> {
    return apiRequest<MonitorCatalog>(session, 'GET', '/api/monitoring/catalog');
  },
  fetchDiscovery(session: AuthSession, serverId: string): Promise<MonitorDiscovery> {
    return apiRequest<MonitorDiscovery>(
      session,
      'GET',
      `/api/monitoring/discovery/${encodeURIComponent(serverId)}`,
    );
  },
  // The agent's next plan asks for a scan; pressing it again while pending changes nothing.
  requestScan(session: AuthSession, serverId: string): Promise<MonitorDiscovery> {
    return apiRequest<MonitorDiscovery>(
      session,
      'POST',
      `/api/monitoring/discovery/${encodeURIComponent(serverId)}/scan`,
    );
  },
  // Scan now, and every central check runs at once; the agent runs every probe with its next
  // report (R-1920). Pressing it again shortly after changes nothing.
  checkAll(session: AuthSession, serverId: string): Promise<MonitorDiscovery> {
    return apiRequest<MonitorDiscovery>(
      session,
      'POST',
      `/api/monitoring/discovery/${encodeURIComponent(serverId)}/check-all`,
    );
  },
  // Without a limit the service answers every open finding.
  fetchOpenFindings(session: AuthSession): Promise<MonitorFinding[]> {
    return apiRequest<MonitorFinding[]>(session, 'GET', '/api/monitoring/findings?status=open');
  },
  adoptFinding(session: AuthSession, findingId: string): Promise<MonitorAdoptResult> {
    return apiRequest<MonitorAdoptResult>(
      session,
      'POST',
      `/api/monitoring/findings/${encodeURIComponent(findingId)}/adopt`,
    );
  },
  adoptAllFindings(session: AuthSession, serverId: string): Promise<MonitorAdoptAllResult> {
    return apiRequest<MonitorAdoptAllResult>(
      session,
      'POST',
      `/api/monitoring/findings/adopt-all?server_id=${encodeURIComponent(serverId)}`,
    );
  },
  dismissFinding(session: AuthSession, findingId: string): Promise<MonitorFinding> {
    return apiRequest<MonitorFinding>(
      session,
      'POST',
      `/api/monitoring/findings/${encodeURIComponent(findingId)}/dismiss`,
    );
  },

  // ── Checks ─────────────────────────────────────────────────────────────────
  createCheck(session: AuthSession, data: MonitorCheckInput): Promise<MonitorCheck> {
    return apiRequest<MonitorCheck>(session, 'POST', '/api/monitoring/checks', data);
  },
  updateCheck(session: AuthSession, id: string, data: MonitorCheckInput): Promise<MonitorCheck> {
    return apiRequest<MonitorCheck>(
      session,
      'PUT',
      `/api/monitoring/checks/${encodeURIComponent(id)}`,
      data,
    );
  },
  // The update route leaves every field it is not sent as it is.
  updateCheckConfig(
    session: AuthSession,
    id: string,
    config: MonitorCheckConfig,
  ): Promise<MonitorCheck> {
    return apiRequest<MonitorCheck>(
      session,
      'PUT',
      `/api/monitoring/checks/${encodeURIComponent(id)}`,
      { config },
    );
  },
  removeCheck(session: AuthSession, id: string): Promise<void> {
    return apiRequest<void>(session, 'DELETE', `/api/monitoring/checks/${encodeURIComponent(id)}`);
  },
  toggleCheck(session: AuthSession, checkId: string): Promise<void> {
    return apiRequest<void>(
      session,
      'POST',
      `/api/monitoring/checks/${encodeURIComponent(checkId)}/toggle`,
    );
  },
  runCheck(session: AuthSession, checkId: string): Promise<void> {
    return apiRequest<void>(
      session,
      'POST',
      `/api/monitoring/checks/${encodeURIComponent(checkId)}/run`,
    );
  },
  // Drops the user's changes to a template check; the server answers with the check
  // as it is now, with the template's values.
  resetCheck(session: AuthSession, checkId: string): Promise<MonitorCheck> {
    return apiRequest<MonitorCheck>(
      session,
      'POST',
      `/api/monitoring/checks/${encodeURIComponent(checkId)}/reset`,
    );
  },
  // Forgets the learned answer of a central dns check (R-1224): its next complete
  // answer becomes the new baseline. The server answers with the check.
  rebaseline(session: AuthSession, checkId: string): Promise<MonitorCheck> {
    return apiRequest<MonitorCheck>(
      session,
      'POST',
      `/api/monitoring/checks/${encodeURIComponent(checkId)}/rebaseline`,
    );
  },

  // ── Alerts ───────────────────────────────────────────────────────────────
  createAlert(session: AuthSession, data: AlertRuleInput): Promise<AlertRule> {
    return apiRequest<AlertRule>(session, 'POST', '/api/monitoring/alerts', data);
  },
  updateAlert(session: AuthSession, id: string, data: AlertRuleInput): Promise<AlertRule> {
    return apiRequest<AlertRule>(
      session,
      'PUT',
      `/api/monitoring/alerts/${encodeURIComponent(id)}`,
      data,
    );
  },
  removeAlert(session: AuthSession, id: string): Promise<void> {
    return apiRequest<void>(session, 'DELETE', `/api/monitoring/alerts/${encodeURIComponent(id)}`);
  },
  toggleAlert(session: AuthSession, ruleId: string): Promise<void> {
    return apiRequest<void>(
      session,
      'POST',
      `/api/monitoring/alerts/${encodeURIComponent(ruleId)}/toggle`,
    );
  },

  // ── Templates + assignments ────────────────────────────────────────────────
  fetchTemplates(session: AuthSession): Promise<MonitoringTemplateFull[]> {
    return apiRequest<MonitoringTemplateFull[]>(session, 'GET', '/api/monitoring/templates');
  },
  createTemplate(
    session: AuthSession,
    data: MonitoringTemplateInput,
  ): Promise<MonitoringTemplateFull> {
    return apiRequest<MonitoringTemplateFull>(session, 'POST', '/api/monitoring/templates', data);
  },
  updateTemplate(
    session: AuthSession,
    id: string,
    data: MonitoringTemplateInput,
  ): Promise<MonitoringTemplateFull> {
    return apiRequest<MonitoringTemplateFull>(
      session,
      'PUT',
      `/api/monitoring/templates/${encodeURIComponent(id)}`,
      data,
    );
  },
  removeTemplate(session: AuthSession, id: string): Promise<void> {
    return apiRequest<void>(
      session,
      'DELETE',
      `/api/monitoring/templates/${encodeURIComponent(id)}`,
    );
  },
  fetchAssignments(session: AuthSession, serverId: string): Promise<TemplateAssignment[]> {
    return apiRequest<TemplateAssignment[]>(
      session,
      'GET',
      `/api/monitoring/templates/assignments/${encodeURIComponent(serverId)}`,
    );
  },
  assignTemplate(
    session: AuthSession,
    templateId: string,
    serverId: string,
    hostname: string,
    serverName: string,
  ): Promise<unknown> {
    return apiRequest<unknown>(
      session,
      'POST',
      `/api/monitoring/templates/${encodeURIComponent(templateId)}/assign`,
      {
        server_id: serverId,
        hostname,
        server_name: serverName,
      },
    );
  },
  unassignTemplate(session: AuthSession, templateId: string, serverId: string): Promise<void> {
    return apiRequest<void>(
      session,
      'DELETE',
      `/api/monitoring/templates/${encodeURIComponent(templateId)}/assign/${encodeURIComponent(serverId)}`,
    );
  },
  // Creates the template checks deleted on this server again (removedChecks).
  restoreTemplateChecks(
    session: AuthSession,
    templateId: string,
    serverId: string,
  ): Promise<{ restored: number }> {
    return apiRequest<{ restored: number }>(
      session,
      'POST',
      `/api/monitoring/templates/${encodeURIComponent(templateId)}/assign/${encodeURIComponent(serverId)}/restore`,
    );
  },
  fetchTemplateSuggestions(session: AuthSession, serverId: string): Promise<TemplateSuggestion[]> {
    return apiRequest<TemplateSuggestion[]>(
      session,
      'GET',
      `/api/monitoring/templates/suggestions/${encodeURIComponent(serverId)}`,
    );
  },
  // Remembered per server and template; no undo yet, the template can still be
  // assigned by hand.
  dismissTemplateSuggestion(session: AuthSession, serverId: string, slug: string): Promise<void> {
    return apiRequest<void>(
      session,
      'POST',
      `/api/monitoring/templates/suggestions/${encodeURIComponent(serverId)}/dismiss`,
      { slug },
    );
  },
  fetchBuiltinUpdate(session: AuthSession, templateId: string): Promise<MonitoringBuiltinUpdate> {
    return apiRequest<MonitoringBuiltinUpdate>(
      session,
      'GET',
      `/api/monitoring/templates/${encodeURIComponent(templateId)}/builtin-update`,
    );
  },
  // Takes the shipped version of a standard template; the fields a user changed
  // on single checks stay. 409 when there is no newer version.
  applyBuiltinUpdate(session: AuthSession, templateId: string): Promise<MonitoringTemplateFull> {
    return apiRequest<MonitoringTemplateFull>(
      session,
      'POST',
      `/api/monitoring/templates/${encodeURIComponent(templateId)}/builtin-update`,
    );
  },
  assignTemplateTag(
    session: AuthSession,
    templateId: string,
    tag: string,
  ): Promise<MonitoringTemplateTagAssignment> {
    return apiRequest<MonitoringTemplateTagAssignment>(
      session,
      'POST',
      `/api/monitoring/templates/${encodeURIComponent(templateId)}/assign-tag`,
      { tag },
    );
  },
  unassignTemplateTag(session: AuthSession, templateId: string, tag: string): Promise<void> {
    return apiRequest<void>(
      session,
      'DELETE',
      `/api/monitoring/templates/${encodeURIComponent(templateId)}/assign-tag/${encodeURIComponent(tag)}`,
    );
  },

  // ── Maintenance windows ────────────────────────────────────────────────────
  fetchMaintenance(session: AuthSession): Promise<MaintenanceWindow[]> {
    return apiRequest<MaintenanceWindow[]>(session, 'GET', '/api/monitoring/maintenance');
  },
  createMaintenance(session: AuthSession, data: MaintenanceInput): Promise<MaintenanceWindow> {
    return apiRequest<MaintenanceWindow>(session, 'POST', '/api/monitoring/maintenance', data);
  },
  updateMaintenance(
    session: AuthSession,
    id: string,
    data: MaintenanceInput,
  ): Promise<MaintenanceWindow> {
    return apiRequest<MaintenanceWindow>(
      session,
      'PUT',
      `/api/monitoring/maintenance/${encodeURIComponent(id)}`,
      data,
    );
  },
  removeMaintenance(session: AuthSession, id: string): Promise<void> {
    return apiRequest<void>(
      session,
      'DELETE',
      `/api/monitoring/maintenance/${encodeURIComponent(id)}`,
    );
  },

  // ── Exceptions (R-1885, R-1826) ────────────────────────────────────────────
  /** Open exceptions; ended ones too with `includeEnded`. */
  fetchExceptions(session: AuthSession, includeEnded = false): Promise<MonitorException[]> {
    return apiRequest<MonitorException[]>(
      session,
      'GET',
      `/api/monitoring/exceptions${includeEnded ? '?include_ended=true' : ''}`,
    );
  },
  createException(session: AuthSession, data: MonitorExceptionInput): Promise<MonitorException> {
    return apiRequest<MonitorException>(session, 'POST', '/api/monitoring/exceptions', data);
  },
  /** Full update; a bound exception keeps its bound value. */
  updateException(
    session: AuthSession,
    id: string,
    data: MonitorExceptionInput,
  ): Promise<MonitorException> {
    return apiRequest<MonitorException>(
      session,
      'PUT',
      `/api/monitoring/exceptions/${encodeURIComponent(id)}`,
      data,
    );
  },
  /** Ends it for good; it stays readable with includeEnded. */
  endException(session: AuthSession, id: string): Promise<void> {
    return apiRequest<void>(
      session,
      'DELETE',
      `/api/monitoring/exceptions/${encodeURIComponent(id)}`,
    );
  },
  /** Marks it reviewed: not up for review for 90 days. */
  reviewException(session: AuthSession, id: string): Promise<MonitorException> {
    return apiRequest<MonitorException>(
      session,
      'POST',
      `/api/monitoring/exceptions/${encodeURIComponent(id)}/review`,
    );
  },
};
