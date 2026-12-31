// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/// <reference types="node" />

/**
 * Tauri IPC inventory (harness 8a, T11).
 *
 * Three lists have to agree and none of them is checked by a compiler: the
 * commands `commands.rs` and the `rdp_embedded` module define, the ones `main.rs` hands to
 * `generate_handler!`, and the names `bridge/index.ts` passes to `invoke()`.
 * A command that is defined but not registered is dead Rust; one the UI calls
 * without registration fails at runtime with "command not found" — in the
 * packaged app, in front of a user. A bridge function nobody imports is no
 * caller: its command would look used while no user can reach it.
 *
 * The developer page (`docs/…/developer/desktop.html`, DE + EN) lists the
 * registered commands as well; a command missing there is a doc bug nobody
 * notices, so the registered set is checked against the command table of both
 * pages too.
 *
 * Three more pairs are checked the same way: the events Rust emits against the ones the UI
 * listens to, the `t` messages of the RDP frame socket against `ClientMessage` in
 * `frame_ws.rs`, and the argument keys of each `invoke()` against the parameters of its command
 * (Tauri turns `snake_case` parameters into `camelCase` keys; a key that does not match arrives
 * as a missing argument, at runtime only).
 *
 * The parsers read source text, so each one carries a minimum count: an empty
 * parse would make every set comparison below trivially true.
 */

import { describe, it, expect } from 'vitest';
import { readFileSync, readdirSync, statSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';

// src/lib/bridge -> the desktop component root
const DESKTOP = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', '..');
const read = (...p: string[]): string => readFileSync(join(DESKTOP, ...p), 'utf-8');

/** The developer pages whose command table has to name every registered command → its heading. */
const COMMAND_DOCS: Record<string, string> = {
  'docs/developer/desktop.html': 'Tauri-Commands',
  'docs/en/developer/desktop.html': 'Tauri Commands',
};

/** Commands not called from the UI, with the reason each one may stay. */
const UNCALLED_ALLOWLIST: Record<string, string> = {};

/** The files that define commands; `main.rs` registers the module's by path. */
const COMMAND_SOURCES = [
  ['commands.rs'],
  ['rdp_embedded', 'mod.rs'],
  ['rdp_embedded', 'tofu.rs'],
  ['rdp_embedded', 'window.rs'],
];

function definedCommands(): Set<string> {
  const src = COMMAND_SOURCES.map((p) => read('src-tauri', 'src', ...p)).join('\n');
  // The attribute may carry arguments (#[tauri::command(async)]), and rustfmt
  // keeps the fn on the next line — allow both.
  const re =
    /#\[tauri::command[^\]]*\]\s*(?:pub(?:\([a-z]+\))?\s+)?(?:async\s+)?fn\s+([a-z0-9_]+)/g;
  return new Set([...src.matchAll(re)].map((m) => m[1]));
}

function registeredCommands(): Set<string> {
  const src = read('src-tauri', 'src', 'main.rs');
  const block = /generate_handler!\[([\s\S]*?)\]/.exec(src);
  if (!block) throw new Error('generate_handler![…] not found in main.rs');
  return new Set(
    block[1]
      .split(',')
      // A command of a module stands there by path (`rdp_embedded::tofu::x`); Tauri calls it `x`.
      .map((s) => s.trim().split('::').at(-1) ?? '')
      .filter((s) => /^[a-z0-9_]+$/.test(s)),
  );
}

/** Every .ts/.svelte file under ui/src, so the convention below can be checked. */
function uiSources(dir: string, acc: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) uiSources(full, acc);
    else if (full.endsWith('.ts') || full.endsWith('.svelte')) acc.push(full);
  }
  return acc;
}

/**
 * One page cut to its command table: from the heading to the first `</table>`,
 * without running into the next section. The prose names several commands too
 * (`login`, `api_proxy`, `refresh_tunnel` …), so a whole-page match would miss a
 * dropped table row.
 */
function commandTable(page: string): string {
  const html = read('..', '..', ...page.split('/'));
  const heading = `<h2>${COMMAND_DOCS[page]}</h2>`;
  const table = new RegExp(`${heading}(?:(?!<h2)[\\s\\S])*?</table>`).exec(html);
  if (!table) throw new Error(`${page}: no table under ${heading}`);
  return table[0];
}

function invokedCommands(): Set<string> {
  const src = read('ui', 'src', 'lib', 'bridge', 'index.ts');
  const re = /invoke\s*(?:<[^>]*>)?\(\s*'([a-z0-9_]+)'/g;
  return new Set([...src.matchAll(re)].map((m) => m[1]));
}

/** The exported functions of `bridge/index.ts`: name → the commands its body invokes. */
export function bridgeFunctions(src: string): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const part of src.split(/^export (?=(?:async )?function )/m).slice(1)) {
    const name = /^(?:async )?function (\w+)/.exec(part)?.[1] ?? '';
    const re = /invoke\s*(?:<[^>]*>)?\(\s*'([a-z0-9_]+)'/g;
    out.set(
      name,
      [...part.matchAll(re)].map((m) => m[1]),
    );
  }
  return out;
}

/** The names other modules take from the bridge: `import { x } from '$lib/bridge'` or `bridge.x`. */
export function bridgeUses(sources: string[]): Set<string> {
  const out = new Set<string>();
  for (const src of sources) {
    for (const m of src.matchAll(/import \{([^}]*)\} from '\$lib\/bridge'/g))
      for (const name of m[1].split(',')) out.add(name.trim().split(/\s+as\s+/)[0]);
    if (/import \* as bridge from '\$lib\/bridge'/.test(src))
      for (const m of src.matchAll(/\bbridge\s*\.(\w+)/g)) out.add(m[1]);
  }
  return out;
}

describe('tauri IPC inventory', () => {
  it('parses all three sources (non-empty guard)', () => {
    expect(definedCommands().size).toBeGreaterThanOrEqual(30);
    expect(registeredCommands().size).toBeGreaterThanOrEqual(30);
    expect(invokedCommands().size).toBeGreaterThanOrEqual(30);
  });

  it('registers exactly the commands it defines', () => {
    const defined = definedCommands();
    const registered = registeredCommands();
    expect([...registered].filter((c) => !defined.has(c)).sort()).toEqual([]);
    expect([...defined].filter((c) => !registered.has(c)).sort()).toEqual([]);
  });

  it('keeps every invoke() in bridge/index.ts', () => {
    // The inventory reads one file. That is only complete while the convention
    // holds — an invoke() in a component would be outside the guard, and a typo
    // there reaches the packaged app as "command not found" in front of a user.
    const bridge = join(DESKTOP, 'ui', 'src', 'lib', 'bridge', 'index.ts');
    const strays = uiSources(join(DESKTOP, 'ui', 'src'))
      .filter((f) => f !== bridge && !f.endsWith('.test.ts'))
      .filter((f) => /\binvoke\s*(<[^>]*>)?\(\s*['"`]/.test(readFileSync(f, 'utf-8')))
      .map((f) => f.slice(DESKTOP.length + 1));
    expect(strays).toEqual([]);
  });

  it('never invokes a command that is not registered', () => {
    const registered = registeredCommands();
    const unknown = [...invokedCommands()].filter((c) => !registered.has(c)).sort();
    expect(unknown).toEqual([]);
  });

  it('has no registered command without a caller beyond the allowlist', () => {
    const bridgeDir = join(DESKTOP, 'ui', 'src', 'lib', 'bridge');
    const outside = uiSources(join(DESKTOP, 'ui', 'src'))
      .filter((f) => !f.startsWith(bridgeDir) && !f.endsWith('.test.ts'))
      .map((f) => readFileSync(f, 'utf-8'));
    const used = bridgeUses(outside);
    const functions = bridgeFunctions(read('ui', 'src', 'lib', 'bridge', 'index.ts'));
    expect(functions.size).toBeGreaterThanOrEqual(30);
    const invoked = new Set(
      [...functions].filter(([name]) => used.has(name)).flatMap(([, commands]) => commands),
    );
    const uncalled = [...registeredCommands()].filter((c) => !invoked.has(c)).sort();
    expect(uncalled).toEqual(Object.keys(UNCALLED_ALLOWLIST).sort());
  });

  it('names every registered command in the command table of the developer docs (DE + EN)', () => {
    const registered = [...registeredCommands()].sort();
    const pages = Object.keys(COMMAND_DOCS);
    const missing = Object.fromEntries(
      pages.map((page) => {
        const table = commandTable(page);
        return [page, registered.filter((c) => !table.includes(`<code>${c}</code>`))];
      }),
    );
    expect(missing).toEqual(Object.fromEntries(pages.map((page) => [page, []])));
  });
});

/** Commands whose UI call passes its arguments in a variable, so no keys can be read. */
const ARGS_NOT_LITERAL: Record<string, string> = {
  terminal_write: 'the bytes are the raw IPC body, the session id travels in a header',
};

/** `ClientMessage` variants the UI never sends as a message, with the reason. */
const NEVER_SENT_BY_UI: Record<string, string> = {
  close: 'the UI ends a stream by closing the WebSocket, not by a message',
};

const camel = (snake: string): string =>
  snake.replace(/_([a-z0-9])/g, (_, c: string) => c.toUpperCase());

/** `src` up to its first inline `#[cfg(test)] mod x {`: the production part of a Rust file. */
const productionPart = (src: string): string => src.split(/#\[cfg\(test\)\]\s*mod \w+\s*\{/)[0];

function rustFilesIn(dir: string, acc: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) rustFilesIn(full, acc);
    else if (full.endsWith('.rs')) acc.push(full);
  }
  return acc;
}

/** The event names Rust emits: the first argument of `emit`/`emit_to`, a `const` or a `let event`. */
export function emittedEvents(sources: string[]): Set<string> {
  const out = new Set<string>();
  for (const raw of sources) {
    const src = productionPart(raw);
    const consts = new Map(
      [...src.matchAll(/const ([A-Z_]+): &str = "([^"]+)"/g)].map((m) => [m[1], m[2]]),
    );
    for (const m of src.matchAll(
      /\.emit(?:_to)?\(\s*(?:[A-Za-z_:]+,\s*)?(?:"([^"]+)"|([A-Z_]+))/g,
    )) {
      const name = m[1] ?? consts.get(m[2]);
      if (name) out.add(name);
    }
    // `let event = if … { "a" } else { "b" };` picks one of two names before an emit_to.
    for (const m of src.matchAll(
      /let event = if[\s\S]*?"([a-z-]+)"\s*\}\s*else\s*\{\s*"([a-z-]+)"/g,
    )) {
      out.add(m[1]);
      out.add(m[2]);
    }
  }
  return out;
}

/** The event names the UI listens to, in any non-test .ts/.svelte file. */
export function listenedEvents(sources: string[]): Set<string> {
  const re = /\blisten\s*(?:<[^>]*>)?\(\s*'([a-z0-9:-]+)'/g;
  return new Set(sources.flatMap((src) => [...src.matchAll(re)].map((m) => m[1])));
}

/** `ClientMessage` of `frame_ws.rs`: variant (the `t` value) -> its field names. */
export function clientMessages(src: string): Map<string, string[]> {
  const body = /enum ClientMessage \{([\s\S]*?)\n\}/.exec(src)?.[1] ?? '';
  const out = new Map<string, string[]>();
  for (const m of body.matchAll(/^\s{4}([A-Z]\w*)\s*(?:\{([^}]*)\})?,?\s*$/gm)) {
    const fields = [...(m[2] ?? '').matchAll(/(\w+)\s*:/g)].map((f) => f[1]);
    out.set(m[1].toLowerCase(), fields);
  }
  return out;
}

/** The messages the UI sends: `FrameInput` of `frameSocket.ts` plus the literal ack. */
export function frameInputs(src: string): Map<string, string[]> {
  const union = /export type FrameInput =([\s\S]*?);\n/.exec(src)?.[1] ?? '';
  const out = new Map<string, string[]>();
  for (const m of union.matchAll(/\{\s*t:\s*'(\w+)'([^}]*)\}/g)) {
    const fields = [...m[2].matchAll(/;\s*(\w+)\??:/g)].map((f) => f[1]);
    out.set(m[1], fields);
  }
  for (const m of src.matchAll(/'\{"t":"(\w+)"\}'/g)) out.set(m[1], []);
  return out;
}

/** Top-level keys of the object literal that opens at `src[start]` (`{`), or null if it is not one. */
function objectKeys(src: string, start: number): string[] | null {
  if (src[start] !== '{') return null;
  const keys: string[] = [];
  let depth = 0;
  let piece = '';
  let quote = '';
  const flush = (): void => {
    const key = /^\s*(\w+)/.exec(piece)?.[1];
    if (piece.trim().startsWith('...')) throw new Error(`spread in invoke arguments: ${piece}`);
    if (key) keys.push(key);
    piece = '';
  };
  for (let i = start; i < src.length; i++) {
    const c = src[i];
    if (quote) {
      piece += c;
      if (c === '\\') piece += src[++i];
      else if (c === quote) quote = '';
      continue;
    }
    if (c === "'" || c === '"' || c === '`') quote = c;
    if ('{[('.includes(c)) {
      depth++;
      if (depth === 1) continue;
    } else if ('}])'.includes(c)) {
      depth--;
      if (depth === 0) {
        flush();
        return keys;
      }
    } else if (c === ',' && depth === 1) {
      flush();
      continue;
    }
    piece += c;
  }
  throw new Error('unterminated invoke arguments');
}

/** command -> the argument keys of each of its invoke() calls (null: not an object literal). */
export function invokeArgs(src: string): Map<string, (string[] | null)[]> {
  const out = new Map<string, (string[] | null)[]>();
  const re = /invoke\s*(?:<[^>]*>)?\(\s*'([a-z0-9_]+)'\s*(,\s*)?/g;
  for (const m of src.matchAll(re)) {
    const calls = out.get(m[1]) ?? [];
    const at = m.index + m[0].length;
    calls.push(m[2] ? objectKeys(src, at) : []);
    out.set(m[1], calls);
  }
  return out;
}

/** command -> its parameters the UI has to pass: camelCase name and whether it is optional. */
export function commandParams(src: string): Map<string, { name: string; optional: boolean }[]> {
  const out = new Map<string, { name: string; optional: boolean }[]>();
  const re =
    /#\[tauri::command[^\]]*\]\s*(?:pub(?:\([a-z]+\))?\s+)?(?:async\s+)?fn\s+([a-z0-9_]+)\s*(?:<[^>]*>)?\(([\s\S]*?)\)\s*(?:->|\{)/g;
  for (const m of src.matchAll(re)) {
    const params: { name: string; optional: boolean }[] = [];
    let depth = 0;
    let piece = '';
    const take = (): void => {
      const p = /^\s*(?:mut\s+)?(\w+)\s*:\s*([\s\S]*)$/.exec(piece);
      piece = '';
      // The runtime hands these in; the UI never passes them.
      if (!p || /\b(AppHandle|State|Window|WebviewWindow|Webview)\b/.test(p[2])) return;
      params.push({ name: camel(p[1]), optional: /^\s*Option\s*</.test(p[2]) });
    };
    for (const c of m[2]) {
      if ('<([{'.includes(c)) depth++;
      if ('>)]}'.includes(c)) depth--;
      if (c === ',' && depth === 0) take();
      else piece += c;
    }
    take();
    out.set(m[1], params);
  }
  return out;
}

const rustSources = (): string[] =>
  rustFilesIn(join(DESKTOP, 'src-tauri', 'src')).map((f) => readFileSync(f, 'utf-8'));

const uiNonTestSources = (): string[] =>
  uiSources(join(DESKTOP, 'ui', 'src'))
    .filter((f) => !/\.test\.ts$/.test(f))
    .map((f) => readFileSync(f, 'utf-8'));

describe('tauri IPC inventory: events, frame messages, arguments', () => {
  it('listens to exactly the events Rust emits', () => {
    const emitted = emittedEvents(rustSources());
    const listened = listenedEvents(uiNonTestSources());
    // An empty parse would make both differences below empty.
    expect(emitted.size).toBeGreaterThanOrEqual(14);
    expect(listened.size).toBeGreaterThanOrEqual(14);
    expect([...listened].filter((e) => !emitted.has(e)).sort()).toEqual([]);
    expect([...emitted].filter((e) => !listened.has(e)).sort()).toEqual([]);
  });

  it('sends the frame-socket messages `ClientMessage` takes, with its fields', () => {
    const rust = clientMessages(read('src-tauri', 'src', 'rdp_embedded', 'frame_ws.rs'));
    const ui = frameInputs(read('ui', 'src', 'lib', 'rdp', 'frameSocket.ts'));
    expect(rust.size).toBeGreaterThanOrEqual(7);
    expect(ui.size).toBeGreaterThanOrEqual(6);
    expect([...ui.keys()].filter((t) => !rust.has(t)).sort()).toEqual([]);
    expect([...rust.keys()].filter((t) => !ui.has(t)).sort()).toEqual(
      Object.keys(NEVER_SENT_BY_UI).sort(),
    );
    for (const [t, fields] of ui)
      expect([...fields].sort(), `fields of "${t}"`).toEqual([...(rust.get(t) ?? [])].sort());
  });

  it('passes each command the argument keys of its parameters', () => {
    const params = commandParams(
      COMMAND_SOURCES.map((p) => read('src-tauri', 'src', ...p)).join('\n'),
    );
    const calls = invokeArgs(read('ui', 'src', 'lib', 'bridge', 'index.ts'));
    expect(params.size).toBeGreaterThanOrEqual(30);
    expect(calls.size).toBeGreaterThanOrEqual(30);
    const wrong: string[] = [];
    for (const [cmd, all] of calls) {
      const want = params.get(cmd) ?? [];
      for (const keys of all) {
        if (keys === null) {
          if (!(cmd in ARGS_NOT_LITERAL)) wrong.push(`${cmd}: arguments are not an object literal`);
          continue;
        }
        const names = new Set(want.map((w) => w.name));
        for (const k of keys)
          if (!names.has(k)) wrong.push(`${cmd}: UI passes "${k}", Rust has no such parameter`);
        for (const w of want)
          if (!w.optional && !keys.includes(w.name))
            wrong.push(`${cmd}: UI omits required "${w.name}"`);
      }
    }
    expect(wrong).toEqual([]);
  });

  it('reads the bridge functions and who uses them (scanner self-test)', () => {
    const bridge =
      "export function a(): P {\n  return invoke<T>('cmd_a', { x });\n}\nexport async function b() {\n  await a();\n}\n";
    expect([...bridgeFunctions(bridge)]).toEqual([
      ['a', ['cmd_a']],
      ['b', []],
    ]);
    expect(
      [
        ...bridgeUses([
          "import { a, c as d } from '$lib/bridge';",
          "import * as bridge from '$lib/bridge';\nbridge\n  .e();",
          '// a comment on f\nfunction g() {}\nbridge.h();',
        ]),
      ].sort(),
    ).toEqual(['a', 'c', 'e']);
  });

  it('reports a name that exists on one side only (scanner self-test)', () => {
    expect(
      [
        ...emittedEvents(['const EVENT: &str = "a-b";\nx.emit(EVENT, p);\ny.emit_to(M, "c", p);']),
      ].sort(),
    ).toEqual(['a-b', 'c']);
    expect([
      ...emittedEvents(['x.emit("kept", p);\n#[cfg(test)]\nmod t { y.emit("test-only", p); }']),
    ]).toEqual(['kept']);
    expect(
      [...listenedEvents(["await listen<{ id: string }>('e-1', f); listen('e-2', g);"])].sort(),
    ).toEqual(['e-1', 'e-2']);
    const rust =
      'enum ClientMessage {\n    Ack,\n    Key {\n        code: u8,\n    },\n    Close,\n}\n';
    expect([...clientMessages(rust)]).toEqual([
      ['ack', []],
      ['key', ['code']],
      ['close', []],
    ]);
    const ts =
      "export type FrameInput =\n  | { t: 'key'; code: number }\n  | { t: 'cad' };\nsend('{\"t\":\"ack\"}');\n";
    expect([...frameInputs(ts)]).toEqual([
      ['key', ['code']],
      ['cad', []],
      ['ack', []],
    ]);
    expect(
      invokeArgs(
        "invoke('c', { a, b: f(1, { z: 2 }), 'x': 3 }); invoke<T>('d'); invoke('e', v);",
      ).get('c'),
    ).toEqual([['a', 'b']]);
    expect(invokeArgs("invoke('e', v);").get('e')).toEqual([null]);
    expect(invokeArgs("invoke<T>('d');").get('d')).toEqual([[]]);
    const rs =
      '#[tauri::command]\nasync fn go(app: tauri::AppHandle, host_name: String, port: Option<u16>) -> R {}';
    expect(commandParams(rs).get('go')).toEqual([
      { name: 'hostName', optional: false },
      { name: 'port', optional: true },
    ]);
  });
});
