// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Regression guard for an effect_update_depth_exceeded crash: both modals used
// to read `form.tags` right after assigning a fresh object to `form` inside the
// open-effect, making the effect depend on the state it writes. That self-looped
// on every open, killed the component's reactivity, and left every input and
// button (including Cancel) dead. Mounting the real component reproduces it.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';
import { get } from 'svelte/store';
import { setLanguage, tNow } from '$lib/i18n';

const h = vi.hoisted(() => ({
  confirmDialog: vi.fn(async (_message: string, _opts?: { confirmLabel?: string }) => false),
}));
vi.mock('../ui/ConfirmDialog.svelte', () => ({ confirmDialog: h.confirmDialog }));

import { serverEditor, openServerEditor, closeServerEditor } from '$lib/stores/infra';
import TunnelModal from './TunnelModal.svelte';
import ServerConnectionModal from './ServerConnectionModal.svelte';
import ServerModal from './ServerModal.svelte';
import PlaybookModal from '../ansible/PlaybookModal.svelte';

setLanguage('de');
afterEach(() => {
  cleanup();
  closeServerEditor();
  vi.clearAllMocks();
});

describe('infra modals open without an effect loop', () => {
  it('ServerConnectionModal: mounts, keeps typed input, Cancel fires onClose', async () => {
    const onClose = vi.fn();
    const { getByText, getByRole, container } = render(ServerConnectionModal, {
      props: {
        open: true,
        target: null,
        server: { id: 'srv-1', name: 'web01.example.org', hostname: 'web01.example.org' },
        onClose,
        onSaved: vi.fn(),
      },
    });
    await tick();

    expect(getByRole('dialog')).toBeTruthy();

    const nameInput = container.querySelector('input[type="text"]') as HTMLInputElement;
    await fireEvent.input(nameInput, { target: { value: 'my-server' } });
    await tick();
    expect(nameInput.value).toBe('my-server');

    await fireEvent.click(getByText('Abbrechen'));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('TunnelModal: mounts, keeps typed input, Cancel fires onClose', async () => {
    const onClose = vi.fn();
    const { getByText, getByRole, container } = render(TunnelModal, {
      props: {
        open: true,
        editing: null,
        server: { id: 'srv-1', name: 'web01.example.org' },
        configs: [],
        onClose,
        onSaved: vi.fn(),
      },
    });
    await tick();

    expect(getByRole('dialog')).toBeTruthy();

    const nameInput = container.querySelector('input[type="text"]') as HTMLInputElement;
    await fireEvent.input(nameInput, { target: { value: 'k01-ssh' } });
    await tick();
    expect(nameInput.value).toBe('k01-ssh');

    await fireEvent.click(getByText('Abbrechen'));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

// A form dismissed by its backdrop or by Escape with changes asks first (R-2066); unchanged it
// closes at once, as before. One case per kind of modal: each holds its own snapshot.
interface Mounted {
  container: HTMLElement;
  closed: () => boolean;
}

const SERVER = { id: 'srv-1', name: 'web01.example.org', hostname: 'web01.example.org' };

function byProps(mount: (onClose: () => void) => HTMLElement): () => Mounted {
  return () => {
    const onClose = vi.fn();
    const container = mount(onClose);
    return { container, closed: () => onClose.mock.calls.length > 0 };
  };
}

const MODALS: [string, () => Mounted][] = [
  [
    'ServerConnectionModal',
    byProps(
      (onClose) =>
        render(ServerConnectionModal, {
          props: { open: true, target: null, server: SERVER, onClose, onSaved: vi.fn() },
        }).container,
    ),
  ],
  [
    'TunnelModal',
    byProps(
      (onClose) =>
        render(TunnelModal, {
          props: {
            open: true,
            editing: null,
            server: { id: 'srv-1', name: 'web01.example.org' },
            configs: [],
            onClose,
            onSaved: vi.fn(),
          },
        }).container,
    ),
  ],
  [
    'PlaybookModal',
    byProps(
      (onClose) =>
        render(PlaybookModal, { props: { open: true, target: null, onClose, onSaved: vi.fn() } })
          .container,
    ),
  ],
  [
    'ServerModal',
    () => {
      openServerEditor(null);
      const { container } = render(ServerModal);
      return { container, closed: () => !get(serverEditor).open };
    },
  ],
];

async function typeInto(container: HTMLElement): Promise<void> {
  const input = container.querySelector('input[type="text"]') as HTMLInputElement;
  await fireEvent.input(input, { target: { value: 'changed' } });
  await tick();
}

async function backdrop(container: HTMLElement): Promise<void> {
  const overlay = container.querySelector('[role="dialog"]') as HTMLElement;
  await fireEvent.pointerDown(overlay);
  await fireEvent.click(overlay);
}

describe.each(MODALS)('%s: a dismiss with changes asks first', (_name, mount) => {
  it('backdrop with changes asks; declining keeps it open with the input', async () => {
    const m = mount();
    await tick();
    await typeInto(m.container);

    await backdrop(m.container);
    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(1));
    expect(h.confirmDialog.mock.calls[0][0]).toBe(tNow('form.discard.message'));
    await tick();

    expect(m.closed()).toBe(false);
    expect((m.container.querySelector('input[type="text"]') as HTMLInputElement).value).toBe(
      'changed',
    );
  });

  it('Escape with changes asks; agreeing closes', async () => {
    h.confirmDialog.mockResolvedValueOnce(true);
    const m = mount();
    await tick();
    await typeInto(m.container);

    await fireEvent.keyDown(m.container.querySelector('[role="dialog"]')!, { key: 'Escape' });
    await waitFor(() => expect(m.closed()).toBe(true));
    expect(h.confirmDialog).toHaveBeenCalledTimes(1);
  });

  it('unchanged closes at once, without a question', async () => {
    const m = mount();
    await tick();

    await backdrop(m.container);
    await waitFor(() => expect(m.closed()).toBe(true));
    expect(h.confirmDialog).not.toHaveBeenCalled();
  });
});
