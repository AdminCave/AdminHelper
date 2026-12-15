// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2066: the forms on ui/Modal ask before backdrop or Escape drop typed input; unchanged they
// close at once. Mounting the real forms also shows that opening one leaves it unchanged.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';
import { setLanguage, tNow } from '$lib/i18n';

const h = vi.hoisted(() => ({
  confirmDialog: vi.fn(async (_message: string, _opts?: { confirmLabel?: string }) => false),
}));
vi.mock('./ConfirmDialog.svelte', () => ({ confirmDialog: h.confirmDialog }));
vi.mock('$lib/stores/workspace', async (importOriginal) => ({
  ...(await importOriginal<typeof import('$lib/stores/workspace')>()),
  save: vi.fn(),
}));

import WorkspaceEditor from '../WorkspaceEditor.svelte';
import MonitorCheckModal from '../monitoring/MonitorCheckModal.svelte';
import AlertRuleModal from '../monitoring/AlertRuleModal.svelte';
import MonitoringTemplateModal from '../monitoring/MonitoringTemplateModal.svelte';
import MaintenanceModal from '../monitoring/MaintenanceModal.svelte';

setLanguage('de');
afterEach(() => {
  cleanup();
  h.confirmDialog.mockReset();
  h.confirmDialog.mockImplementation(async () => false);
});

type OnClose = () => void;

interface Case {
  name: string;
  render: (onClose: OnClose) => unknown;
}

const CASES: Case[] = [
  {
    name: 'WorkspaceEditor',
    render: (onClose) =>
      render(WorkspaceEditor, { props: { open: true, workspace: null, onClose } }),
  },
  {
    name: 'MonitorCheckModal',
    render: (onClose) =>
      render(MonitorCheckModal, {
        props: { open: true, target: null, serverId: 'srv-1', onClose, onSaved: vi.fn() },
      }),
  },
  {
    name: 'AlertRuleModal',
    render: (onClose) =>
      render(AlertRuleModal, { props: { open: true, editing: null, servers: [], onClose } }),
  },
  {
    name: 'MonitoringTemplateModal',
    render: (onClose) =>
      render(MonitoringTemplateModal, { props: { open: true, editing: null, onClose } }),
  },
  {
    name: 'MaintenanceModal',
    render: (onClose) =>
      render(MaintenanceModal, {
        props: { open: true, editing: null, serverId: 'srv-1', onClose, onSaved: vi.fn() },
      }),
  },
];

async function mount(c: Case) {
  const onClose = vi.fn();
  c.render(onClose);
  await tick();
  const backdrop = document.querySelector('.modal-backdrop') as HTMLElement;
  const clickBackdrop = async () => {
    await fireEvent.pointerDown(backdrop);
    await fireEvent.click(backdrop);
  };
  return { onClose, clickBackdrop };
}

function firstTextField(): HTMLInputElement | HTMLTextAreaElement {
  const field = document.querySelector<HTMLInputElement | HTMLTextAreaElement>(
    '.modal-panel input[type="text"], .modal-panel input:not([type]), .modal-panel textarea',
  );
  if (!field) throw new Error('no text field');
  return field;
}

describe('forms on ui/Modal ask before dropping changes', () => {
  it.each(CASES)('$name: unchanged, the backdrop closes without a question', async (c) => {
    const { onClose, clickBackdrop } = await mount(c);
    await clickBackdrop();
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(h.confirmDialog).not.toHaveBeenCalled();
  });

  it.each(CASES)('$name: changed, backdrop and Escape ask; no keeps it open', async (c) => {
    const { onClose, clickBackdrop } = await mount(c);
    await fireEvent.input(firstTextField(), { target: { value: 'typed by hand' } });
    await tick();

    await clickBackdrop();
    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(1));
    expect(h.confirmDialog.mock.calls[0][0]).toBe(tNow('form.discard.message'));
    await fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(2));
    expect(onClose).not.toHaveBeenCalled();

    h.confirmDialog.mockImplementation(async () => true);
    await clickBackdrop();
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });
});
