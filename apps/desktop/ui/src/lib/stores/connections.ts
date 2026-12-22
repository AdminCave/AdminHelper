// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Connections store. Loads, caches and saves connections via the
// Tauri bridge.

import { errMsg } from '$lib/utils/errors';
import { writable, derived, get } from 'svelte/store';
import * as bridge from '$lib/bridge';
import type {
  AuthSession,
  Connection,
  ConnectionKind,
  ConnectionSession,
  ProbeTarget,
  Settings,
} from '$lib/bridge/types';
import type { Connection as ServerConnection } from '$lib/api/types';
import { connectionsApi } from '$lib/api/connections';
import { probeTarget, type Reach } from '$lib/models/connectionList';
import { sessionStore, setFavoriteConnections } from './session';
import { showStatus } from './statusBar';
import { tNow } from '$lib/i18n';

interface ConnectionsState {
  items: Connection[];
  loading: boolean;
  error: string | null;
}

const initial: ConnectionsState = { items: [], loading: false, error: null };
const _state = writable<ConnectionsState>(initial);

export const connectionsStore = { subscribe: _state.subscribe };

// When the sync URL last answered with a list (ISO 8601), for the status footer; null until then.
const _lastSyncedAt = writable<string | null>(null);
export const lastSyncedAt = { subscribe: _lastSyncedAt.subscribe };
export const connections = derived(_state, ($s) => $s.items);
export const loading = derived(_state, ($s) => $s.loading);

export const searchTerm = writable<string>('');

// Shared request generation: load() (cache read) and reloadForMode() (network fetch) both write
// _state, and the pages mount a load while login() runs a reloadForMode in parallel. Without a
// shared generation a stale read (e.g. the OLD server's still-cached connections.json) could
// overwrite the new server's fetch, leaving the wrong server's connections shown and clickable —
// there was no out-of-order guard here, unlike the monitoring store's statusGen (4.39).
let loadGen = 0;

// The source of the list in memory, set by a successful reloadForMode: server and user, sync URL,
// or the file. A failed fetch of the same source keeps the list, so a page switch or a sync tick
// during an outage does not wipe what was just on screen; a failed fetch of any other source
// empties it, so the list of another server, user or URL never stays visible (R-0658).
let loadedFrom: string | null = null;

// Whether the last read of the connections file failed. The Rust side sets a local store that
// does not parse aside before the next save writes over it (R-1968); the user is told so then.
let fileLoadFailed = false;

export async function load(): Promise<void> {
  const gen = ++loadGen;
  _state.update((s) => ({ ...s, loading: true, error: null }));
  try {
    const items = await bridge.loadConnections();
    if (gen !== loadGen) return;
    loadedFrom = null;
    fileLoadFailed = false;
    _state.set({ items, loading: false, error: null });
  } catch (err) {
    if (gen !== loadGen) return;
    loadedFrom = null;
    fileLoadFailed = true;
    _state.set({ items: [], loading: false, error: errMsg(err) });
  }
}

/** Mode-aware entry point for page mounts: reload connections for the current session's mode
 * instead of blindly reading the cache while a login's network fetch is in flight (4.39). */
export async function loadForCurrentMode(): Promise<void> {
  const { settings, session } = get(sessionStore);
  await reloadForMode(settings, session);
}

export async function reloadForMode(
  settings: Settings | null,
  session: AuthSession | null,
): Promise<void> {
  if (!settings) return load();
  const gen = ++loadGen;
  // The error stays until the fetch succeeds: clearing it here made the banner blink off
  // (and be announced again) at every poll of a failing sync.
  _state.update((s) => ({ ...s, loading: true }));
  let source = 'file';
  try {
    let items: Connection[];
    if (settings.mode === 'server' && session) {
      source = JSON.stringify(['server', session.serverUrl, session.username]);
      items = await bridge.fetchConnectionsJwt();
    } else if (settings.mode === 'sync' && settings.url) {
      source = JSON.stringify(['sync', settings.url]);
      items = await bridge.syncConnections(settings.url);
    } else {
      items = await bridge.loadConnections();
    }
    if (gen !== loadGen) return;
    loadedFrom = source;
    fileLoadFailed = false;
    if (settings.mode === 'sync' && settings.url) _lastSyncedAt.set(new Date().toISOString());
    _state.set({ items, loading: false, error: null });
  } catch (err) {
    if (gen !== loadGen) return;
    // Only a local workspace keeps a store that is set aside; a cache is overwritten.
    fileLoadFailed = settings.mode === 'local';
    const keep = loadedFrom === source;
    if (!keep) {
      loadedFrom = null;
      // The time belonged to the list just dropped, not to the source that failed.
      _lastSyncedAt.set(null);
    }
    _state.update((s) => ({ items: keep ? s.items : [], loading: false, error: errMsg(err) }));
  }
}

// Local writes run one after the other, each on the list the write before it left: two saves in
// flight would otherwise both start from the same list and the later one drop the earlier change
// (R-2058). A failed write does not stop the chain.
let localWrites: Promise<unknown> = Promise.resolve();

function queueLocalWrite<T>(write: () => Promise<T>): Promise<T> {
  const run = localWrites.then(write);
  localWrites = run.catch(() => undefined);
  return run;
}

/** Computes the new local list from the one the previous write left, then saves it. */
function writeLocal(change: (current: Connection[]) => Connection[]): Promise<void> {
  return queueLocalWrite(() => persist(change(get(_state).items)));
}

export function saveAll(items: Connection[]): Promise<void> {
  return queueLocalWrite(() => persist(items));
}

async function persist(items: Connection[]): Promise<void> {
  await bridge.saveConnections(items);
  const setAside = fileLoadFailed;
  fileLoadFailed = false;
  _state.update((s) => ({ ...s, items, error: setAside ? null : s.error }));
  if (setAside) showStatus(tNow('status.unreadableStoreSetAside'));
}

/** Clears the in-memory connection list WITHOUT touching connections.json.
 * A server/sync fetch DOES write connections.json on the Rust side (it's the transient
 * server/sync cache), but in LOCAL mode connections.json is the user's persistent store.
 * Logout must drop the in-memory view but must NOT overwrite that file — in local mode that
 * would erase the user's locally saved connections. */
export function clearInMemory(): void {
  loadedFrom = null;
  fileLoadFailed = false;
  _state.set({ items: [], loading: false, error: null });
}

/** Maps the launcher's bridge connection onto the camelCase payload the server
 * API expects. The id is never sent — it routes the request (PUT) or is assigned
 * by the server (POST). serverId rides along so a server-mode edit keeps the
 * server association. */
function toServerPayload(conn: Connection): Partial<ServerConnection> {
  return {
    name: conn.name,
    kind: conn.kind,
    host: conn.host ?? null,
    port: conn.port ?? null,
    username: conn.username ?? null,
    domain: conn.domain ?? null,
    keyPath: conn.keyPath ?? null,
    url: conn.url ?? null,
    notes: conn.notes ?? null,
    tags: conn.tags ?? [],
    trustCert: conn.trustCert,
    serverId: conn.serverId ?? null,
    // The whole object: PUT replaces it, null clears it (R-1066).
    options: conn.options ?? null,
  };
}

export async function upsert(conn: Connection): Promise<void> {
  const { settings, session } = get(sessionStore);
  // Server mode: connections are owned by the server — write through the API and
  // refresh from it. Local/sync mode keeps the file-backed behaviour below.
  if (settings?.mode === 'server' && session) {
    const exists = get(_state).items.some((c) => c.id === conn.id);
    if (exists) {
      await connectionsApi.update(session, conn.id, toServerPayload(conn));
    } else {
      await connectionsApi.create(session, toServerPayload(conn));
    }
    await reloadForMode(settings, session);
    return;
  }
  const change = (current: Connection[]): Connection[] => {
    const idx = current.findIndex((c) => c.id === conn.id);
    return idx >= 0 ? current.map((c, i) => (i === idx ? conn : c)) : [...current, conn];
  };
  if (settings?.mode === 'sync') {
    // Sync mode is read-through: connections.json is the transient cache the next sync (~1 min)
    // overwrites wholesale. Persisting an edit would silently vanish, so keep it in-memory only
    // and tell the user it's volatile instead of falsely showing "saved" (4.40).
    _state.update((s) => ({ ...s, items: change(s.items) }));
    showStatus(tNow('status.syncEditVolatile'));
    return;
  }
  await writeLocal(change);
}

/** Writes several connections and refreshes once: server mode makes one request per item but a
 * single reload after them (also after a failed one, so the list shows what was written);
 * local mode is one saveAll, sync mode one in-memory update. */
export async function upsertMany(conns: Connection[]): Promise<void> {
  if (conns.length === 0) return;
  const { settings, session } = get(sessionStore);
  if (settings?.mode === 'server' && session) {
    const known = new Set(get(_state).items.map((c) => c.id));
    try {
      for (const conn of conns) {
        if (known.has(conn.id)) {
          await connectionsApi.update(session, conn.id, toServerPayload(conn));
        } else {
          await connectionsApi.create(session, toServerPayload(conn));
        }
      }
    } finally {
      await reloadForMode(settings, session);
    }
    return;
  }
  const byId = new Map(conns.map((c) => [c.id, c]));
  const change = (current: Connection[]): Connection[] => [
    ...current.map((c) => byId.get(c.id) ?? c),
    ...conns.filter((c) => !current.some((x) => x.id === c.id)),
  ];
  if (settings?.mode === 'sync') {
    _state.update((s) => ({ ...s, items: change(s.items) }));
    showStatus(tNow('status.syncEditVolatile'));
    return;
  }
  await writeLocal(change);
}

/** Patches an item only in the memory store (no persistence). For sync and server mode. */
export function patchInMemory(conn: Connection): void {
  _state.update((s) => ({
    ...s,
    items: s.items.map((c) => (c.id === conn.id ? conn : c)),
  }));
}

export async function remove(id: string): Promise<void> {
  const { settings, session } = get(sessionStore);
  if (settings?.mode === 'server' && session) {
    await connectionsApi.remove(session, id);
    await reloadForMode(settings, session);
    return;
  }
  const change = (current: Connection[]): Connection[] => current.filter((c) => c.id !== id);
  if (settings?.mode === 'sync') {
    // Same as upsert: a sync-mode delete only lives until the next sync overwrites the cache
    // (4.40) — keep it in-memory and flag it as volatile rather than pretending it persisted.
    _state.update((s) => ({ ...s, items: change(s.items) }));
    showStatus(tNow('status.syncEditVolatile'));
    return;
  }
  await writeLocal(change);
}

/** Deletes several connections with one refresh; see upsertMany. */
export async function removeMany(ids: string[]): Promise<void> {
  if (ids.length === 0) return;
  const { settings, session } = get(sessionStore);
  if (settings?.mode === 'server' && session) {
    try {
      for (const id of ids) await connectionsApi.remove(session, id);
    } finally {
      await reloadForMode(settings, session);
    }
    return;
  }
  const gone = new Set(ids);
  const change = (current: Connection[]): Connection[] => current.filter((c) => !gone.has(c.id));
  if (settings?.mode === 'sync') {
    _state.update((s) => ({ ...s, items: change(s.items) }));
    showStatus(tNow('status.syncEditVolatile'));
    return;
  }
  await writeLocal(change);
}

/** Re-pulls connections from the server (server mode only). Lets other surfaces
 * (e.g. the infrastructure hub) keep the launcher's list fresh after they write. */
export async function refreshFromServer(): Promise<void> {
  const { settings, session } = get(sessionStore);
  if (settings?.mode === 'server' && session) {
    await reloadForMode(settings, session);
  }
}

const _sessionsVersion = writable(0);
/** Moves whenever a session was written or ended, so a shown history reloads. */
export const sessionsVersion = { subscribe: _sessionsVersion.subscribe };

export function sessionsChanged(): void {
  _sessionsVersion.update((n) => n + 1);
}

/**
 * The newest `limit` sessions of a connection, newest first: from the server in server mode,
 * from the workspace's local history otherwise.
 */
export async function recentSessions(
  connectionId: string,
  limit = 5,
): Promise<ConnectionSession[]> {
  const { settings, session } = get(sessionStore);
  if (settings?.mode === 'server' && session) {
    return connectionsApi.sessions(session, connectionId, limit);
  }
  return bridge.listSessions(connectionId, limit);
}

export const kindCounts = derived(_state, ($s): Record<ConnectionKind | 'total', number> => ({
  total: $s.items.length,
  ssh: $s.items.filter((c) => c.kind === 'ssh').length,
  rdp: $s.items.filter((c) => c.kind === 'rdp').length,
  web: $s.items.filter((c) => c.kind === 'web').length,
}));

// The dashboard's "recently used" list: most-recent first, capped.
const RECENT_LIMIT = 5;
export const recentConnections = derived(_state, ($s): Connection[] =>
  $s.items
    .filter((c) => c.lastUsed)
    .sort((a, b) => {
      const ta = a.lastUsed ? Date.parse(a.lastUsed) : 0;
      const tb = b.lastUsed ? Date.parse(b.lastUsed) : 0;
      return tb - ta;
    })
    .slice(0, RECENT_LIMIT),
);

// ─────────────────────────── Favorites ───────────────────────────

/** Ids of the starred connections of this workspace. */
export const favorites = derived(
  sessionStore,
  ($s): ReadonlySet<string> => new Set($s.settings?.favoriteConnections ?? []),
);

// Toggles run one after the other: each reads the list the previous one saved, so two quick
// clicks on different stars do not drop one of them.
let favoriteChain: Promise<void> = Promise.resolve();

export function toggleFavorite(id: string): Promise<void> {
  const run = favoriteChain.then(async () => {
    const ids = get(sessionStore).settings?.favoriteConnections ?? [];
    await setFavoriteConnections(ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]);
  });
  favoriteChain = run.catch(() => {});
  return run;
}

// ─────────────────────────── Reachability (R-1067) ───────────────

export const PROBE_INTERVAL_MS = 60_000;
// probe_targets refuses longer lists.
const PROBE_BATCH = 256;

const _reach = writable<Record<string, Reach>>({});
/** Per connection id: latency in ms, null when unreachable, 'tunnel' when not probed. */
export const reachability = { subscribe: _reach.subscribe };

/** Whether the connections page probes: on unless the workspace turned it off (R-1710). */
export function probesReachability(
  settings: { probeReachability?: boolean } | null | undefined,
): boolean {
  return settings?.probeReachability !== false;
}

// A probe still waiting on probeTargets when the column is turned off must not refill it.
let reachGeneration = 0;

/** Forgets every measured latency, so the column stays empty while the probe is off. */
export function clearReachability(): void {
  reachGeneration++;
  _reach.set({});
}

/** Probes the given connections from this device. Tunneled ones are behind FRP and are not
 * dialed; connections without a host or port stay unknown. Each host and port is dialed once. */
export async function probeVisible(
  conns: readonly Connection[],
  tunneled: ReadonlySet<string>,
): Promise<void> {
  const generation = reachGeneration;
  const result: Record<string, Reach> = {};
  const byTarget = new Map<string, { target: ProbeTarget; ids: string[] }>();
  const untargeted: string[] = [];
  for (const c of conns) {
    if (tunneled.has(c.id)) {
      result[c.id] = 'tunnel';
      continue;
    }
    const target = probeTarget(c);
    if (!target) {
      untargeted.push(c.id);
      continue;
    }
    const key = JSON.stringify([target.host, target.port]);
    const entry = byTarget.get(key);
    if (entry) entry.ids.push(c.id);
    else byTarget.set(key, { target, ids: [c.id] });
  }
  const entries = [...byTarget.values()];
  for (let i = 0; i < entries.length; i += PROBE_BATCH) {
    const batch = entries.slice(i, i + PROBE_BATCH);
    const latencies = await bridge.probeTargets(batch.map((e) => e.target));
    batch.forEach((e, j) => {
      for (const id of e.ids) result[id] = latencies[j] ?? null;
    });
  }
  if (generation !== reachGeneration) return;
  _reach.update((r) => {
    const next = { ...r, ...result };
    for (const id of untargeted) delete next[id];
    return next;
  });
}

/** Probes what `visible()` returns now and every PROBE_INTERVAL_MS while the window is visible;
 * coming back to a visible window probes again once the last probe is that old. Returns stop. */
export function startReachability(
  visible: () => { conns: readonly Connection[]; tunneled: ReadonlySet<string> },
): () => void {
  let running = false;
  let lastStart = -Infinity;
  const tick = async () => {
    if (running || document.visibilityState === 'hidden') return;
    running = true;
    lastStart = Date.now();
    try {
      const v = visible();
      await probeVisible(v.conns, v.tunneled);
    } catch {
      // A failed probe keeps the last values; the next tick tries again.
    } finally {
      running = false;
    }
  };
  const onVisibility = () => {
    if (Date.now() - lastStart >= PROBE_INTERVAL_MS) void tick();
  };
  void tick();
  const timer = setInterval(() => void tick(), PROBE_INTERVAL_MS);
  document.addEventListener('visibilitychange', onVisibility);
  return () => {
    clearInterval(timer);
    document.removeEventListener('visibilitychange', onVisibility);
  };
}
