// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/// <reference types="node" />

/**
 * Method and path of every client call vs. the server's OpenAPI snapshot.
 *
 * The other two contract tests compare response shapes. Nothing compared where the
 * client sends its requests: a renamed route kept every unit test (they mock http)
 * and every Playwright spec (the mocks answer any path they were given) green, and
 * failed only against the real server. This test reads the `http.get/post/put/patch/del`
 * calls of the API modules with the TypeScript compiler API and holds each one
 * against `paths` of apps/server/tests/openapi.snapshot.json.
 *
 * Path parameters match as wildcards (`${id}` vs `{hook_id}`); a placeholder glued to
 * a word is a query suffix and dropped.
 */

import { describe, it, expect } from 'vitest';
import { readdirSync, readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';
import ts from 'typescript';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, '..', '..', '..', '..', '..');
const SNAPSHOT = join(ROOT, 'apps', 'server', 'tests', 'openapi.snapshot.json');

const METHODS: Record<string, string> = {
  get: 'get',
  post: 'post',
  put: 'put',
  patch: 'patch',
  del: 'delete',
};

interface Call {
  method: string;
  path: string;
  where: string;
}

/** The request path of a call argument as a pattern with `{}` for each path parameter. */
function pathPattern(arg: ts.Expression): string | undefined {
  if (ts.isStringLiteral(arg) || ts.isNoSubstitutionTemplateLiteral(arg)) return arg.text;
  if (!ts.isTemplateExpression(arg)) return undefined;
  let out = arg.head.text;
  for (const span of arg.templateSpans) {
    // `/hooks/${id}` is a parameter; `/audit${query}` is a query suffix.
    if (out.endsWith('/')) out += '{}';
    out += span.literal.text;
  }
  return out;
}

function calls(source: string, file: string): Call[] {
  const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true);
  const found: Call[] = [];
  const visit = (node: ts.Node): void => {
    if (
      ts.isCallExpression(node) &&
      ts.isPropertyAccessExpression(node.expression) &&
      ts.isIdentifier(node.expression.expression) &&
      node.expression.expression.text === 'http' &&
      node.expression.name.text in METHODS &&
      node.arguments.length > 0
    ) {
      const path = pathPattern(node.arguments[0]);
      const line = sf.getLineAndCharacterOfPosition(node.getStart()).line + 1;
      found.push({
        method: METHODS[node.expression.name.text],
        path: path ?? '<not a literal>',
        where: `${file}:${line}`,
      });
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

const spec = JSON.parse(readFileSync(SNAPSHOT, 'utf-8')) as {
  paths: Record<string, Record<string, unknown>>;
};

const operations = new Set(
  Object.entries(spec.paths).flatMap(([path, ops]) =>
    Object.keys(ops).map((m) => `${m} ${path.replace(/\{[^}]*\}/g, '{}')}`),
  ),
);

function unknownCalls(found: Call[]): string[] {
  return found
    .filter((c) => !operations.has(`${c.method} ${c.path}`))
    .map((c) => `${c.method.toUpperCase()} ${c.path} (${c.where})`);
}

describe('API client calls vs. the server OpenAPI snapshot', () => {
  const found = readdirSync(HERE)
    .filter((f) => f.endsWith('.ts') && !f.endsWith('.test.ts') && f !== 'types.ts')
    .flatMap((f) => calls(readFileSync(join(HERE, f), 'utf-8'), f));

  it('sends every call to a method and path the server declares', () => {
    expect(unknownCalls(found)).toEqual([]);
    // A scanner that stops finding calls would pass the check above with nothing.
    expect(found.length).toBeGreaterThanOrEqual(35);
  });

  it('reads parameters, query suffixes and the method name', () => {
    const src = [
      "http.get('/api/users');",
      'http.del<void>(`/api/hooks/${encodeURIComponent(id)}`);',
      'http.post(`/api/hooks/${id}/toggle`, {});',
      "http.get(`/api/audit${query ? '?' + query : ''}`);",
    ].join('\n');
    expect(calls(src, 'x.ts').map((c) => `${c.method} ${c.path}`)).toEqual([
      'get /api/users',
      'delete /api/hooks/{}',
      'post /api/hooks/{}/toggle',
      'get /api/audit',
    ]);
  });

  it('reports a path or method the server does not declare', () => {
    const src = "http.get('/api/nope'); http.put('/api/hooks');";
    expect(unknownCalls(calls(src, 'x.ts')).map((s) => s.split(' (')[0])).toEqual([
      'GET /api/nope',
      'PUT /api/hooks',
    ]);
  });
});
