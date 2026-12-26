// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// A misspelled custom property does not fail anywhere: var() falls back to the
// browser default and the page just looks wrong. These tests pin the DS token set
// of app.css (AdminCave/DesignSystem@244e890) and the old AH names that alias it.
import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';

const HERE = dirname(fileURLToPath(import.meta.url));
const CSS = readFileSync(join(HERE, 'app.css'), 'utf-8');

function block(selector: string): Map<string, string> {
  const start = CSS.indexOf(`${selector} {`);
  expect(start, `${selector} block`).toBeGreaterThanOrEqual(0);
  const body = CSS.slice(start, CSS.indexOf('\n}', start));
  const decls = new Map<string, string>();
  for (const m of body.matchAll(/^\s*(--[a-z0-9-]+):\s*([^;]+);/gm)) decls.set(m[1], m[2].trim());
  return decls;
}

const dark = block(':root');
const light = block(":root[data-theme='light']");

// Tokens whose value differs between the themes: both blocks must set them.
const THEMED = [
  '--bg',
  '--bg-subtle',
  '--surface',
  '--surface-raised',
  '--surface-inset',
  '--surface-hover',
  '--surface-active',
  '--border',
  '--border-strong',
  '--border-faint',
  '--text',
  '--text-strong',
  '--text-muted',
  '--text-subtle',
  '--text-inverse',
  '--accent',
  '--accent-hover',
  '--accent-muted',
  '--accent-border',
  '--link',
  '--fill-solid',
  '--fill-solid-hover',
  '--fill-solid-text',
  ...['success', 'warning', 'danger', 'info'].flatMap((s) => [
    `--${s}`,
    `--${s}-bg`,
    `--${s}-border`,
  ]),
  '--shadow-sm',
  '--shadow-md',
  '--shadow-lg',
  '--shadow-pop',
  '--ring',
];

// Theme-independent tokens: set once in :root, inherited by the light theme.
const SHARED = [
  '--ring-width',
  '--ring-shadow',
  ...['xs', 'sm', 'md', 'lg', 'xl', '2xl', 'pill', 'field'].map((r) => `--radius-${r}`),
  ...['instant', 'fast', 'base', 'slow'].map((d) => `--dur-${d}`),
  '--ease-out',
  '--ease-in-out',
  '--ease-standard',
  ...[1, 2, 3, 4, 5, 6, 8, 10, 12, 16].map((n) => `--space-${n}`),
];

const ALIASES = [
  '--bg-surface',
  '--bg-elevated',
  '--bg-sidebar',
  '--bg-panel',
  '--bg-input',
  '--border-hover',
  '--hover',
  '--text-faint',
  '--accent-bg',
  '--green',
  '--shadow',
  ...[1, 2, 3, 4, 5, 6, 7].map((n) => `--sp-${n}`),
];

describe('app.css design tokens', () => {
  it.each(THEMED)('%s is set in the dark and the light block', (name) => {
    expect(dark.has(name), `:root ${name}`).toBe(true);
    expect(light.has(name), `light ${name}`).toBe(true);
  });

  it.each(SHARED)('%s is set in :root', (name) => {
    expect(dark.has(name)).toBe(true);
  });

  it.each(ALIASES)('old name %s aliases a defined DS token', (name) => {
    const m = /^var\((--[a-z0-9-]+)\)$/.exec(dark.get(name) ?? '');
    expect(m, `${name} = ${dark.get(name)}`).not.toBeNull();
    expect(dark.has(m![1]), `${name} -> ${m![1]}`).toBe(true);
    expect(ALIASES).not.toContain(m![1]);
  });

  it('the light block overrides no alias, so aliases follow the theme', () => {
    for (const name of ALIASES) expect(light.has(name), name).toBe(false);
  });

  it('every var() inside the token blocks points at a token of :root', () => {
    for (const decls of [dark, light])
      for (const [name, value] of decls)
        for (const ref of value.matchAll(/var\((--[a-z0-9-]+)\)/g))
          expect(dark.has(ref[1]), `${name} -> ${ref[1]}`).toBe(true);
  });

  it('reduced motion zeroes every duration', () => {
    const media = /@media \(prefers-reduced-motion: reduce\) \{\s*:root \{([^}]*)\}/.exec(CSS);
    expect(media).not.toBeNull();
    for (const d of ['instant', 'fast', 'base', 'slow'])
      expect(media![1]).toMatch(new RegExp(`--dur-${d}: 0ms;`));
  });

  it('focus-visible draws the DS ring as outline without beating page rules', () => {
    // An outline survives class rules that set their own box-shadow.
    expect(CSS).toMatch(
      /:where\(:focus-visible\) \{[^}]*outline: var\(--ring-width\) solid var\(--ring\);/,
    );
  });
});

// Every source file under src/ except tests: a style block or a style: directive may
// declare a property, any of them may use one.
function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name);
    if (e.isDirectory()) return sources(p);
    return /\.(css|svelte|ts)$/.test(e.name) && !/\.test\.ts$/.test(e.name) ? [p] : [];
  });
}

const SRC = join(HERE, '..');
const inMockups = (file: string) => /[\\/]mockups[\\/]/.test(file);

/** What each file declares and uses: a custom property is declared as `--x:` or `style:--x`. */
function scanTokens(text: string): { declared: string[]; used: string[] } {
  const declared: string[] = [];
  for (const re of [/(?<![\w-])(--[\w-]+)\s*:/g, /style:(--[\w-]+)/g])
    for (const m of text.matchAll(re)) declared.push(m[1]);
  return { declared, used: [...text.matchAll(/var\(\s*(--[\w-]+)/g)].map((m) => m[1]) };
}

describe('custom property uses under src/', () => {
  it('every var() names a property declared by the app, a mockup also by a mockup', () => {
    // Mockups are throw-away pages: a property only a mockup declares must not make a
    // product component pass, so the product set is built without them.
    const product = new Set<string>();
    const mockup = new Set<string>();
    const used = new Map<string, { file: string; mockup: boolean }>();
    for (const file of sources(SRC)) {
      const { declared, used: uses } = scanTokens(readFileSync(file, 'utf-8'));
      const m = inMockups(file);
      for (const name of declared) (m ? mockup : product).add(name);
      for (const name of uses) {
        const prev = used.get(name);
        // A name used by a product file is checked against the product set even if a mockup uses it too.
        if (!prev || (prev.mockup && !m))
          used.set(name, { file: file.slice(HERE.length - 'styles'.length), mockup: m });
      }
    }
    // A pattern that stops matching would leave the check empty and green.
    expect(used.size).toBeGreaterThan(80);
    expect(product.size).toBeGreaterThan(80);
    const missing = [...used]
      .filter(([name, u]) => !(product.has(name) || (u.mockup && mockup.has(name))))
      .map(([n, u]) => `${n} (${u.file})`);
    expect(missing).toEqual([]);
  });

  it('reads declarations and uses the way the check needs', () => {
    const { declared, used } = scanTokens(
      '.a { --made-up-prop: 1; color: var(--made-up-use); } <i style:--inline="x">',
    );
    expect(declared).toEqual(['--made-up-prop', '--inline']);
    expect(used).toEqual(['--made-up-use']);
  });
});

// WCAG 2.x relative luminance of a #rrggbb colour, and the contrast ratio of two of them.
function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

function hex(value: string | undefined): string {
  expect(value, 'a #rrggbb token').toMatch(/^#[0-9a-f]{6}$/i);
  return value as string;
}

// Body text needs 4.5:1 (WCAG 1.4.3): the subtle text and the light warning text read as
// hints on every plain surface they are put on, and fell short (R-2567). The values are those
// of the web frontend.
describe('text contrast of the tokens (R-2567)', () => {
  const surfaces = ['--bg', '--bg-subtle', '--surface', '--surface-raised', '--surface-inset'];
  it.each([
    ['dark', '--text-subtle'],
    ['light', '--text-subtle'],
    ['light', '--warning'],
  ])('%s %s reaches 4.5:1 on every surface', (theme, token) => {
    const set = theme === 'dark' ? dark : light;
    const fg = hex(set.get(token) ?? dark.get(token));
    for (const surface of surfaces) {
      const bg = set.get(surface) === '#fff' ? '#ffffff' : hex(set.get(surface));
      expect(contrast(fg, bg), `${token} on ${surface}`).toBeGreaterThanOrEqual(4.5);
    }
  });
});
