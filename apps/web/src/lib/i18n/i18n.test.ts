// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/// <reference types="node" />

import { describe, it, expect, vi, afterEach } from 'vitest';
import { readFileSync, readdirSync, statSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';
import { translations } from './dictionaries';

// src/lib/i18n -> src
const SRC_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
// Keys assembled at runtime from a suffix (t(`hook.event.${x}`)); grep can't see them.
const DYNAMIC_PREFIXES = ['hook.event.'];

// Test files quote keys too (to assert on them): they must not keep a dead key alive.
function collectUsedStrings(dir: string, acc: Set<string>, pattern: RegExp): void {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) collectUsedStrings(full, acc, pattern);
    else if (
      (entry.endsWith('.svelte') || entry.endsWith('.ts')) &&
      entry !== 'dictionaries.ts' &&
      !entry.endsWith('.test.ts')
    ) {
      for (const m of readFileSync(full, 'utf8').matchAll(pattern)) acc.add(m[1]);
    }
  }
}

// Any quoted word: a key may also sit in a table (labelKey: 'page.x'), not only in t('…').
const QUOTED = /['"`]([a-zA-Z][a-zA-Z0-9._-]*)['"`]/g;
// Only the literal first argument of t('…') / $t('…'): what the code asks the dictionary for.
const T_CALL = /(?<![\w.])\$?t\(\s*['"`]([a-zA-Z][a-zA-Z0-9._-]*)['"`]/g;

describe('dictionary parity', () => {
  it('de and en dictionaries have exactly the same keys', () => {
    const deKeys = new Set(Object.keys(translations.de));
    const enKeys = new Set(Object.keys(translations.en));
    const missingInEn = [...deKeys].filter((k) => !enKeys.has(k)).sort();
    const missingInDe = [...enKeys].filter((k) => !deKeys.has(k)).sort();
    expect(missingInEn).toEqual([]);
    expect(missingInDe).toEqual([]);
  });

  // Guards against re-accumulating dead keys from the 1:1 frontend port (2.53).
  it('has no unused translation keys', () => {
    const used = new Set<string>();
    collectUsedStrings(SRC_DIR, used, QUOTED);
    const dead = Object.keys(translations.de).filter(
      (k) => !used.has(k) && !DYNAMIC_PREFIXES.some((p) => k.startsWith(p)),
    );
    expect(dead).toEqual([]);
  });

  it('has every key the code asks for', () => {
    const asked = new Set<string>();
    collectUsedStrings(SRC_DIR, asked, T_CALL);
    expect(asked.size, 'no t(...) call found: the pattern is stale').toBeGreaterThan(100);
    const missing = [...asked].filter((k) => !(k in translations.de) || !(k in translations.en));
    expect(missing.sort()).toEqual([]);
  });
});

// R-0720: without a stored choice only a German browser gets German, every other one English.
describe('language without a stored choice', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.resetModules();
  });

  it.each([
    ['de-AT', 'de'],
    ['en-GB', 'en'],
    ['fr-FR', 'en'],
    ['', 'en'],
  ])('%s gets %s', async (browser, expected) => {
    vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => undefined });
    vi.stubGlobal('navigator', { language: browser });
    vi.resetModules();
    const { language } = await import('./index');
    let got = '';
    language.subscribe((l) => (got = l))();
    expect(got).toBe(expected);
  });
});
