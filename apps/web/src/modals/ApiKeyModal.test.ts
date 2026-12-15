// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The permission select binds a string; what is chosen there is what the API key is created with.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';

vi.mock('$lib/stores/apikeys', () => ({ apikeys: { create: vi.fn() } }));
// The guard's question is the shared ConfirmDialog; here only whether it is asked and with what.
vi.mock('$lib/components/ui/ConfirmDialog.svelte', () => ({ confirmDialog: vi.fn() }));

import ApiKeyModal from './ApiKeyModal.svelte';
import { apikeys } from '$lib/stores/apikeys';
import { language } from '$lib/i18n';
import { confirmDialog } from '$lib/components/ui/ConfirmDialog.svelte';
import { tick } from 'svelte';

beforeEach(() => {
  language.set('de');
  vi.mocked(apikeys.create)
    .mockReset()
    .mockResolvedValue({ key: 'key-placeholder' } as Awaited<ReturnType<typeof apikeys.create>>);
});

afterEach(() => cleanup());

describe('ApiKeyModal', () => {
  it.each(['read', 'read_write'])('creates the key with permission %s', async (permission) => {
    const onReveal = vi.fn();
    const view = render(ApiKeyModal, { props: { open: true, onClose: () => {}, onReveal } });
    const name = view.container.querySelector<HTMLInputElement>('#akName')!;
    const select = view.container.querySelector<HTMLSelectElement>('#akPermission')!;

    await fireEvent.input(name, { target: { value: ' sync ' } });
    await fireEvent.change(select, { target: { value: permission } });
    await fireEvent.submit(view.container.querySelector('#apikey-form')!);

    await waitFor(() => expect(onReveal).toHaveBeenCalledWith('key-placeholder'));
    expect(apikeys.create).toHaveBeenCalledWith({ name: 'sync', permission });
  });

  it('asks before Escape drops a typed name, closes at once while empty (R-2090)', async () => {
    vi.mocked(confirmDialog).mockReset().mockResolvedValue(false);
    const onClose = vi.fn();
    const view = render(ApiKeyModal, { props: { open: true, onClose, onReveal: () => {} } });

    await fireEvent.keyDown(document, { key: 'Escape' });
    expect(confirmDialog).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);

    await fireEvent.input(view.container.querySelector('#akName')!, { target: { value: 'sync' } });
    await fireEvent.keyDown(document, { key: 'Escape' });
    await tick();
    expect(confirmDialog).toHaveBeenCalledWith(
      'Dialog schließen? Die Eingaben gehen verloren.',
      expect.anything(),
    );
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
