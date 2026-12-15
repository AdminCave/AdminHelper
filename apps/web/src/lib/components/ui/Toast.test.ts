// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// A toast names its kind for a screen reader, not only by the colour of its dot, and an error
// is announced at once through an alert region (R-2089).

import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { render, cleanup, screen, fireEvent } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { tick } from 'svelte';

import Toast from './Toast.svelte';
import { toasts, showToast, dismissToast } from '$lib/stores/notifications';
import { language } from '$lib/i18n';

beforeEach(() => {
  language.set('de');
  for (const x of get(toasts)) dismissToast(x.id);
});

afterEach(() => {
  cleanup();
  for (const x of get(toasts)) dismissToast(x.id);
});

describe('Toast', () => {
  it('puts an error into the alert region and names its kind', async () => {
    render(Toast);
    showToast('boom', 'error');
    showToast('saved', 'success');
    await tick();

    const alert = screen.getByRole('alert');
    expect(alert.textContent?.replace(/\s+/g, ' ').trim()).toBe('Fehler: boom');
  });

  it('keeps a success out of the alert region and names its kind', async () => {
    const { container } = render(Toast);
    showToast('saved', 'success');
    showToast('note', 'info');
    await tick();

    expect(screen.getByRole('alert').textContent?.trim()).toBe('');
    const polite = container.querySelector('[aria-live="polite"]') as HTMLElement;
    const texts = [...polite.querySelectorAll('button')].map((b) =>
      b.textContent?.replace(/\s+/g, ' ').trim(),
    );
    expect(texts).toEqual(['Erfolg: saved', 'Hinweis: note']);
  });

  it('dismisses a toast on click', async () => {
    render(Toast);
    showToast('boom', 'error');
    await tick();
    await fireEvent.click(screen.getByRole('button', { name: /boom/ }));
    expect(get(toasts)).toEqual([]);
  });
});
