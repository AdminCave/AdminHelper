// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/// <reference types="node" />

// app.css still styles the old pages through global classes (.field, .btn, .tag …). In the
// bundle it comes after the component CSS, so a global rule that matches an element of the
// library wins at equal specificity: an FormField label in capitals, a second border around
// its input, a hover frame on a ghost button. jsdom loads no component <style>, but it does
// match selectors, so the test checks that no class-led global rule reaches the library.

import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { cleanup, render } from '@testing-library/svelte';
import { createRawSnippet } from 'svelte';
import { readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';
import { setLanguage } from '$lib/i18n';
import Button from './Button.svelte';
import Tag from './Tag.svelte';
import FormsHarness from './__fixtures__/FormsHarness.svelte';

const APP_CSS = readFileSync(
  join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'styles', 'app.css'),
  'utf-8',
);

// Top-level rules whose selector list starts with a class; pseudo-elements are cut,
// Element.matches() does not take them.
const RULES = [...APP_CSS.matchAll(/^(\.[^{@]*)\{([^}]*)\}/gm)].map((m) => ({
  text: m[0],
  selectors: m[1]
    .split(',')
    .map((s) => s.trim().replace(/::[a-z-]+/g, ''))
    .filter(Boolean),
}));

const text = (s: string) => createRawSnippet(() => ({ render: () => `<span>${s}</span>` }));

let sheet: HTMLStyleElement;

beforeAll(() => {
  setLanguage('de');
  sheet = document.createElement('style');
  sheet.textContent = RULES.filter((r) => /^\.(field|btn|tag)\b/.test(r.selectors[0] ?? ''))
    .map((r) => r.text)
    .join('\n');
  document.head.append(sheet);
});

afterAll(() => sheet.remove());
afterEach(() => cleanup());

function renderLibrary(): HTMLElement[] {
  const roots = [
    render(FormsHarness).container,
    ...(['primary', 'secondary', 'ghost', 'accent', 'danger'] as const).map(
      (variant) => render(Button, { variant, children: text('Los') }).container,
    ),
    render(Tag, { children: text('prod') }).container,
  ];
  return roots.flatMap((c) => [...c.querySelectorAll<HTMLElement>('*')]);
}

describe('ui library vs. global app.css', () => {
  it('found the global rules it guards against', () => {
    expect(RULES.some((r) => r.selectors.includes('.field input'))).toBe(true);
    expect(RULES.some((r) => r.selectors.includes('.btn'))).toBe(true);
    expect(RULES.some((r) => r.selectors.includes('.tag'))).toBe(true);
  });

  it('no class-led global rule matches an element of the library', () => {
    const hits: string[] = [];
    for (const el of renderLibrary())
      for (const { selectors } of RULES)
        for (const sel of selectors) {
          let match: boolean;
          try {
            match = el.matches(sel);
          } catch {
            continue; // a selector jsdom cannot parse cannot hit in the test either
          }
          if (match) hits.push(`${sel} -> <${el.tagName.toLowerCase()} class="${el.className}">`);
        }
    expect(hits).toEqual([]);
  });

  // Delete and confirm buttons of the old pages carry class="btn danger"; without a rule they
  // looked like any other button (R-2067).
  it('.btn.danger has its rule, with the tokens of the library danger button', () => {
    const rule = (sel: string) => RULES.find((r) => r.selectors.includes(sel))?.text ?? '';
    const base = rule('.btn.danger');
    expect(base).toContain('var(--danger-bg)');
    expect(base).toContain('var(--danger-border)');
    expect(base).toMatch(/color:\s*var\(--danger\)/);
    expect(rule('.btn.danger:hover:not(:disabled)')).toMatch(/border-color:\s*var\(--danger\)/);
  });

  // Without a height WebKitGTK draws a sideways bar thick enough to hide a table row.
  it('the scrollbar rule sets the height of a sideways bar beside the width', () => {
    const bar = /^::-webkit-scrollbar\s*\{([^}]*)\}/m.exec(APP_CSS)?.[1] ?? '';
    expect(bar).toMatch(/width:\s*6px/);
    expect(bar).toMatch(/height:\s*6px/);
  });

  it('a FormField label keeps its own case under the global field rule', () => {
    const { getByText } = render(FormsHarness);
    const field = getByText('Farbe').closest('div')!;
    expect(getComputedStyle(field).textTransform).not.toBe('uppercase');
  });
});

// Every selector of app.css, inside @media blocks too.
const ALL_SELECTORS = [...APP_CSS.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{};]+)\{/g)]
  .flatMap((m) => m[1].split(','))
  .map((s) => s.trim())
  .filter((s) => s.startsWith('.'));

const source = (rel: string) =>
  readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', rel), 'utf-8');

// Global rules on short class names reached into scoped components: a canvas with class
// "hidden" lost its size, a skeleton block with class "card" got a hover frame (R-2072).
describe('global app.css leaves short scoped class names alone', () => {
  it('found the selectors it checks', () => {
    expect(ALL_SELECTORS).toContain('.btn');
    expect(ALL_SELECTORS).toContain('.content-section.hidden');
  });

  it.each(['chip', 'list', 'card', 'status', 'editor', 'editor-backdrop', 'hidden'])(
    'has no rule led by .%s',
    (name) => {
      const lead = new RegExp(`^\\.${name}(?![\\w-])`);
      expect(ALL_SELECTORS.filter((s) => lead.test(s))).toEqual([]);
    },
  );

  it('no global rule matches a scoped canvas.hidden or a skeleton .card', () => {
    const host = document.createElement('div');
    host.innerHTML =
      '<div class="rdp-view"><canvas class="hidden"></canvas></div>' +
      '<div class="mon-skeleton-block card"></div>';
    document.body.append(host);
    const hits: string[] = [];
    for (const el of host.querySelectorAll('canvas, .card'))
      for (const sel of ALL_SELECTORS) {
        let match: boolean;
        try {
          match = el.matches(sel.replace(/::?[a-z-]+(\([^)]*\))?/g, ''));
        } catch {
          continue;
        }
        if (match) hits.push(sel);
      }
    host.remove();
    expect(hits).toEqual([]);
  });

  it.each(['infra/ServerConnectionModal.svelte', 'infra/TunnelModal.svelte'])(
    '%s shows the name preview in its own case under the global field rule',
    (rel) => {
      const style = source(rel).split('<style>')[1] ?? '';
      const hint = /\.field-hint\s*\{([^}]*)\}/.exec(style)?.[1] ?? '';
      expect(hint).toMatch(/text-transform:\s*none/);
      expect(hint).toMatch(/letter-spacing:\s*normal/);
    },
  );
});
