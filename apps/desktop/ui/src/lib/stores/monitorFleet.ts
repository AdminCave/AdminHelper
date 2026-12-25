// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The objects of every server for the tabs across the fleet (R-1886). They load only while one
// of these tabs is open, with every status load of the monitoring page (its 30 s refresh
// included), and stay in memory between two tabs. What the user chose in a tab (order, filters)
// holds for the session: memory only, never stored.

import { writable } from 'svelte/store';
import { monitoringApi } from '$lib/api/monitoring';
import type { MonitorObject } from '$lib/api/types';
import type { AuthSession } from '$lib/bridge/types';
import { objectsCapped, uniqueObjects } from '$lib/models/monitorObjects';
import { errMsg, isSessionExpired } from '$lib/utils/errors';
import { monitoring } from './monitoring';
import { currentSession } from './session';

export interface MonitorFleetState {
  objects: MonitorObject[];
  loading: boolean;
  /** True once a load came back, with objects or an error. */
  loaded: boolean;
  /** The read hit the page cap, so objects may be missing from every list. */
  truncated: boolean;
  /** Survives a reload until one succeeds; the objects of the last good load stay with it. */
  error: string | null;
}

const initial: MonitorFleetState = {
  objects: [],
  loading: false,
  loaded: false,
  truncated: false,
  error: null,
};

const _state = writable<MonitorFleetState>(initial);
export const monitorFleet = { subscribe: _state.subscribe };

export type SortDir = 'asc' | 'desc';

export interface FleetSort {
  key: string;
  dir: SortDir;
}

/** The order the user picked, per table. */
const _sorts = writable<Record<string, FleetSort>>({});
export const fleetSorts = { subscribe: _sorts.subscribe };

export function setFleetSort(table: string, sort: FleetSort): void {
  _sorts.update((s) => ({ ...s, [table]: sort }));
}

/** The filters of the tab "Objekte"; an empty value filters nothing. */
export interface ObjectsFilter {
  kind: string;
  /** A status, or "problems" for every open problem. */
  status: string;
  /** A server id, or NO_SERVER for the checks without one. */
  server: string;
  query: string;
  /** Excluded objects are left out until asked for. */
  hidden: boolean;
}

export const NO_FILTER: ObjectsFilter = {
  kind: '',
  status: '',
  server: '',
  query: '',
  hidden: false,
};

const _filter = writable<ObjectsFilter>(NO_FILTER);
export const objectsFilter = { subscribe: _filter.subscribe };

export function setObjectsFilter(patch: Partial<ObjectsFilter>): void {
  _filter.update((f) => ({ ...f, ...patch }));
}

// Generation token: an answer that comes back after a newer load started, or after the last
// tab left, is dropped.
let gen = 0;
// Two tabs share the objects, and the next one may mount before the last one unmounts.
let users = 0;
let unsubscribe: (() => void) | null = null;
// Whose objects and choices these are: they never show in another session.
let owner: AuthSession | null = null;

function own(): AuthSession | null {
  const session = currentSession();
  if (session !== owner) {
    owner = session;
    _state.set(initial);
    _sorts.set({});
    _filter.set(NO_FILTER);
  }
  return session;
}

async function load(): Promise<void> {
  const g = ++gen;
  const session = own();
  if (!session) return;
  _state.update((s) => ({ ...s, loading: true }));
  try {
    const objects = await monitoringApi.fetchObjects(session);
    if (g !== gen) return;
    _state.set({
      objects: uniqueObjects(objects),
      loading: false,
      loaded: true,
      truncated: objectsCapped(objects),
      error: null,
    });
  } catch (err) {
    if (g !== gen) return;
    _state.update((s) => ({
      ...s,
      loading: false,
      loaded: true,
      error: isSessionExpired(err) ? null : errMsg(err),
    }));
  }
}

/** Called by a tab on mount; the answer is its unmount. */
export function useFleet(): () => void {
  users++;
  if (users === 1) {
    own();
    let checks: unknown;
    let loading = false;
    unsubscribe = monitoring.subscribe((s) => {
      // A failed status load leaves the checks as they were. The objects are asked for all the
      // same: during an outage their error says that the list is old.
      const ended = loading && !s.loading;
      loading = s.loading;
      if (!s.hasLoaded || (s.checks === checks && !ended)) return;
      checks = s.checks;
      void load();
    });
  }
  let left = false;
  return () => {
    if (left) return;
    left = true;
    if (--users > 0) return;
    unsubscribe?.();
    unsubscribe = null;
    gen++;
    _state.update((s) => (s.loading ? { ...s, loading: false } : s));
  };
}

/** Reads the objects again while a tab shows them: the retry of the error state, and after an
 *  exception was made or ended. */
export function reloadFleet(): Promise<void> {
  return users > 0 ? load() : Promise.resolve();
}
