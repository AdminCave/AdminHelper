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
