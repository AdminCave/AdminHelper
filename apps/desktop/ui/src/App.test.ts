// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2064: a render error in the shell and a failed start each get a view with a way out, not a
// blank window.

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, cleanup, fireEvent } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { setLanguage } from '$lib/i18n';

const h = vi.hoisted(() => ({
  ready: null as unknown,
  needsLogin: null as unknown,
  loadError: null as unknown,
  context: null as unknown,
  hydrate: vi.fn(async () => {}),
  shellThrows: { on: true },
}));

vi.mock('$lib/stores/session', async () => {
  const { writable: w } = await import('svelte/store');
  h.ready = w(true);
  h.needsLogin = w(false);
  h.loadError = w<string | null>(null);
  return { ready: h.ready, needsLogin: h.needsLogin, loadError: h.loadError, hydrate: h.hydrate };
});
vi.mock('$lib/stores/workspace', async () => {
  const { writable: w } = await import('svelte/store');
  h.context = w(null);
  return { context: h.context };
});
vi.mock('./components/Picker.svelte', () => ({ default: () => {} }));
vi.mock('./components/Login.svelte', () => ({ default: () => {} }));
vi.mock('./components/ui/ConfirmDialog.svelte', () => ({ default: () => {} }));
vi.mock('./components/AppShell.svelte', () => ({
  default: () => {
    if (h.shellThrows.on) throw new Error('shell broke');
  },
}));

import App from './App.svelte';

function store<T>(s: unknown) {
  return s as ReturnType<typeof writable<T>>;
}

describe('App error views (R-2064)', () => {
  beforeEach(() => {
    setLanguage('de');
    store<boolean>(h.ready).set(true);
    store<string | null>(h.loadError).set(null);
    h.shellThrows.on = true;
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    h.hydrate.mockClear();
  });

  it('shows an error view with a way back instead of a blank window when the shell fails', async () => {
    const { container } = render(App);
    const view = container.querySelector('[data-error="app"]');
    expect(view?.textContent).toContain('shell broke');
    const again = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === 'Neu laden',
    );
    expect(again).toBeTruthy();
    h.shellThrows.on = false;
    await fireEvent.click(again!);
    expect(container.querySelector('[data-error="app"]')).toBeNull();
  });

  it('names a failed start and loads again on retry', async () => {
    store<string | null>(h.loadError).set('settings unreadable');
    const { container } = render(App);
    const view = container.querySelector('[data-error="load"]');
    expect(view?.textContent).toContain('settings unreadable');
    h.hydrate.mockClear();
    const retry = Array.from(view!.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === 'Erneut versuchen',
    );
    await fireEvent.click(retry!);
    expect(h.hydrate).toHaveBeenCalledOnce();
  });
});
