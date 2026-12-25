// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The objects of the selected server for the new server page (R-1560). While the page is active
// they reload with every status load of the overview (its 30 s refresh included) and with every
// change of the selected server. The choices of the page (the order of the server list and of
// the groups) hold for the session: memory only, never stored.

import { get, writable } from 'svelte/store';
import { monitoringApi } from '$lib/api/monitoring';
import type { MonitorObject } from '$lib/api/types';
import { objectsCapped, uniqueObjects, type ObjectOrder } from '$lib/models/monitorObjects';
import { errMsg, isSessionExpired } from '$lib/utils/errors';
import { NO_SERVER, reloadFleet } from './monitorFleet';
import { monitoring, selectedServerId } from './monitoring';
import { currentSession } from './session';

export interface MonitorObjectsState {
  /** The server the objects belong to, or NO_SERVER for the checks without one: objects of
   *  another server never show. */
  serverId: string | null;
  objects: MonitorObject[];
  loading: boolean;
  /** True once a load of `serverId` came back, with objects or an error. */
  loaded: boolean;
  /** The read hit the page cap, so objects may be missing from the list. */
  truncated: boolean;
  /** Survives a reload of the same server until one succeeds, like the overview's error;
   *  the objects of the last successful load stay with it. */
  error: string | null;
}

const initial: MonitorObjectsState = {
  serverId: null,
  objects: [],
  loading: false,
  loaded: false,
  truncated: false,
  error: null,
};

const _state = writable<MonitorObjectsState>(initial);
export const monitorObjects = { subscribe: _state.subscribe };

// Generation token: an answer that comes back after a newer load started, or after the page
// left, is dropped.
let gen = 0;
let unsubscribe: (() => void) | null = null;

async function load(serverId: string | null): Promise<void> {
  const g = ++gen;
  if (!serverId) {
    _state.set({ ...initial, serverId });
    return;
  }
  const session = currentSession();
  if (!session) {
    _state.update((s) => (s.loading ? { ...s, loading: false } : s));
    return;
  }
  _state.update((s) =>
    s.serverId === serverId ? { ...s, loading: true } : { ...initial, serverId, loading: true },
  );
  try {
    // The service filters by a server, not by its absence: the group is picked out of the fleet.
    const objects = await (serverId === NO_SERVER
      ? monitoringApi.fetchObjects(session)
      : monitoringApi.fetchObjects(session, serverId));
    if (g !== gen) return;
    const own = serverId === NO_SERVER ? objects.filter((o) => !o.serverId) : objects;
    _state.set({
      serverId,
      objects: uniqueObjects(own),
      loading: false,
      loaded: true,
      truncated: objectsCapped(objects),
      error: null,
    });
  } catch (err) {
    if (g !== gen) return;
    // A failed reload of the same server keeps its last objects (the load set serverId, and
    // another server's started empty): the list and the groups opened in it stay (R-1930).
    _state.update((s) => ({
      serverId,
      objects: s.objects,
      truncated: s.truncated,
      loading: false,
      loaded: true,
      error: isSessionExpired(err) ? null : errMsg(err),
    }));
  }
}

/** Called by the server page on mount. Waits for the first status load of the overview, so
 *  the auto-selected server is the one asked for. */
export function activateObjects(): void {
  if (unsubscribe) return;
  let checks: unknown;
  let server: string | null | undefined;
  unsubscribe = monitoring.subscribe((s) => {
    if (!s.hasLoaded || (s.checks === checks && s.selectedServerId === server)) return;
    checks = s.checks;
    server = s.selectedServerId;
    void load(server);
  });
}

export function deactivateObjects(): void {
  unsubscribe?.();
  unsubscribe = null;
  gen++;
}

/** Reads the objects of the server page again, and those of the fleet while a tab shows them:
 *  the retry of the error state, and after a change to an object. */
export async function reloadObjects(): Promise<void> {
  await Promise.all([load(get(selectedServerId)), reloadFleet()]);
}

export interface ObjectsChoice {
  servers: ObjectOrder;
  groups: ObjectOrder;
}

const _choice = writable<ObjectsChoice>({ servers: 'state', groups: 'state' });
export const objectsChoice = { subscribe: _choice.subscribe };

export function setObjectsChoice(patch: Partial<ObjectsChoice>): void {
  _choice.update((c) => ({ ...c, ...patch }));
}
