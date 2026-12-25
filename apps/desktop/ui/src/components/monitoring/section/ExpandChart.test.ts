// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-1977: the open chart of a check line on a page that polls every 30 s keeps its chart and
// loads again only for another period or once the grid of its period moved on (1h: one
// minute); a period switch keeps the old chart until the answer, a late answer is dropped.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';
import { fromStore, writable } from 'svelte/store';
import type { MonitorCheck, MonitoringMetricsResponse } from '$lib/api/types';

const h = vi.hoisted(() => ({
  fetch: vi.fn(),
  chart: vi.fn(),
  values: vi.fn(),
  timeline: vi.fn(),
}));
vi.mock('$lib/api/monitoring', () => ({ monitoringApi: { fetchMetrics: h.fetch } }));
vi.mock('$lib/stores/session', async () => {
  const { writable } = await import('svelte/store');
  return { sessionStore: writable({ session: {}, settings: {} }) };
});
vi.mock('../MonChart.svelte', () => ({ default: h.chart }));
vi.mock('../MonCurrentValues.svelte', () => ({ default: h.values }));
vi.mock('../MonStatusTimeline.svelte', () => ({ default: h.timeline }));

import { setLanguage } from '$lib/i18n';
import ExpandChart from './ExpandChart.svelte';

const WAIT = { timeout: 30_000 };
vi.setConfig({ testTimeout: 60_000 });

function metrics(tag: string): MonitoringMetricsResponse {
  return { data: [], statusHistory: [], tag } as unknown as MonitoringMetricsResponse;
}
const check = (poll: number) =>
  ({ id: 'chk-1', checkType: 'cpu', poll }) as unknown as MonitorCheck & { poll: number };

// The metrics the chart got last; a stubbed component is called with (anchor, props).
function shown(): string | undefined {
  const props = h.chart.mock.calls.at(-1)?.[1] as { metrics: { tag?: string } | null } | undefined;
  return props?.metrics?.tag;
}

function renderPolled() {
  const page = writable(check(0));
  const current = fromStore(page);
  const view = render(ExpandChart, {
    props: {
      get check() {
        return current.current;
      },
    },
  });
  return { page, ...view };
}

setLanguage('de');
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe('ExpandChart on a polling page (R-1977)', () => {
  it('a poll with the same check neither refetches nor hides the chart', async () => {
    h.fetch.mockResolvedValue(metrics('a'));
    const { page } = renderPolled();
    await waitFor(() => expect(shown()).toBe('a'), WAIT);
    const calls = h.chart.mock.calls.length;
    page.set(check(1));
    await tick();
    await tick();
    expect(h.fetch).toHaveBeenCalledTimes(1);
    expect(h.chart.mock.calls.length).toBe(calls);
  });

  it('keeps the chart through a period switch and drops a late answer', async () => {
    const answers: ((v: unknown) => void)[] = [];
    h.fetch
      .mockResolvedValueOnce(metrics('1h'))
      .mockImplementation(() => new Promise((r) => answers.push(r)));
    const { container } = renderPolled();
    await waitFor(() => expect(shown()).toBe('1h'), WAIT);

    await fireEvent.click(screen.getByRole('button', { name: '6h' }));
    await fireEvent.click(screen.getByRole('button', { name: '7d' }));
    await waitFor(() => expect(answers).toHaveLength(2), WAIT);
    expect(container.textContent).not.toContain('Lade…');
    expect(shown()).toBe('1h');

    answers[1](metrics('7d'));
    await waitFor(() => expect(shown()).toBe('7d'), WAIT);
    answers[0](metrics('6h'));
    await tick();
    await tick();
    expect(shown()).toBe('7d');
  });

  it('loads again once its grid moved on and keeps the chart meanwhile', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    let answer: (v: unknown) => void = () => {};
    h.fetch
      .mockResolvedValueOnce(metrics('a'))
      .mockImplementationOnce(() => new Promise((r) => (answer = r)));
    const { container } = renderPolled();
    await waitFor(() => expect(shown()).toBe('a'), WAIT);
    vi.advanceTimersByTime(60_000);
    // waitFor polls on an interval: back to real timers once the grid moved on.
    vi.useRealTimers();
    await waitFor(() => expect(h.fetch).toHaveBeenCalledTimes(2), WAIT);
    expect(container.textContent).not.toContain('Lade…');
    expect(shown()).toBe('a');
    answer(metrics('b'));
    await waitFor(() => expect(shown()).toBe('b'), WAIT);
  });

  it('keeps the chart when a grid reload fails, and says so where it has no data', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    h.fetch.mockResolvedValueOnce(metrics('a')).mockRejectedValue(new Error('proxy down'));
    const { container } = renderPolled();
    await waitFor(() => expect(shown()).toBe('a'), WAIT);
    vi.advanceTimersByTime(60_000);
    vi.useRealTimers();
    await waitFor(() => expect(h.fetch).toHaveBeenCalledTimes(2), WAIT);
    await tick();
    await tick();
    expect(container.textContent).not.toContain('Fehler beim Laden');
    expect(shown()).toBe('a');

    // The data of another period is none of the one asked for.
    await fireEvent.click(screen.getByRole('button', { name: '6h' }));
    await waitFor(() => expect(container.textContent).toContain('Fehler beim Laden'), WAIT);
  });

  it('says so when the data of another check does not load', async () => {
    h.fetch.mockResolvedValueOnce(metrics('a')).mockRejectedValue(new Error('proxy down'));
    const { container, page } = renderPolled();
    await waitFor(() => expect(shown()).toBe('a'), WAIT);
    page.set({ ...check(0), id: 'chk-2' });
    await waitFor(() => expect(container.textContent).toContain('Fehler beim Laden'), WAIT);
  });

  it('skips the grid reload while the window is hidden', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    h.fetch.mockResolvedValue(metrics('a'));
    renderPolled();
    await waitFor(() => expect(shown()).toBe('a'), WAIT);
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
    vi.advanceTimersByTime(60_000);
    await tick();
    hidden.mockRestore();
    expect(h.fetch).toHaveBeenCalledTimes(1);
  });
});
