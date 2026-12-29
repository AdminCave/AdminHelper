// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The alert rule dialog names what is missing at its field and saves no emptied number (R-2212).
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';

const mocks = vi.hoisted(() => ({ saveAlert: vi.fn().mockResolvedValue(true) }));

vi.mock('$lib/stores/monitoring', () => ({ saveAlert: mocks.saveAlert, deleteAlert: vi.fn() }));
vi.mock('$lib/stores/statusBar', () => ({ reportError: vi.fn() }));

import { setLanguage } from '$lib/i18n';
import AlertRuleModal from './AlertRuleModal.svelte';

setLanguage('de');
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('AlertRuleModal', () => {
  it('names each missing field, keeps an emptied cooldown empty and saves 0 as 0', async () => {
    const { container, getByText } = render(AlertRuleModal, {
      props: { editing: null, servers: [], onClose: vi.fn() },
    });
    const save = () => fireEvent.click(getByText('Speichern'));
    const errors = () => container.querySelectorAll('.error').length;
    expect(errors()).toBe(0);
    await save();
    expect(errors()).toBe(2);
    await fireEvent.input(container.querySelector('[data-field="alert-name"]')!, {
      target: { value: 'cpu' },
    });
    await fireEvent.input(container.querySelector('input[type="url"]')!, {
      target: { value: 'https://hooks.example/a' },
    });
    expect(errors()).toBe(0);

    const cooldown = container.querySelector('input[type="number"]') as HTMLInputElement;
    expect(cooldown.value).toBe('30');
    await fireEvent.input(cooldown, { target: { value: '' } });
    expect(cooldown.value).toBe('');
    getByText('Ganze Zahl ab 0');
    await save();
    expect(mocks.saveAlert).not.toHaveBeenCalled();

    await fireEvent.input(cooldown, { target: { value: '0' } });
    await save();
    await waitFor(() => expect(mocks.saveAlert).toHaveBeenCalledTimes(1));
    expect(mocks.saveAlert.mock.calls[0][0]).toMatchObject({ name: 'cpu', cooldown_minutes: 0 });
  });
});
