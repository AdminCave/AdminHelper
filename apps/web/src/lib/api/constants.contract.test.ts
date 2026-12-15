// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/// <reference types="node" />

/**
 * Values the web client mirrors from the server, held against the server's source.
 *
 * The hook events of the form, the fields of the FRP supervisor status and the logo size
 * limit are copies: a server change left them silently behind, with every unit test green
 * because those mock the server. This test reads the server side from its source and the
 * OpenAPI snapshot, as client.paths.contract.test.ts does for the routes.
 */

import { describe, it, expect } from 'vitest';
import { readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';
import ts from 'typescript';

import { HOOK_EVENTS } from '$lib/utils/hooks';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, '..', '..', '..', '..', '..');
const WEB_SRC = join(HERE, '..', '..');
const read = (...parts: string[]) => readFileSync(join(...parts), 'utf8');

/** The string items of the Python list `name = [ ... ]`. */
function pythonStringList(src: string, name: string): string[] {
  const m = src.match(new RegExp(`^${name} = \\[([^\\]]*)\\]`, 'm'));
  expect(m, `no list ${name}`).not.toBeNull();
  return [...m![1].matchAll(/"([^"]+)"/g)].map((x) => x[1]);
}

/** The value of `name = <int> * <int> ...`, a product of integer literals and nothing else. */
function intProduct(src: string, pattern: RegExp): number {
  const m = src.match(pattern);
  expect(m, `no match for ${pattern}`).not.toBeNull();
  const factors = m![1].split('*').map((f) => f.trim());
  for (const f of factors) expect(f, `not an integer literal: ${m![1]}`).toMatch(/^\d+$/);
  return factors.reduce((acc, f) => acc * Number(f), 1);
}

/** Member names of an exported TypeScript interface, each with whether its type allows null. */
function interfaceMembers(src: string, name: string): Record<string, boolean> {
  const file = ts.createSourceFile('x.ts', src, ts.ScriptTarget.Latest, true);
  const decl = file.statements.find(
    (s): s is ts.InterfaceDeclaration => ts.isInterfaceDeclaration(s) && s.name.text === name,
  );
  expect(decl, `no interface ${name}`).toBeDefined();
  const out: Record<string, boolean> = {};
  for (const m of decl!.members) {
    if (!ts.isPropertySignature(m) || !m.type) continue;
    const t = m.type;
    out[m.name.getText(file)] =
      ts.isUnionTypeNode(t) &&
      t.types.some((u) => ts.isLiteralTypeNode(u) && u.literal.kind === ts.SyntaxKind.NullKeyword);
  }
  return out;
}

interface JsonSchema {
  properties: Record<string, { anyOf?: { type?: string }[]; type?: string }>;
}

describe('values the client mirrors from the server', () => {
  it('offers exactly the hook events the server accepts', () => {
    const server = pythonStringList(
      read(ROOT, 'apps', 'server', 'app', 'modules', 'hooks', 'schemas.py'),
      'VALID_EVENTS',
    );
    // A list the reader no longer finds would compare two empty lists.
    expect(server.length).toBeGreaterThanOrEqual(10);
    expect([...HOOK_EVENTS].sort()).toEqual([...server].sort());
  });

  it('reads the FRP supervisor status with the fields and nullability of the server', () => {
    const snapshot = JSON.parse(read(ROOT, 'apps', 'server', 'tests', 'openapi.snapshot.json')) as {
      components: { schemas: Record<string, JsonSchema> };
    };
    const schema = snapshot.components.schemas.FrpSupervisorStatus;
    expect(schema, 'no FrpSupervisorStatus in the snapshot').toBeDefined();
    const server = Object.fromEntries(
      Object.entries(schema.properties).map(([k, p]) => [
        k,
        (p.anyOf ?? []).some((a) => a.type === 'null'),
      ]),
    );
    expect(interfaceMembers(read(WEB_SRC, 'lib', 'api', 'frp.ts'), 'FrpSupervisorStatus')).toEqual(
      server,
    );
  });

  it('rejects a logo at the size limit of the server', () => {
    const server = intProduct(
      read(ROOT, 'apps', 'server', 'app', 'modules', 'notifications', 'schemas.py'),
      /^LOGO_MAX_BYTES = (.+)$/m,
    );
    const web = intProduct(
      read(WEB_SRC, 'pages', 'Notifications.svelte'),
      /const LOGO_MAX_BYTES = (.+);/,
    );
    expect(web).toBe(server);
  });
});

describe('the readers', () => {
  it('read a Python list, an integer product and an interface', () => {
    expect(pythonStringList('X = [\n    "a.b",\n    "c",\n]\n', 'X')).toEqual(['a.b', 'c']);
    expect(intProduct('N = 200 * 1024\n', /^N = (.+)$/m)).toBe(204800);
    expect(
      interfaceMembers('export interface S { a: string; b: string | null; c: number }', 'S'),
    ).toEqual({ a: false, b: true, c: false });
  });
});
