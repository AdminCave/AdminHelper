// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The new API key is shown once: an implicit close (Escape, backdrop) asks first (R-2090).

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, cleanup, fireEvent } from '@testing-library/svelte';
import { tick } from 'svelte';

// The guard's question is the shared ConfirmDialog; here only whether it is asked and with what.
vi.mock('$lib/components/ui/ConfirmDialog.svelte', () => ({ confirmDialog: vi.fn() }));

import KeyRevealModal from './KeyRevealModal.svelte';
import { confirmDialog } from '$lib/components/ui/ConfirmDialog.svelte';
import { language } from '$lib/i18n';

beforeEach(() => {
  language.set('de');
  vi.mocked(confirmDialog).mockReset().mockResolvedValue(false);
});
afterEach(() => cleanup());

describe('KeyRevealModal', () => {
  it('asks before the backdrop drops the key and stays open when cancelled', async () => {
    const onClose = vi.fn();
    const { container } = render(KeyRevealModal, {
      props: { open: true, value: 'key-placeholder', onClose },
    });
    const backdrop = container.querySelector('.modal-backdrop') as HTMLElement;
    await fireEvent.mouseDown(backdrop);
    await fireEvent.click(backdrop);
    await tick();
    expect(confirmDialog).toHaveBeenCalledWith(
      'Dialog schließen? Der Schlüssel wird danach nicht mehr angezeigt.',
      expect.anything(),
    );
    expect(onClose).not.toHaveBeenCalled();
  });
});
