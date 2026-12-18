// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/// <reference types="node" />

// Every page names itself in an h1 and in the browser tab (R-2095).

import { describe, it, expect, afterEach } from 'vitest';
import { render, cleanup } from '@testing-library/svelte';
import { tick } from 'svelte';
import { readdirSync, readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';

import PageTitle from './PageTitle.svelte';
import { language } from '$lib/i18n';

const PAGES = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'pages');

afterEach(() => {
  cleanup();
  language.set('de');
});

describe('PageTitle', () => {
  it('shows the key as h1 and names the tab after it, in the current language', async () => {
    language.set('de');
    const view = render(PageTitle, { key: 'page.users.title' });
    expect(view.getByRole('heading', { level: 1 }).textContent).toBe('Benutzer');
    expect(document.title).toBe('Benutzer · AdminHelper');

    language.set('en');
    await tick();
    expect(view.getByRole('heading', { level: 1 }).textContent).toBe('Users');
    expect(document.title).toBe('Users · AdminHelper');
  });
});

describe('the pages', () => {
  // Login is outside the router and names itself (Login.test.ts).
  const pages = readdirSync(PAGES).filter((f) => f.endsWith('.svelte') && f !== 'Login.svelte');

  it('are all found', () => {
    expect(pages).toContain('Users.svelte');
    expect(pages.length).toBeGreaterThanOrEqual(8);
  });

  it.each(pages)('%s titles itself with PageTitle and has no second h1', (page) => {
    const src = readFileSync(join(PAGES, page), 'utf8');
    expect(src).toMatch(/<PageTitle key="page\.[\w.]+" \/>/);
    expect(src).not.toMatch(/<h1\b/);
    expect(src).not.toContain('class="page-title"');
  });
});
