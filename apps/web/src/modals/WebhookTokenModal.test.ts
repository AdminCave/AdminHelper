// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The trigger example points at the gateway's enrollment plane, which takes webhook triggers
// without a client certificate (R-1687): the page's host with the port the server names.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, cleanup, fireEvent } from '@testing-library/svelte';
import { tick } from 'svelte';

// The guard's question is the shared ConfirmDialog; here only whether it is asked and with what.
vi.mock('$lib/components/ui/ConfirmDialog.svelte', () => ({ confirmDialog: vi.fn() }));

import WebhookTokenModal from './WebhookTokenModal.svelte';
import { language } from '$lib/i18n';
import { confirmDialog } from '$lib/components/ui/ConfirmDialog.svelte';

beforeEach(() => language.set('de'));
afterEach(() => cleanup());

function example(triggerPort?: number | null): string {
  const view = render(WebhookTokenModal, {
    props: { open: true, token: 'tok-placeholder', triggerPort, onClose: () => {} },
  });
  return view.container.querySelector('code')?.textContent?.trim() ?? '';
}

describe('WebhookTokenModal', () => {
  it('names the page host on the trigger port the server sent', () => {
    const { hostname } = window.location;
    expect(example(9444)).toBe(
      `curl -X POST -H "X-Hook-Token: tok-placeholder" https://${hostname}:9444/api/hooks/trigger`,
    );
  });

  it('tells an external CI to pin the internal CA, only where the port names it', () => {
    const named = render(WebhookTokenModal, {
      props: { open: true, token: 'tok-placeholder', triggerPort: 9444, onClose: () => {} },
    });
    expect(named.container.textContent).toContain('--cacert');
    cleanup();
    const plain = render(WebhookTokenModal, {
      props: { open: true, token: 'tok-placeholder', triggerPort: null, onClose: () => {} },
    });
    expect(plain.container.textContent).not.toContain('--cacert');
  });

  it('falls back to the origin of the page without a port', () => {
    const { origin } = window.location;
    for (const port of [undefined, null]) {
      expect(example(port)).toBe(
        `curl -X POST -H "X-Hook-Token: tok-placeholder" ${origin}/api/hooks/trigger`,
      );
      cleanup();
    }
  });

  it('asks before Escape drops the shown token, and closes once confirmed (R-2090)', async () => {
    vi.mocked(confirmDialog).mockReset().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    const onClose = vi.fn();
    render(WebhookTokenModal, { props: { open: true, token: 'tok-placeholder', onClose } });

    await fireEvent.keyDown(document, { key: 'Escape' });
    await tick();
    expect(confirmDialog).toHaveBeenCalledWith(
      'Dialog schließen? Der Schlüssel wird danach nicht mehr angezeigt.',
      expect.anything(),
    );
    expect(onClose).not.toHaveBeenCalled();

    await fireEvent.keyDown(document, { key: 'Escape' });
    await tick();
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
