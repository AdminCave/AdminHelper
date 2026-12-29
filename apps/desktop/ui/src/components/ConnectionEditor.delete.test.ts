// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// "Delete" in the connection editor asks first (R-0661): it removes the connection, in server
// mode on the server, and a stored RDP password. confirmDialog is mocked here, but for the
// Escape tests: those put the real question over the editor, as App's layer does, and an Escape
// must not close the editor under it.

import { describe, it, expect, vi, beforeAll, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';
import { get } from 'svelte/store';
import { setLanguage, tNow } from '$lib/i18n';
import type { Connection } from '$lib/bridge/types';

const h = vi.hoisted(() => ({
  remove: vi.fn(async (_id: string) => undefined),
  deletePassword: vi.fn(async (_connection: Connection) => undefined),
  confirmDialog: vi.fn(
    async (_message: string, _opts?: { confirmLabel?: string }): Promise<boolean> => true,
  ),
}));

vi.mock('$lib/bridge', () => ({ deletePassword: h.deletePassword }));
vi.mock('$lib/stores/connections', () => ({ upsert: vi.fn(), remove: h.remove }));
vi.mock('$lib/stores/connectFlow', () => ({ initiateConnect: vi.fn() }));
vi.mock('./ui/ConfirmDialog.svelte', async (original) => ({
  ...(await original<typeof import('./ui/ConfirmDialog.svelte')>()),
  confirmDialog: h.confirmDialog,
}));

import { emptyConnection } from '$lib/models/connection';
import { editorState, openEditor, closeEditor } from '$lib/stores/editor';
import ConnectionEditor from './ConnectionEditor.svelte';
import ConfirmDialog from './ui/ConfirmDialog.svelte';

const RDP: Connection = {
  ...emptyConnection('rdp'),
  id: 'conn-rdp-1',
  name: 'web01',
  host: 'web01.example',
};

beforeAll(() => {
  setLanguage('en');
});

afterEach(() => {
  cleanup();
  closeEditor();
  vi.clearAllMocks();
});

async function openOn(connection: Connection): Promise<HTMLElement> {
  openEditor(connection);
  const { container } = render(ConnectionEditor);
  await tick();
  return container;
}

function deleteButton(container: HTMLElement): HTMLButtonElement {
  const found = [...container.querySelectorAll<HTMLButtonElement>('button')].find(
    (b) => b.textContent?.trim() === tNow('action.delete'),
  );
  expect(found).toBeDefined();
  return found!;
}

function editorOpen(container: HTMLElement): boolean {
  return get(editorState).open && container.querySelector('.modal-backdrop') !== null;
}

describe('ConnectionEditor delete (R-0661)', () => {
  it('deletes nothing and stays open when the question is declined', async () => {
    h.confirmDialog.mockResolvedValueOnce(false);
    const container = await openOn(RDP);

    await fireEvent.click(deleteButton(container));
    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(1));
    await tick();

    expect(h.remove).not.toHaveBeenCalled();
    expect(h.deletePassword).not.toHaveBeenCalled();
    expect(editorOpen(container)).toBe(true);
  });

  it('deletes the RDP connection and its stored password once confirmed, then closes', async () => {
    h.confirmDialog.mockResolvedValueOnce(true);
    const container = await openOn(RDP);

    await fireEvent.click(deleteButton(container));

    await waitFor(() => expect(get(editorState).open).toBe(false));
    expect(h.remove).toHaveBeenCalledTimes(1);
    expect(h.remove).toHaveBeenCalledWith(RDP.id);
    expect(h.deletePassword).toHaveBeenCalledTimes(1);
    expect(h.deletePassword).toHaveBeenCalledWith(RDP);
    await waitFor(() => expect(container.querySelector('.modal-backdrop')).toBeNull());
  });

  it('names the connection in the question and labels its button "Delete"', async () => {
    h.confirmDialog.mockResolvedValueOnce(false);
    const container = await openOn(RDP);

    await fireEvent.click(deleteButton(container));

    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(1));
    const [message, opts] = h.confirmDialog.mock.calls[0];
    expect(message).toBe(tNow('editor.deleteConfirm', { name: 'web01' }));
    expect(message).toContain('"web01"');
    expect(opts).toEqual({ confirmLabel: tNow('action.delete') });
  });

  it('names the host when the connection has no name', async () => {
    h.confirmDialog.mockResolvedValueOnce(false);
    const container = await openOn({ ...emptyConnection('ssh'), host: 'db01.example' });

    await fireEvent.click(deleteButton(container));

    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(1));
    expect(h.confirmDialog.mock.calls[0][0]).toBe(
      tNow('editor.deleteConfirm', { name: 'db01.example' }),
    );
  });

  // The real question over the editor; returns the layer it renders in.
  async function withRealQuestion(times: number): Promise<HTMLElement> {
    const real = await vi.importActual<typeof import('./ui/ConfirmDialog.svelte')>(
      './ui/ConfirmDialog.svelte',
    );
    for (let i = 0; i < times; i++) h.confirmDialog.mockImplementationOnce(real.confirmDialog);
    return render(ConfirmDialog).container;
  }
  const question = (layer: HTMLElement) => layer.querySelector('[role="dialog"]');

  it('closes only the question on Escape, then the editor on the next one', async () => {
    const layer = await withRealQuestion(1);
    const container = await openOn(RDP);

    await fireEvent.click(deleteButton(container));
    await waitFor(() => expect(question(layer)).not.toBeNull());

    await fireEvent.keyDown(deleteButton(container), { key: 'Escape' });
    await waitFor(() => expect(question(layer)).toBeNull());
    expect(h.remove).not.toHaveBeenCalled();
    expect(h.deletePassword).not.toHaveBeenCalled();
    expect(editorOpen(container)).toBe(true);

    await fireEvent.keyDown(deleteButton(container), { key: 'Escape' });
    await waitFor(() => expect(get(editorState).open).toBe(false));
  });

  it('a second Delete replaces the question, and Escape still keeps the editor open', async () => {
    const layer = await withRealQuestion(2);
    const container = await openOn(RDP);

    await fireEvent.click(deleteButton(container));
    await fireEvent.click(deleteButton(container));
    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(question(layer)).not.toBeNull());

    await fireEvent.keyDown(deleteButton(container), { key: 'Escape' });
    await waitFor(() => expect(question(layer)).toBeNull());
    expect(editorOpen(container)).toBe(true);
    expect(h.remove).not.toHaveBeenCalled();
  });
});

// A dismiss by backdrop or Escape with changes asks first (R-2066); unchanged it closes at once.
describe('ConnectionEditor dismiss with changes (R-2066)', () => {
  async function typeName(container: HTMLElement): Promise<void> {
    const input = container.querySelector('input[type="text"]') as HTMLInputElement;
    await fireEvent.input(input, { target: { value: 'renamed' } });
    await tick();
  }

  it('backdrop with changes asks, and declining keeps the editor open', async () => {
    h.confirmDialog.mockResolvedValueOnce(false);
    const container = await openOn(RDP);
    await typeName(container);

    const overlay = container.querySelector('.modal-backdrop') as HTMLElement;
    await fireEvent.pointerDown(overlay);
    await fireEvent.click(overlay);
    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(1));
    expect(h.confirmDialog.mock.calls[0][0]).toBe(tNow('form.discard.message'));
    await tick();

    expect(editorOpen(container)).toBe(true);
  });

  it('Escape with changes closes once the question is agreed to', async () => {
    const container = await openOn(RDP);
    await typeName(container);

    await fireEvent.keyDown(container.querySelector('.modal-backdrop')!, { key: 'Escape' });
    await waitFor(() => expect(get(editorState).open).toBe(false));
    expect(h.confirmDialog).toHaveBeenCalledTimes(1);
  });

  it('unchanged closes on Escape without a question', async () => {
    const container = await openOn(RDP);

    await fireEvent.keyDown(container.querySelector('.modal-backdrop')!, { key: 'Escape' });
    await waitFor(() => expect(get(editorState).open).toBe(false));
    expect(h.confirmDialog).not.toHaveBeenCalled();
  });
});
