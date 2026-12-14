// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The hooks page shows each hook's type, its triggers and an "active" switch. The switch sends
// the chosen state and follows the server's answer; after a failed toggle it shows the old state
// again. An empty list shows the empty state, and "+ Hook" opens the dialog.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const confirmMock = vi.hoisted(() => vi.fn(() => Promise.resolve(true)));
vi.mock('$lib/components/ui/ConfirmDialog.svelte', () => ({ confirmDialog: confirmMock }));
import { render, cleanup, fireEvent, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { get } from 'svelte/store';

import Hooks from './Hooks.svelte';
import { language } from '$lib/i18n';
import { hooks } from '$lib/stores/hooks';
import type { Hook } from '$lib/api/types';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

let list: Hook[];
let toggleOk: boolean;
// What the server answers for `enabled`; null echoes the sent value.
let toggleAnswer: boolean | null;
let fetchMock: ReturnType<typeof vi.fn>;

let listFails = 0;
// Hook ids whose GET answers only when the test calls the stored function.
let heldGets: Map<string, () => void>;
// Held ids whose answer the client has parsed.
let parsedGets: Set<string>;

function fetchStub(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const path = String(input).split('?')[0];
  if (path === '/api/hooks' && init?.method !== 'POST') {
    // A failed load answers 500 as often as listFails says, then the list.
    if (listFails > 0) {
      listFails--;
      return Promise.resolve(json({ detail: 'boom' }, 500));
    }
    return Promise.resolve(json(list));
  }
  if (path === '/api/hooks' && init?.method === 'POST')
    return Promise.resolve(
      json({ ...hook('new', 'webhook', true), token: 'tok-new', trigger_port: 9444 }),
    );
  const rotate = path.match(/^\/api\/hooks\/([^/]+)\/rotate$/);
  if (rotate && init?.method === 'POST')
    return Promise.resolve(json({ token: 'tok-rotated', trigger_port: 9444 }));
  const one = path.match(/^\/api\/hooks\/([^/]+)$/);
  if (one && (init?.method ?? 'GET') === 'GET') {
    const detail = json({ ...list.find((x) => x.id === one[1])!, script: '' });
    if (!heldGets.has(one[1])) return Promise.resolve(detail);
    const parse = detail.json.bind(detail);
    detail.json = async () => {
      const body: unknown = await parse();
      parsedGets.add(one[1]);
      return body;
    };
    return new Promise((resolve) => heldGets.set(one[1], () => resolve(detail)));
  }
  if (one && init?.method === 'PUT') {
    if (!toggleOk) return Promise.resolve(json({ detail: 'nope' }, 400));
    const h = list.find((x) => x.id === one[1])!;
    const sent = JSON.parse(String(init.body)) as { enabled: boolean };
    return Promise.resolve(json({ ...h, script: '', enabled: toggleAnswer ?? sent.enabled }));
  }
  return Promise.resolve(json([]));
}

const hook = (id: string, type: Hook['hook_type'], enabled: boolean, extra: Partial<Hook> = {}) =>
  ({ id, name: `hook-${id}`, hook_type: type, enabled, ...extra }) as Hook;

function row(container: HTMLElement, name: string): HTMLElement {
  const tr = [...container.querySelectorAll<HTMLElement>('tbody tr')].find((r) =>
    r.textContent?.includes(name),
  );
  expect(tr, `no row ${name}`).toBeDefined();
  return tr as HTMLElement;
}

const callsTo = (suffix: string, method: string) =>
  fetchMock.mock.calls.filter(
    ([input, init]) => String(input).endsWith(suffix) && init?.method === method,
  ).length;

const toggleBodies = () =>
  fetchMock.mock.calls
    .filter(([input, init]) => /\/api\/hooks\/[^/]+$/.test(String(input)) && init?.method === 'PUT')
    .map(([, init]) => JSON.parse(String(init.body)) as { enabled: boolean });
const toggleCalls = () => toggleBodies().length;

// Waits until the client has parsed the released answer, then lets the page take it: a negative
// check before that point would pass with the answer still out.
async function settle(id: string) {
  await vi.waitFor(() => expect(parsedGets.has(id)).toBe(true), { timeout: 30_000 });
  for (let i = 0; i < 5; i++) await tick();
}

describe('Hooks page', () => {
  beforeEach(() => {
    language.set('de');
    // The store outlives a test: the previous test's list would be on screen before this test's
    // refresh lands, and that late refresh would mask a switch that kept its flipped state.
    hooks.reset();
    toggleOk = true;
    toggleAnswer = null;
    confirmMock.mockClear();
    fetchMock = vi.fn(fetchStub);
    vi.stubGlobal('fetch', fetchMock);
    listFails = 0;
    heldGets = new Map();
    parsedGets = new Set();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('shows type, triggers and the active switch per hook', async () => {
    list = [
      hook('a', 'webhook', true),
      hook('b', 'event', false, { event_triggers: ['server.created', 'user.deleted'] }),
    ];
    const { container, findByText } = render(Hooks);
    await findByText('hook-b');

    const a = within(row(container, 'hook-a'));
    expect(a.getByText('Webhook').closest('.pill-accent')).not.toBeNull();
    expect(a.getByRole('switch', { name: 'Aktiv' }).getAttribute('aria-checked')).toBe('true');
    expect(a.getByRole('button', { name: 'Token rotieren' })).toBeTruthy();

    const b = within(row(container, 'hook-b'));
    expect(b.getByText('Event').closest('.pill-warn')).not.toBeNull();
    expect(b.getByText('server.created')).toBeTruthy();
    expect(b.getByText('user.deleted')).toBeTruthy();
    expect(b.getByRole('switch', { name: 'Aktiv' }).getAttribute('aria-checked')).toBe('false');
    expect(b.queryByRole('button', { name: 'Token rotieren' })).toBeNull();
    expect(b.getByRole('button', { name: 'Löschen' })).toBeTruthy();
  });

  it('toggles a hook through the switch', async () => {
    list = [hook('a', 'schedule', false)];
    const { container, findByText } = render(Hooks);
    await findByText('hook-a');

    const sw = within(row(container, 'hook-a')).getByRole('switch');
    sw.focus();
    await fireEvent.click(sw);
    await vi.waitFor(() => expect(toggleCalls()).toBe(1), { timeout: 30_000 });
    // The switch flips itself on click, so its own state proves nothing: the store holds the
    // server's answer.
    await vi.waitFor(() => expect(get(hooks)[0].enabled).toBe(true), { timeout: 30_000 });
    await vi.waitFor(
      () =>
        expect(
          within(row(container, 'hook-a')).getByRole('switch').getAttribute('aria-checked'),
        ).toBe('true'),
      { timeout: 30_000 },
    );
    // The same element keeps the keyboard focus after the server's answer.
    // Let the toggle answer reach the store before checking the element.
    await fetchMock.mock.results.at(-1)!.value;
    await tick();
    await tick();
    expect(within(row(container, 'hook-a')).getByRole('switch')).toBe(sw);
    expect(document.activeElement).toBe(sw);
  });

  it('sends the state the switch shows after the click, even on a stale list', async () => {
    // The list says off, the server already says on (another tab switched it): a flip on the
    // server would turn the hook off although the user switched it on.
    list = [hook('a', 'schedule', false)];
    const { container, findByText } = render(Hooks);
    await findByText('hook-a');

    await fireEvent.click(within(row(container, 'hook-a')).getByRole('switch'));
    await vi.waitFor(() => expect(toggleCalls()).toBe(1), { timeout: 30_000 });
    expect(toggleBodies()).toEqual([{ enabled: true }]);
    expect(callsTo('/toggle', 'POST')).toBe(0);
  });

  it('takes the answer of the server, not the clicked state, into the store', async () => {
    list = [hook('a', 'schedule', false)];
    toggleAnswer = false; // the server still says "off", e.g. another tab flipped it back
    const { container, findByText } = render(Hooks);
    await findByText('hook-a');

    await fireEvent.click(within(row(container, 'hook-a')).getByRole('switch'));
    await vi.waitFor(() => expect(toggleCalls()).toBe(1), { timeout: 30_000 });
    await fetchMock.mock.results.at(-1)!.value;
    await tick();
    await tick();
    expect(get(hooks)[0].enabled).toBe(false);
  });

  it('asks before rotating a token and sends nothing when declined', async () => {
    list = [hook('a', 'webhook', true)];
    const view = render(Hooks);
    await view.findByText('hook-a');

    confirmMock.mockImplementationOnce(() => Promise.resolve(false));
    await fireEvent.click(view.getByRole('button', { name: 'Token rotieren' }));
    await vi.waitFor(() => expect(confirmMock).toHaveBeenCalledTimes(1), { timeout: 30_000 });
    await tick();
    expect(callsTo('/rotate', 'POST')).toBe(0);
    expect(view.queryByRole('dialog')).toBeNull();
  });

  it('asks before deleting a hook and sends nothing when declined', async () => {
    list = [hook('a', 'webhook', true)];
    const view = render(Hooks);
    await view.findByText('hook-a');

    confirmMock.mockImplementationOnce(() => Promise.resolve(false));
    await fireEvent.click(view.getByRole('button', { name: 'Löschen' }));
    await vi.waitFor(() => expect(confirmMock).toHaveBeenCalledTimes(1), { timeout: 30_000 });
    expect((confirmMock.mock.calls[0] as unknown[])[0]).toBe(
      'Hook \u201Ehook-a\u201C wirklich löschen?',
    );
    await tick();
    expect(callsTo('/api/hooks/a', 'DELETE')).toBe(0);
    expect(view.getByText('hook-a')).toBeTruthy();
  });

  it('shows the old state again after a failed toggle', async () => {
    list = [hook('a', 'schedule', true)];
    toggleOk = false;
    const { container, findByText } = render(Hooks);
    await findByText('hook-a');

    await fireEvent.click(within(row(container, 'hook-a')).getByRole('switch'));
    await vi.waitFor(() => expect(toggleCalls()).toBe(1), { timeout: 30_000 });
    await vi.waitFor(
      () =>
        expect(
          within(row(container, 'hook-a')).getByRole('switch').getAttribute('aria-checked'),
        ).toBe('true'),
      { timeout: 30_000 },
    );
  });

  it('shows a failed load with a retry instead of the empty state (R-2088)', async () => {
    list = [hook('a', 'webhook', true)];
    listFails = 1;
    const { findByRole, findByText, queryByText, getByRole } = render(Hooks);
    await findByRole('alert');
    expect(queryByText(/keine .* vorhanden/i)).toBeNull();
    await fireEvent.click(getByRole('button', { name: 'Erneut versuchen' }));
    await findByText('hook-a');
    expect(queryByText(/laden fehlgeschlagen/i)).toBeNull();
  });

  it('keeps the newer dialog when an earlier edit answers late', async () => {
    list = [hook('a', 'webhook', true), hook('b', 'webhook', true)];
    heldGets.set('a', () => {});
    const view = render(Hooks);
    await view.findByText('hook-b');
    const edit = (name: string) =>
      fireEvent.click(
        within(row(view.container, name)).getByRole('button', { name: 'Bearbeiten' }),
      );

    // Edit a is still loading when edit b is clicked and answers first.
    await edit('hook-a');
    await edit('hook-b');
    const dialog = await view.findByRole('dialog');
    const name = () =>
      (within(dialog).getByRole('textbox', { name: /Name/ }) as HTMLInputElement).value;
    expect(name()).toBe('hook-b');
    heldGets.get('a')!();
    await settle('a');
    expect(name()).toBe('hook-b');
  });

  it('keeps the create dialog when an edit answers after it opened', async () => {
    list = [hook('a', 'webhook', true)];
    heldGets.set('a', () => {});
    const view = render(Hooks);
    await view.findByText('hook-a');

    await fireEvent.click(
      within(row(view.container, 'hook-a')).getByRole('button', { name: 'Bearbeiten' }),
    );
    await fireEvent.click(view.getByRole('button', { name: '+ Hook' }));
    const dialog = await view.findByRole('dialog');
    expect(dialog.textContent).toContain('Neuer Hook');
    heldGets.get('a')!();
    await settle('a');
    expect(view.getByRole('dialog').textContent).toContain('Neuer Hook');
  });

  it('shows the empty state and opens the create dialog', async () => {
    list = [];
    const view = render(Hooks);
    await view.findByText('Keine Hooks vorhanden.');
    expect(view.container.querySelector('table')).toBeNull();

    await fireEvent.click(view.getByRole('button', { name: '+ Hook' }));
    const dialog = await view.findByRole('dialog');
    expect(dialog.textContent).toContain('Neuer Hook');
  });

  // The trigger port of the answer reaches the example in the token dialog, for a hook just
  // created and for a rotated token (R-1687).
  it('shows the trigger port of a rotated token in the example', async () => {
    list = [hook('a', 'webhook', true)];
    const view = render(Hooks);
    await view.findByText('hook-a');
    await fireEvent.click(view.getByRole('button', { name: 'Token rotieren' }));
    const dialog = await view.findByRole('dialog');
    const { hostname } = window.location;
    expect(dialog.querySelector('code')?.textContent).toContain(
      `https://${hostname}:9444/api/hooks/trigger`,
    );
    expect(dialog.textContent).toContain('tok-rotated');
  });

  it('shows the trigger port of a created hook in the example', async () => {
    list = [];
    const view = render(Hooks);
    await view.findByText('Keine Hooks vorhanden.');
    await fireEvent.click(view.getByRole('button', { name: '+ Hook' }));
    const form = await view.findByRole('dialog');
    await fireEvent.input(within(form).getByRole('textbox', { name: /Name/ }), {
      target: { value: 'new' },
    });
    await fireEvent.submit(form.querySelector('#hook-form') as HTMLFormElement);
    const { hostname } = window.location;
    await vi.waitFor(
      () => {
        const code = [...document.body.querySelectorAll('code')].find((c) =>
          c.textContent?.includes('curl'),
        );
        expect(code?.textContent).toContain(`https://${hostname}:9444/api/hooks/trigger`);
      },
      { timeout: 30_000 },
    );
    expect(document.body.textContent).toContain('tok-new');
  });
});
