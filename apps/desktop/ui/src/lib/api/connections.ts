// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Connections API: server-side CRUD via api_proxy, for server-mode. Desktop-only
// — the web panel has no connections API (the server accepts the camelCase
// Connection shape directly). In server mode connections are owned by the
// server; the local-file path (connections.json) is used only in local/sync
// mode — see the connections store for the mode split.
//
// Export/import are intentionally omitted: they return a file download / take a
// bulk payload, which the JSON-only api_proxy does not carry, and the desktop
// already syncs the full list from the server.

import { apiRequest } from '$lib/api/request';
import type {
  AuthSession,
  ConnectionSession,
  Connection as LauncherConnection,
} from '$lib/bridge/types';
import type { Connection } from '$lib/api/types';

export const connectionsApi = {
  /** The connections of a server. A server from before the parameter answers with all of them. */
  listOfServer(session: AuthSession, serverId: string): Promise<Connection[]> {
    return apiRequest<Connection[]>(
      session,
      'GET',
      `/api/connections?server_id=${encodeURIComponent(serverId)}`,
    );
  },
  create(session: AuthSession, data: Partial<Connection>): Promise<Connection> {
    return apiRequest<Connection>(session, 'POST', '/api/connections', data);
  },
  update(session: AuthSession, id: string, data: Partial<Connection>): Promise<Connection> {
    return apiRequest<Connection>(
      session,
      'PUT',
      `/api/connections/${encodeURIComponent(id)}`,
      data,
    );
  },
  // Bumps lastUsed server-side, begins a session of this device and echoes the connection back
  // with the session's id. Returns the launcher-shaped Connection because the caller
  // (connectFlow) patches it straight into the launcher store, not the server-API view.
  touch(
    session: AuthSession,
    id: string,
    device?: string,
  ): Promise<LauncherConnection & { sessionId?: string }> {
    return apiRequest<LauncherConnection & { sessionId?: string }>(
      session,
      'POST',
      `/api/connections/${encodeURIComponent(id)}/touch`,
      device ? { device } : undefined,
    );
  },
  endSession(session: AuthSession, id: string, sessionId: string): Promise<ConnectionSession> {
    return apiRequest<ConnectionSession>(
      session,
      'POST',
      `/api/connections/${encodeURIComponent(id)}/sessions/${encodeURIComponent(sessionId)}/end`,
    );
  },
  sessions(session: AuthSession, id: string, limit: number): Promise<ConnectionSession[]> {
    return apiRequest<ConnectionSession[]>(
      session,
      'GET',
      `/api/connections/${encodeURIComponent(id)}/sessions?limit=${limit}`,
    );
  },
  remove(session: AuthSession, id: string): Promise<void> {
    return apiRequest<void>(session, 'DELETE', `/api/connections/${encodeURIComponent(id)}`);
  },
};
