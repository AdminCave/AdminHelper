// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect } from 'vitest';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

// Source-text test (jsdom lays nothing out, so the CSS is read as text): in the terminal, settings
// and connections components a font size comes from a --text-* token and a colour from a theme
// token, so the light theme and the type scale reach them (R-2204).
const ROOT = join(__dirname, '..', 'components');
const DIRS = ['terminal', 'settings', 'connections'];

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return path.endsWith('.svelte') ? [path] : [];
  });
}

const files = DIRS.flatMap((d) => sources(join(ROOT, d)));

// A literal that stays by intent: file -> why. Empty on purpose; add one only with a reason.
const ALLOWED_LITERALS: Record<string, string> = {};

const PX_FONT = /font-size:\s*[0-9.]+px/;
const COLOUR_LITERAL = /#[0-9a-fA-F]{3,8}\b|\brgba?\(/;

describe('design tokens in terminal, settings and connections (R-2204)', () => {
  it('finds the component files', () => {
    expect(files.length).toBeGreaterThan(20);
  });

  it('uses no px font-size', () => {
    const bad = files.filter((f) => PX_FONT.test(readFileSync(f, 'utf8')));
    expect(bad).toEqual([]);
  });

  it('uses no hex or rgb colour literal outside the allowed list', () => {
    const bad = files
      .filter((f) => !(f.slice(ROOT.length + 1) in ALLOWED_LITERALS))
      .filter((f) => COLOUR_LITERAL.test(readFileSync(f, 'utf8')));
    expect(bad).toEqual([]);
  });
});

// Layers (R-2068): everything over the page takes a --z-* token, and the tokens keep their
// order. The RDP full screen had 1000 and covered dialogs, toasts and questions.
const SRC = join(__dirname, '..');
const APP_CSS = readFileSync(join(__dirname, 'app.css'), 'utf8');

function allSources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === 'mockups' ? [] : allSources(path);
    return /\.(svelte|css)$/.test(path) ? [path] : [];
  });
}

function layer(name: string): number {
  const m = APP_CSS.match(new RegExp(`--z-${name}:\\s*(\\d+);`));
  expect(m, `--z-${name}`).not.toBeNull();
  return Number(m![1]);
}

describe('layers over the app (R-2068)', () => {
  const ORDER = [
    'fullscreen',
    'dialog',
    'dialog-top',
    'menu',
    'toast',
    'login',
    'confirm',
    'notifications',
  ];

  it('orders the layer tokens: full screen < dialog < menu < toast < login < question < bell', () => {
    const values = ORDER.map(layer);
    for (let i = 1; i < values.length; i++)
      expect(values[i], `${ORDER[i - 1]} < ${ORDER[i]}`).toBeGreaterThan(values[i - 1]);
  });

  it('a literal z-index stays inside its page, under the full screen', () => {
    const top = layer('fullscreen');
    const over: string[] = [];
    for (const file of allSources(SRC))
      for (const m of readFileSync(file, 'utf8').matchAll(/z-index:\s*(\d+)\s*;/g))
        if (Number(m[1]) >= top) over.push(`${file.slice(SRC.length + 1)}: ${m[0]}`);
    expect(over).toEqual([]);
  });

  it('the RDP full screen takes its token', () => {
    const rdp = readFileSync(join(ROOT, 'terminal', 'RdpSession.svelte'), 'utf8');
    expect(rdp).toMatch(/\.rdp\.fullscreen\s*\{[^}]*z-index:\s*var\(--z-fullscreen\)/);
  });
});
