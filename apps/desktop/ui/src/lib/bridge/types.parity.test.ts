// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/// <reference types="node" />

/**
 * Serde structs vs. bridge/types.ts (harness 8a, T12).
 *
 * types.ts says "When models.rs changes, update this file manually" — and that
 * is exactly the instruction nothing enforced: `ResolvedConnection` carried four
 * fields in Rust and three in TypeScript, so `tunnelType` silently arrived as
 * `undefined` in the UI.
 *
 * Compared are FIELD NAMES on the wire, per type. Optionality deliberately is
 * not: serde models a missing value as `Option<T>` and TypeScript as `?` or
 * `| null`, and those three do not line up one-to-one — comparing them would
 * produce noise, not drift.
 */

import { describe, it, expect } from 'vitest';
import { readFileSync, readdirSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';

// src/lib/bridge -> the desktop component root
const DESKTOP = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', '..');
const RUST_FILES = [
  'models.rs',
  'tunnel.rs',
  'ansible.rs',
  'enrollment.rs',
  'probe.rs',
  'sftp.rs',
  'connection/sessions.rs',
  'connection/ssh.rs',
  'rdp_embedded/mod.rs',
  'rdp_embedded/session.rs',
];

/** Rust type -> the TypeScript type that carries it, where the two names differ. */
const TS_NAME: Record<string, string> = {
  SessionEntry: 'ConnectionSession',
  Started: 'RdpStarted',
  Attached: 'RdpAttached',
  SessionInfo: 'RdpSessionInfo',
  PhaseEvent: 'RdpPhaseEvent',
  Code: 'RdpEndCode',
};

/** Rust fields the TypeScript type leaves out on purpose, and why. */
const RUST_ONLY_FIELDS: Record<string, Record<string, string>> = {
  SessionEntry: {
    connectionId:
      'the local history file keeps it; the UI always asks for the sessions of one connection, so it knows the id',
  },
};

/** serde types in other modules, with the reason each stays out of the scan. */
const NOT_ON_THE_BRIDGE: Record<string, string> = {
  LoginResponse: 'auth.rs — HTTP response of /auth/login, consumed inside Rust',
  RefreshResponse: 'auth.rs — HTTP response of /auth/refresh, consumed inside Rust',
  MeResponse: 'auth.rs — HTTP response of /auth/me, consumed inside Rust',
  TerminalWindow:
    'commands.rs — payload of terminal-docked and terminal-window-closed, read inline',
  Refusal: 'error.rs — how AppError serializes; the UI reads it as an Error, not as a bridge type',
  VisitorBundle: 'frpc/config.rs — parsed from the issuer response inside Rust',
  RenewRequest: 'enrollment/renew.rs — request body sent to the issuer',
  Answer: 'enrollment/renew.rs — parsed from the answer of the issuer inside Rust',
  SecretIndex: 'password/index.rs — index file on disk',
  TermsrvHolder: 'password/termsrv.rs — hold file on disk',
  TermsrvHold: 'password/termsrv.rs — hold file on disk',
  TermsrvHolds: 'password/termsrv.rs — hold file on disk',
  Registry: 'port_registry.rs and workspace.rs — registry files on disk',
  Entry: 'port_registry.rs — registry file on disk',
  RegistryEntry: 'workspace.rs — registry file on disk',
  WorkspaceId: 'workspace.rs — newtype of a string; the bridge carries the plain string',
  Meta: 'workspace.rs — per-workspace file on disk; the UI gets WorkspaceInfo',
  Prefs: 'storage.rs — preferences file on disk; the UI gets Settings',
  RdpExitPayload: 'connection/rdp.rs — rdp-exit event payload, listened to with an inline type',
  RdpWindow: 'rdp_embedded/window.rs — event payload, listened to with an inline type',
  ClientMessage: 'rdp_embedded/frame_ws.rs — WebSocket message, not an IPC result',
  Monitor: 'rdp_embedded/frame_ws.rs — part of the WebSocket layout message',
  Stats: 'rdp_embedded/frame_ws.rs — WebSocket message, not an IPC result',
};

/** Rust types with no TypeScript counterpart, and why each one may stay. */
const RUST_ONLY_ALLOWLIST: Record<string, string> = {
  RdpErrorPayload: 'event payload, not a command result — never crosses bridge/index.ts',
  SessionFile: 'connection/sessions.rs — the history file on disk, read and written inside Rust',
  PlaybookMeta: 'ansible.rs — HTTP response read inside Rust',
  PlaybookText: 'ansible.rs — HTTP response read inside Rust',
  Display: 'rdp_embedded/session.rs — the start size, sent by the UI as arguments, never returned',
  EnrollGrant: 'enrollment.rs — wire type of the /enroll HTTP call, never an IPC result',
  EnrollRequest: 'enrollment.rs — request body sent to the issuer',
  IssuedIdentity: 'enrollment.rs — issuer response, consumed inside Rust',
};

const rustSource = (file: string): string =>
  readFileSync(join(DESKTOP, 'src-tauri', 'src', file), 'utf-8');
const tsSource = (): string =>
  ['types.ts', 'index.ts']
    .map((f) => readFileSync(join(DESKTOP, 'ui', 'src', 'lib', 'bridge', f), 'utf-8'))
    .join('\n');

const toCamel = (s: string): string =>
  s.replace(/_([a-z0-9])/g, (_m, c: string) => c.toUpperCase());

function applyRenameAll(name: string, renameAll: string | null): string {
  // serde's camelCase also lowers the first letter: a PascalCase variant
  // (`LocalOnly`) goes out as `localOnly`, a snake_case field as before.
  if (renameAll === 'camelCase') {
    const camel = toCamel(name);
    return camel.charAt(0).toLowerCase() + camel.slice(1);
  }
  if (renameAll === 'lowercase') return name.toLowerCase();
  return name;
}

interface RustType {
  kind: 'struct' | 'enum';
  members: string[];
}

/** Serde structs and enums with their wire-level member names. */
function rustTypes(): Map<string, RustType> {
  const out = new Map<string, RustType>();
  for (const file of RUST_FILES) {
    const src = rustSource(file);
    const decl =
      /#\[derive\(([^)]*)\)\]\s*((?:#\[serde\([^)]*\)\]\s*)*)(?:pub(?:\(crate\))? )?(struct|enum) (\w+)[^{]*\{([\s\S]*?)\n\}/g;
    for (const m of src.matchAll(decl)) {
      const [, derives, attrs, kind, name, body] = m;
      if (!/\bSerialize\b|\bDeserialize\b/.test(derives)) continue;
      const renameAll = /rename_all\s*=\s*"([^"]+)"/.exec(attrs)?.[1] ?? null;

      const members: string[] = [];
      // Attributes accumulate until the member they belong to is reached.
      let pending = '';
      for (const raw of body.split('\n')) {
        const line = raw.trim();
        if (line.startsWith('//') || line === '') continue;
        if (line.startsWith('#[')) {
          pending += line;
          continue;
        }
        const rename = /rename\s*=\s*"([^"]+)"/.exec(pending)?.[1];
        const field =
          kind === 'struct'
            ? /^(?:pub(?:\(crate\))? )?(\w+)\s*:/.exec(line)
            : /^(\w+)\s*,?$/.exec(line);
        if (field) members.push(rename ?? applyRenameAll(field[1], renameAll));
        pending = '';
      }
      out.set(name, { kind: kind as 'struct' | 'enum', members });
    }
  }
  return out;
}

/** TypeScript interfaces (field names) and union type aliases (literals). */
function tsTypes(): Map<string, string[]> {
  const src = tsSource();
  const out = new Map<string, string[]>();
  for (const m of src.matchAll(/export interface (\w+)\s*\{([\s\S]*?)\n\}/g)) {
    const fields = [...m[2].matchAll(/^\s*(\w+)\??\s*:/gm)].map((f) => f[1]);
    out.set(m[1], fields);
  }
  for (const m of src.matchAll(/export type (\w+) =\s*([^;]+);/g)) {
    const literals = [...m[2].matchAll(/'([^']+)'/g)].map((l) => l[1]);
    if (literals.length) out.set(m[1], literals);
  }
  return out;
}

/** Every `.rs` file under `dir`, as a path relative to it, at any depth. */
function rustFilesUnder(dir: string, rel = ''): string[] {
  return readdirSync(join(dir, rel), { withFileTypes: true }).flatMap((e) => {
    const path = rel ? `${rel}/${e.name}` : e.name;
    if (e.isDirectory()) return rustFilesUnder(dir, path);
    return e.name.endsWith('.rs') ? [path] : [];
  });
}

/** `file:Type` of each serde type outside RUST_FILES that NOT_ON_THE_BRIDGE does not name. */
function unscannedSerdeTypes(files: { file: string; src: string }[]): string[] {
  const decl =
    /#\[derive\(([^)]*)\)\]\s*(?:#\[serde\([^)]*\)\]\s*)*(?:pub(?:\([a-z]+\))? )?(?:struct|enum) (\w+)/g;
  const out: string[] = [];
  for (const { file, src } of files) {
    if (RUST_FILES.includes(file)) continue;
    for (const m of src.matchAll(decl)) {
      if (!/\bSerialize\b|\bDeserialize\b/.test(m[1])) continue;
      if (!(m[2] in NOT_ON_THE_BRIDGE)) out.push(`${file}:${m[2]}`);
    }
  }
  return out;
}

describe('serde <-> bridge/types.ts parity', () => {
  it('scans every serde type under src-tauri, or names why not', () => {
    // RUST_FILES is hand-kept. Without this, a serde type added to any other module — at any
    // depth, `pub` or not — sits outside the guard: the same drift class the missing
    // tunnelType was, one file over, and the size floors below cannot see it.
    const root = join(DESKTOP, 'src-tauri', 'src');
    const files = rustFilesUnder(root).map((file) => ({
      file,
      src: readFileSync(join(root, file), 'utf-8'),
    }));
    expect(files.length).toBeGreaterThan(30);
    expect(unscannedSerdeTypes(files)).toEqual([]);
  });

  it('the scan finds a type in a subdirectory, pub(crate) or private, and skips what is named', () => {
    const decl = (vis: string, name: string, derive = 'Debug, Serialize'): string =>
      `#[derive(${derive})]\n${vis}struct ${name} {\n    a: u8,\n}\n`;
    const found = unscannedSerdeTypes([
      { file: 'deep/er/a.rs', src: decl('pub(crate) ', 'Crate') },
      { file: 'deep/b.rs', src: decl('', 'Private', 'Deserialize') },
      { file: 'c.rs', src: decl('pub ', 'Top') },
      { file: 'deep/d.rs', src: decl('pub ', 'NotSerde', 'Debug, Clone') },
      { file: 'models.rs', src: decl('pub ', 'InTheList') },
      { file: 'deep/e.rs', src: decl('', 'Refusal') },
    ]);
    expect(found).toEqual(['deep/er/a.rs:Crate', 'deep/b.rs:Private', 'c.rs:Top']);
  });

  it('parses both sides (non-empty guard)', () => {
    const rust = rustTypes();
    const ts = tsTypes();
    expect(rust.size).toBeGreaterThanOrEqual(10);
    expect(ts.size).toBeGreaterThanOrEqual(10);
    // A struct that parsed to zero members would make its comparison vacuous.
    for (const [name, t] of rust)
      expect(t.members.length, `${name} parsed empty`).toBeGreaterThan(0);
  });

  it('has a TypeScript counterpart for every serde type', () => {
    const ts = tsTypes();
    const missing = [...rustTypes().keys()]
      .filter((n) => !ts.has(TS_NAME[n] ?? n) && !(n in RUST_ONLY_ALLOWLIST))
      .sort();
    expect(missing).toEqual([]);
  });

  it('agrees on the field names of every struct', () => {
    const ts = tsTypes();
    const drift: Record<string, { rustOnly: string[]; tsOnly: string[] }> = {};
    for (const [name, t] of rustTypes()) {
      const tsName = TS_NAME[name] ?? name;
      if (t.kind !== 'struct' || !ts.has(tsName)) continue;
      const tsFields = new Set(ts.get(tsName));
      const rustOnly = t.members
        .filter((f) => !tsFields.has(f) && !(f in (RUST_ONLY_FIELDS[name] ?? {})))
        .sort();
      const tsOnly = [...tsFields].filter((f) => !t.members.includes(f)).sort();
      if (rustOnly.length || tsOnly.length) drift[name] = { rustOnly, tsOnly };
    }
    expect(drift).toEqual({});
  });

  it('agrees on the variants of every enum', () => {
    const ts = tsTypes();
    const drift: Record<string, { rustOnly: string[]; tsOnly: string[] }> = {};
    for (const [name, t] of rustTypes()) {
      const tsName = TS_NAME[name] ?? name;
      if (t.kind !== 'enum' || !ts.has(tsName)) continue;
      const tsLiterals = new Set(ts.get(tsName));
      const rustOnly = t.members.filter((v) => !tsLiterals.has(v)).sort();
      const tsOnly = [...tsLiterals].filter((v) => !t.members.includes(v)).sort();
      if (rustOnly.length || tsOnly.length) drift[name] = { rustOnly, tsOnly };
    }
    expect(drift).toEqual({});
  });
});
