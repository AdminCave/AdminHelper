// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2075: the template tab says it loads before the first answer and shows a failed load with
// a retry instead of claiming there are no templates; templates it had stay under the error.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';
import type { MonitoringTemplateFull } from '$lib/api/types';
import type { ListStatus } from '$lib/stores/monitoring';

const h = vi.hoisted(() => ({ loadTemplates: vi.fn(), stub: vi.fn() }));
vi.mock('$lib/stores/monitoring', async () => {
  const { writable } = await import('svelte/store');
  const loaded = { loaded: true, error: null };
  return {
    monitoringTemplates: writable([]),
    monitoringLists: writable({ alerts: loaded, log: loaded, templates: loaded }),
    loadTemplates: h.loadTemplates,
  };
});
vi.mock('./MonitoringTemplateModal.svelte', () => ({ default: h.stub }));
vi.mock('./BuiltinUpdateModal.svelte', () => ({ default: h.stub }));

import { setLanguage } from '$lib/i18n';
import { monitoringLists, monitoringTemplates } from '$lib/stores/monitoring';
import MonitoringTemplates from './MonitoringTemplates.svelte';

const templates = monitoringTemplates as unknown as Writable<MonitoringTemplateFull[]>;
const lists = monitoringLists as unknown as Writable<Record<string, ListStatus>>;

function setTemplatesList(templates: ListStatus): void {
  lists.update((l) => ({ ...l, templates }));
}

setLanguage('de');
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  templates.set([]);
  setTemplatesList({ loaded: true, error: null });
});

describe('MonitoringTemplates before and after a failed load (R-2075)', () => {
  it('loads on mount and says so while no answer came yet', async () => {
    setTemplatesList({ loaded: false, error: null });
    const { container } = render(MonitoringTemplates);
    await tick();
    expect(h.loadTemplates).toHaveBeenCalledTimes(1);
    expect(container.querySelector('.mon-empty')?.textContent).toBe('Lädt …');
  });

  it('says there are none once the answer came empty', async () => {
    const { container } = render(MonitoringTemplates);
    await tick();
    expect(container.querySelector('.mon-empty')?.textContent?.trim()).toBe('Keine Templates');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows the error with a retry instead of "no templates"', async () => {
    setTemplatesList({ loaded: false, error: 'timeout' });
    const { container } = render(MonitoringTemplates);
    await tick();
    expect(screen.getByRole('alert').textContent).toContain('timeout');
    expect(container.querySelector('.mon-empty')).toBeNull();
    await fireEvent.click(screen.getByRole('button', { name: 'Erneut versuchen' }));
    expect(h.loadTemplates).toHaveBeenCalledTimes(2);
  });

  it('keeps the templates it had under the error', async () => {
    templates.set([
      { id: 't1', name: 'Linux', checks: [], builtin: false } as unknown as MonitoringTemplateFull,
    ]);
    setTemplatesList({ loaded: true, error: 'timeout' });
    const { container } = render(MonitoringTemplates);
    await tick();
    expect(screen.getByRole('alert')).not.toBeNull();
    expect(container.querySelectorAll('.mon-tpl-card')).toHaveLength(1);
  });
});
