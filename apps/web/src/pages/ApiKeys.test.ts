// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The API keys page lists the keys with their permission, shows the empty state for an empty
// list and opens the create dialog from the header.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const confirmMock = vi.hoisted(() => vi.fn((_msg: string) => Promise.resolve(false)));
vi.mock('$lib/components/ui/ConfirmDialog.svelte', () => ({ confirmDialog: confirmMock }));
import { render, cleanup, fireEvent, within } from '@testing-library/svelte';

import ApiKeys from './ApiKeys.svelte';
import { language } from '$lib/i18n';
import type { ApiKey } from '$lib/api/types';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

let list: ApiKey[];

let listFails = 0;

function fetchStub(input: RequestInfo | URL): Promise<Response> {
  const path = String(input).split('?')[0];
  if (path === '/api/api-keys') {
    // A failed load answers 500 as often as listFails says, then the list.
    if (listFails > 0) {
      listFails--;
      return Promise.resolve(json({ detail: 'boom' }, 500));
    }
    return Promise.resolve(json(list));
  }
  return Promise.resolve(json({ detail: 'unexpected' }, 404));
}

describe('ApiKeys page', () => {
  beforeEach(() => {
    language.set('de');
    vi.stubGlobal('fetch', vi.fn(fetchStub));
    listFails = 0;
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('lists the keys with their permission and a delete button each', async () => {
    list = [
      { id: 1, name: 'ci', permission: 'read_write', created_at: '2026-10-01T00:00:00Z' },
      { id: 2, name: 'grafana', permission: 'read', created_at: '2026-10-02T00:00:00Z' },
    ];
    const { container, findByText } = render(ApiKeys);
    await findByText('grafana');

    const rows = [...container.querySelectorAll<HTMLElement>('tbody tr')];
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText('Lesen & Schreiben').closest('.pill-ok')).not.toBeNull();
    expect(within(rows[1]).getByText('Nur lesen').closest('.pill-muted')).not.toBeNull();
    for (const r of rows) {
      expect(within(r).getByRole('button', { name: 'Löschen' })).toBeTruthy();
    }
  });

  it('names the key in the delete question', async () => {
    list = [{ id: 2, name: 'grafana', permission: 'read', created_at: '2026-10-02T00:00:00Z' }];
    confirmMock.mockClear();
    const { container, findByText } = render(ApiKeys);
    await findByText('grafana');

    const r = container.querySelector<HTMLElement>('tbody tr')!;
    await fireEvent.click(within(r).getByRole('button', { name: 'Löschen' }));
    await vi.waitFor(() => expect(confirmMock).toHaveBeenCalledTimes(1), { timeout: 30_000 });
    expect(confirmMock.mock.calls[0][0]).toBe('API-Key \u201Egrafana\u201C wirklich löschen?');
  });

  it('shows a failed load with a retry instead of the empty state (R-2088)', async () => {
    list = [{ id: 2, name: 'grafana', permission: 'read', created_at: '2026-10-02T00:00:00Z' }];
    listFails = 1;
    const { findByRole, findByText, queryByText, getByRole } = render(ApiKeys);
    await findByRole('alert');
    expect(queryByText(/keine .* vorhanden/i)).toBeNull();
    await fireEvent.click(getByRole('button', { name: 'Erneut versuchen' }));
    await findByText('grafana');
    expect(queryByText(/laden fehlgeschlagen/i)).toBeNull();
  });

  it('shows the empty state for an empty list', async () => {
    list = [];
    const { container, findByText } = render(ApiKeys);
    await findByText('Keine API-Keys vorhanden.');
    expect(container.querySelector('table')).toBeNull();
  });

  it('opens the create dialog from the header', async () => {
    list = [];
    const view = render(ApiKeys);
    await fireEvent.click(view.getByRole('button', { name: '+ API-Key' }));
    const dialog = await view.findByRole('dialog');
    expect(dialog.textContent).toContain('Neuer API-Key');
  });
});
