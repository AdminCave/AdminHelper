// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Infrastructure store: the server inventory behind the server-centric hub.
// Loads servers via the server API, holds the list search + the selected server,
// and drives the create/edit/delete server modal. Server mode only — the page
// that uses it is gated like monitoring/ansible.

import { errMsg, errStatus, isSessionExpired } from '$lib/utils/errors';
import { writable, derived } from 'svelte/store';
import { currentSession } from './session';
import { reportError, showStatus } from './statusBar';
import { serversApi } from '$lib/api/servers';
import { monitoringApi } from '$lib/api/monitoring';
import { tNow } from '$lib/i18n';
import type { Server, ServerInput } from '$lib/api/types';

interface InfraState {
  servers: Server[];
  loading: boolean;
  // The last load failed: the list is the one from before, or none (R-2060).
  error: string | null;
  search: string;
  selectedServerId: string | null;
}

const initial: InfraState = {
  servers: [],
  loading: false,
  error: null,
  search: '',
  selectedServerId: null,
};

const _state = writable<InfraState>(initial);

export const infra = { subscribe: _state.subscribe };
export const infraServers = derived(_state, ($s) => $s.servers);
export const infraLoading = derived(_state, ($s) => $s.loading);
export const infraError = derived(_state, ($s) => $s.error);
export const infraSearch = derived(_state, ($s) => $s.search);
export const infraSelectedId = derived(_state, ($s) => $s.selectedServerId);
export const infraSelectedServer = derived(
  _state,
  ($s) => $s.servers.find((srv) => srv.id === $s.selectedServerId) ?? null,
);

// ── Server editor modal state ────────────────────────────────────────────────
interface ServerEditorState {
  open: boolean;
  target: Server | null;
}
const _editor = writable<ServerEditorState>({ open: false, target: null });
export const serverEditor = { subscribe: _editor.subscribe };

export function openServerEditor(target: Server | null = null): void {
  _editor.set({ open: true, target });
}

export function closeServerEditor(): void {
  _editor.set({ open: false, target: null });
}

// ── List interaction ─────────────────────────────────────────────────────────
export function setInfraSearch(value: string): void {
  _state.update((s) => ({ ...s, search: value }));
}

export function setSelectedServer(id: string | null): void {
  _state.update((s) => ({ ...s, selectedServerId: id }));
}

// ── Data + mutations ─────────────────────────────────────────────────────────
export async function loadServers(): Promise<void> {
  const session = currentSession();
  if (!session) return;
  _state.update((s) => ({ ...s, loading: true }));
  try {
    const result = await serversApi.list(session);
    const servers = Array.isArray(result) ? result : [];
    _state.update((s) => ({
      ...s,
      servers,
      loading: false,
      error: null,
      // Drop a selection that no longer exists after the reload.
      selectedServerId: servers.some((srv) => srv.id === s.selectedServerId)
        ? s.selectedServerId
        : null,
    }));
  } catch (err) {
    // The list from before stays: an empty one would read as a hub without servers. An expired
    // session takes it along and names no error: the login follows (as monitoring, R-1975).
    if (isSessionExpired(err)) {
      _state.update((s) => ({ ...s, servers: [], loading: false, error: null }));
      return;
    }
    _state.update((s) => ({ ...s, loading: false, error: errMsg(err) }));
    reportError(tNow('infra.error.load', { message: errMsg(err) }));
  }
}

export async function saveServer(
  input: ServerInput,
  id: string | null,
  monitoringTemplateId: string | null = null,
): Promise<boolean> {
  const session = currentSession();
  if (!session) return false;
  try {
    if (id) {
      await serversApi.update(session, id, input);
      showStatus(tNow('infra.status.serverUpdated'));
    } else {
      const created = await serversApi.create(session, input);
      showStatus(tNow('infra.status.serverCreated'));
      if (created?.id) {
        _state.update((s) => ({ ...s, selectedServerId: created.id }));
        if (monitoringTemplateId) {
          // Opt-in monitoring template (T15): a failed assign must not fail
          // the just-created server — report it and move on.
          try {
            await monitoringApi.assignTemplate(
              session,
              monitoringTemplateId,
              created.id,
              created.hostname ?? input.hostname,
              created.name ?? input.name,
            );
            showStatus(tNow('infra.status.templateAssigned'));
          } catch (err) {
            if (errStatus(err) === 409) {
              // The create nudge can let the tag-sync materialize a tag-bound
              // assignment before this opt-in call lands — the template IS
              // assigned then, not an error (T45).
              showStatus(tNow('infra.status.templateAssigned'));
            } else {
              reportError(tNow('infra.error.templateAssign', { message: errMsg(err) }));
            }
          }
        }
      }
    }
    await loadServers();
    return true;
  } catch (err) {
    // Every connection and tunnel shows the server's name, so it is unique (R-1210).
    reportError(errStatus(err) === 409 ? tNow('infra.error.nameTaken') : errMsg(err));
    return false;
  }
}

export async function deleteServer(id: string): Promise<boolean> {
  const session = currentSession();
  if (!session) return false;
  try {
    await serversApi.remove(session, id);
    showStatus(tNow('infra.status.serverDeleted'));
    _state.update((s) => ({
      ...s,
      selectedServerId: s.selectedServerId === id ? null : s.selectedServerId,
    }));
    await loadServers();
    return true;
  } catch (err) {
    reportError(errMsg(err));
    return false;
  }
}

export function activateInfra(): void {
  void loadServers();
}
