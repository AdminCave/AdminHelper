// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// T22: the availability bar lazily loads the agent_ping status timeline and
// renders it through MonStatusTimeline; a failed load stays empty. The
// synchronously-firing IO stub below pins the untrack() guard — without it the
// load inside the effect loops (effect_update_depth_exceeded).

import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { render, cleanup, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';
import { fromStore, writable } from 'svelte/store';

const mocks = vi.hoisted(() => ({
  fetchMetrics: vi.fn(),
}));

vi.mock('$lib/api/monitoring', () => ({ monitoringApi: { fetchMetrics: mocks.fetchMetrics } }));
vi.mock('$lib/stores/session', async () => {
  const { writable } = await import('svelte/store');
  return { sessionStore: writable({ session: {}, settings: {} }) };
});

// Deterministic IntersectionObserver: fires immediately as intersecting so
// the lazy load runs without a real viewport.
class ImmediateIO {
  private cb: IntersectionObserverCallback;
  constructor(cb: IntersectionObserverCallback) {
    this.cb = cb;
  }
  observe = (el: Element) =>
    this.cb(
      [{ isIntersecting: true, target: el } as IntersectionObserverEntry],
      this as unknown as IntersectionObserver,
    );
  disconnect = () => {};
  unobserve = () => {};
  takeRecords = () => [] as IntersectionObserverEntry[];
}

// Reports "visible" only when the test says so, like a bar that is scrolled into view later.
const deferred: DeferredIO[] = [];
class DeferredIO {
  private cb: IntersectionObserverCallback;
  private el: Element | null = null;
  constructor(cb: IntersectionObserverCallback) {
    this.cb = cb;
    deferred.push(this);
  }
  observe = (el: Element) => {
    this.el = el;
  };
  reveal = (isIntersecting = true) =>
    this.cb(
      [{ isIntersecting, target: this.el } as IntersectionObserverEntry],
      this as unknown as IntersectionObserver,
    );
  disconnect = () => {};
  unobserve = () => {};
  takeRecords = () => [] as IntersectionObserverEntry[];
}
const useIO = (io: unknown) => {
  (window as unknown as { IntersectionObserver: unknown }).IntersectionObserver = io;
};
useIO(ImmediateIO);

import MonHeartbeatBar from './MonHeartbeatBar.svelte';

// Under load a lazy load can take longer than waitFor's 1 s default.
const WAIT = { timeout: 30_000 };
vi.setConfig({ testTimeout: 60_000 });

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  deferred.length = 0;
  useIO(ImmediateIO);
});

describe('MonHeartbeatBar (T22)', () => {
  it('loads the 24h status history and renders timeline segments', async () => {
    mocks.fetchMetrics.mockResolvedValueOnce({
      statusHistory: [
        {
          metric: { __name__: 'monitor_check_status_value' },
          values: [
            [1, '0'],
            [2, '0'],
            [3, '2'],
            [4, '0'],
          ],
        },
      ],
    });
    const { container } = render(MonHeartbeatBar, { props: { checkId: 'hb-1' } });
    await waitFor(() =>
      expect(mocks.fetchMetrics).toHaveBeenCalledWith(expect.anything(), 'hb-1', '24h'),
    );
    await waitFor(() =>
      expect(container.querySelectorAll('.mon-timeline-seg').length).toBeGreaterThanOrEqual(3),
    );
  });

  it('stays empty when the metrics request fails', async () => {
    mocks.fetchMetrics.mockRejectedValueOnce(new Error('down'));
    const { container } = render(MonHeartbeatBar, { props: { checkId: 'hb-2' } });
    await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalled());
    // The bar is empty before the request ends too: wait for the rejection to be handled first.
    await mocks.fetchMetrics.mock.results[0].value.catch(() => {});
    await tick();
    expect(container.querySelectorAll('.mon-timeline-seg')).toHaveLength(0);
  });

  describe('with an observer that reports visible later', () => {
    beforeEach(() => useIO(DeferredIO));

    it('asks for nothing until the bar is in view, then once', async () => {
      mocks.fetchMetrics.mockResolvedValueOnce({
        statusHistory: [
          {
            metric: { __name__: 'monitor_check_status_value' },
            values: [
              [1, '0'],
              [2, '2'],
              [3, '0'],
            ],
          },
        ],
      });
      const { container } = render(MonHeartbeatBar, { props: { checkId: 'hb-3' } });
      await waitFor(() => expect(deferred).toHaveLength(1), WAIT);
      await tick();
      expect(mocks.fetchMetrics).not.toHaveBeenCalled();
      expect(container.querySelectorAll('.mon-timeline-seg')).toHaveLength(0);

      deferred[0].reveal();
      await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1), WAIT);
      await waitFor(
        () =>
          expect(container.querySelectorAll('.mon-timeline-seg').length).toBeGreaterThanOrEqual(3),
        WAIT,
      );
    });
  });
});

// R-1977: the bar of a page that polls every 30 s keeps its timeline and loads again only for
// another check or once its 15-min grid moved on; a late answer for the check before is dropped.
// The samples cover the 24h window up to now, so the bar shows no gap before or after them.
function history(values: string[]) {
  const step = 86400 / values.length;
  const from = Date.now() / 1000 - 86400;
  return {
    statusHistory: [
      {
        metric: { __name__: 'monitor_check_status_value' },
        values: values.map((v, i) => [from + i * step, v]),
      },
    ],
  };
}
const segs = (c: HTMLElement) => c.querySelectorAll('.mon-timeline-seg').length;

function renderPolled(checkId: string) {
  const page = writable({ checkId, poll: 0 });
  const current = fromStore(page);
  const view = render(MonHeartbeatBar, {
    props: {
      get checkId() {
        return current.current.checkId;
      },
    },
  });
  return { page, ...view };
}

describe('MonHeartbeatBar on a polling page (R-1977)', () => {
  afterEach(() => vi.useRealTimers());

  it('a poll with the same check neither refetches nor empties the bar', async () => {
    mocks.fetchMetrics.mockResolvedValue(history(['0', '2', '0']));
    const { page, container } = renderPolled('hb-p');
    await waitFor(() => expect(segs(container)).toBeGreaterThanOrEqual(3), WAIT);
    page.set({ checkId: 'hb-p', poll: 1 });
    await tick();
    await tick();
    expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1);
    expect(segs(container)).toBeGreaterThanOrEqual(3);
  });

  it('drops a late answer for the check before', async () => {
    let answerOld: (v: unknown) => void = () => {};
    mocks.fetchMetrics
      .mockImplementationOnce(() => new Promise((r) => (answerOld = r)))
      .mockResolvedValueOnce(history(['0', '0']));
    const { page, container } = renderPolled('hb-old');
    await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1), WAIT);
    page.set({ checkId: 'hb-new', poll: 1 });
    await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(2), WAIT);
    await waitFor(() => expect(segs(container)).toBe(1), WAIT);
    answerOld(history(['0', '2', '0', '2', '0']));
    await tick();
    await tick();
    expect(segs(container)).toBe(1);
  });

  it('loads again once its grid moved on and keeps the bar meanwhile', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    let answer: (v: unknown) => void = () => {};
    mocks.fetchMetrics
      .mockResolvedValueOnce(history(['0', '2', '0']))
      .mockImplementationOnce(() => new Promise((r) => (answer = r)));
    const { container } = renderPolled('hb-grid');
    await waitFor(() => expect(segs(container)).toBeGreaterThanOrEqual(3), WAIT);
    vi.advanceTimersByTime(15 * 60_000);
    await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(2), WAIT);
    expect(segs(container)).toBeGreaterThanOrEqual(3);
    answer(history(['0', '0']));
    await waitFor(() => expect(segs(container)).toBe(1), WAIT);
  });
  // The grid reload must not get round the paused poll of a hidden window (78d1fe9b6), nor
  // load bars the user scrolled away from.
  it('skips the grid reload while the window is hidden', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    mocks.fetchMetrics.mockResolvedValue(history(['0', '2', '0']));
    const { container } = renderPolled('hb-quiet');
    await waitFor(() => expect(segs(container)).toBeGreaterThanOrEqual(3), WAIT);
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
    vi.advanceTimersByTime(15 * 60_000);
    await tick();
    hidden.mockRestore();
    expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1);
  });

  it('skips the grid reload while the bar is scrolled out of view', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    useIO(DeferredIO);
    try {
      mocks.fetchMetrics.mockResolvedValue(history(['0', '2', '0']));
      const { container } = renderPolled('hb-away');
      await waitFor(() => expect(deferred.length).toBeGreaterThan(0), WAIT);
      const io = deferred[deferred.length - 1];
      io.reveal();
      await waitFor(() => expect(segs(container)).toBeGreaterThanOrEqual(3), WAIT);
      io.reveal(false);
      vi.advanceTimersByTime(15 * 60_000);
      await tick();
      expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1);
      io.reveal();
      vi.advanceTimersByTime(15 * 60_000);
      await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(2), WAIT);
    } finally {
      useIO(ImmediateIO);
    }
  });
});
