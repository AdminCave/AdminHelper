// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// merker-cleanup T2: the sparkline lazily loads its series. Both load paths run
// INSIDE the $effect, so they need untrack() — load() reads `loaded` and
// $sessionStore, and without the guard those reads become dependencies of the
// very effect that writes them (effect_update_depth_exceeded). MonHeartbeatBar
// got that fix in T22; this pins it for the sparkline, including the
// no-IntersectionObserver fallback that is unreachable in a real browser.

import { describe, it, expect, vi, afterEach } from 'vitest';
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

import MonSparkline from './MonSparkline.svelte';

// Under load a lazy load can take longer than waitFor's 1 s default.
const WAIT = { timeout: 30_000 };
vi.setConfig({ testTimeout: 60_000 });

const SERIES = {
  data: [
    {
      metric: { __name__: 'monitor_agent_cpu_percent_value' },
      values: [
        [1, '10'],
        [2, '20'],
        [3, '30'],
      ],
    },
  ],
};

// Fires immediately as intersecting, so the lazy load runs without a viewport.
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

// Reports "visible" only when the test says so, like a curve that is scrolled into view later.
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

const realIO = (window as unknown as { IntersectionObserver: unknown }).IntersectionObserver;

afterEach(() => {
  cleanup();
  mocks.fetchMetrics.mockReset();
  deferred.length = 0;
  // jsdom has no IntersectionObserver, so realIO is undefined — assigning it
  // back would leave the property DEFINED (as undefined) and send a future
  // third test into the observer branch, where `new undefined()` throws.
  if (realIO === undefined) {
    delete (window as unknown as { IntersectionObserver?: unknown }).IntersectionObserver;
  } else {
    (window as unknown as { IntersectionObserver: unknown }).IntersectionObserver = realIO;
  }
});

describe('MonSparkline lazy load', () => {
  it('loads the series once through the observer path', async () => {
    (window as unknown as { IntersectionObserver: unknown }).IntersectionObserver = ImmediateIO;
    mocks.fetchMetrics.mockResolvedValue(SERIES);

    const { container } = render(MonSparkline, { props: { checkId: 'c1' } });

    await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(container.querySelector('svg path')).toBeTruthy());
  });

  it('falls back to an immediate load without IntersectionObserver, without looping', async () => {
    // The untrack() guard lives in exactly this branch: a synchronous load()
    // inside the effect would otherwise re-trigger it forever. One call proves
    // the guard holds — a loop would rack up dozens before the assertion.
    delete (window as unknown as { IntersectionObserver?: unknown }).IntersectionObserver;
    mocks.fetchMetrics.mockResolvedValue(SERIES);

    const { container } = render(MonSparkline, { props: { checkId: 'c1' } });

    await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(container.querySelector('svg path')).toBeTruthy());
    expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1);
  });

  it('asks for nothing until the curve is in view, then once', async () => {
    (window as unknown as { IntersectionObserver: unknown }).IntersectionObserver = DeferredIO;
    mocks.fetchMetrics.mockResolvedValue(SERIES);

    const { container } = render(MonSparkline, { props: { checkId: 'c1' } });
    await waitFor(() => expect(deferred).toHaveLength(1), WAIT);
    await tick();
    expect(mocks.fetchMetrics).not.toHaveBeenCalled();
    expect(container.querySelector('svg path')).toBeNull();

    deferred[0].reveal();
    await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1), WAIT);
    await waitFor(() => expect(container.querySelector('svg path')).toBeTruthy(), WAIT);
  });
});

// R-1977: the curve of a page that polls every 30 s keeps its points and loads again only for
// another check or once its grid moved on (1h: one minute); a late answer for the check before
// is dropped.
function series(n: number) {
  return {
    data: [
      {
        metric: { __name__: 'monitor_agent_cpu_percent_value' },
        values: Array.from({ length: n }, (_, i) => [i + 1, String(10 + i)]),
      },
    ],
  };
}
// Points of the drawn line: one "M" and one "L" per further point.
function pointsOf(c: HTMLElement): number {
  const d = c.querySelector('path[fill="none"]')?.getAttribute('d') ?? '';
  return d === '' ? 0 : d.split(' L ').length;
}

function renderPolled(checkId: string, io: unknown = ImmediateIO) {
  (window as unknown as { IntersectionObserver: unknown }).IntersectionObserver = io;
  const page = writable({ checkId, poll: 0 });
  const current = fromStore(page);
  const view = render(MonSparkline, {
    props: {
      get checkId() {
        return current.current.checkId;
      },
    },
  });
  return { page, ...view };
}

describe('MonSparkline on a polling page (R-1977)', () => {
  afterEach(() => vi.useRealTimers());

  it('a poll with the same check neither refetches nor empties the curve', async () => {
    mocks.fetchMetrics.mockResolvedValue(series(3));
    const { page, container } = renderPolled('c-p');
    await waitFor(() => expect(pointsOf(container)).toBe(3), WAIT);
    page.set({ checkId: 'c-p', poll: 1 });
    await tick();
    await tick();
    expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1);
    expect(pointsOf(container)).toBe(3);
  });

  it('drops a late answer for the check before', async () => {
    let answerOld: (v: unknown) => void = () => {};
    mocks.fetchMetrics
      .mockImplementationOnce(() => new Promise((r) => (answerOld = r)))
      .mockResolvedValueOnce(series(3));
    const { page, container } = renderPolled('c-old');
    await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1), WAIT);
    page.set({ checkId: 'c-new', poll: 1 });
    await waitFor(() => expect(pointsOf(container)).toBe(3), WAIT);
    answerOld(series(5));
    await tick();
    await tick();
    expect(pointsOf(container)).toBe(3);
  });

  it('loads again once its grid moved on and keeps the curve meanwhile', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    let answer: (v: unknown) => void = () => {};
    mocks.fetchMetrics
      .mockResolvedValueOnce(series(3))
      .mockImplementationOnce(() => new Promise((r) => (answer = r)));
    const { container } = renderPolled('c-grid');
    await waitFor(() => expect(pointsOf(container)).toBe(3), WAIT);
    vi.advanceTimersByTime(60_000);
    await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(2), WAIT);
    expect(pointsOf(container)).toBe(3);
    answer(series(5));
    await waitFor(() => expect(pointsOf(container)).toBe(5), WAIT);
  });
  it('skips the grid reload while the window is hidden', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    mocks.fetchMetrics.mockResolvedValue(series(3));
    const { container } = renderPolled('c-quiet');
    await waitFor(() => expect(pointsOf(container)).toBe(3), WAIT);
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
    vi.advanceTimersByTime(60_000);
    await tick();
    hidden.mockRestore();
    expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1);
  });

  it('skips the grid reload while the curve is scrolled out of view', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    {
      mocks.fetchMetrics.mockResolvedValue(series(3));
      const { container } = renderPolled('c-away', DeferredIO);
      await waitFor(() => expect(deferred.length).toBeGreaterThan(0), WAIT);
      const io = deferred[deferred.length - 1];
      io.reveal();
      await waitFor(() => expect(pointsOf(container)).toBe(3), WAIT);
      io.reveal(false);
      vi.advanceTimersByTime(60_000);
      await tick();
      expect(mocks.fetchMetrics).toHaveBeenCalledTimes(1);
      io.reveal();
      vi.advanceTimersByTime(60_000);
      await waitFor(() => expect(mocks.fetchMetrics).toHaveBeenCalledTimes(2), WAIT);
    }
  });

  // A check whose grid reload brings no curve any more shows none, as on a first load.
  it('empties the curve when a grid reload brings no series', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    mocks.fetchMetrics.mockResolvedValueOnce(series(3)).mockResolvedValueOnce({ data: [] });
    const { container } = renderPolled('c-gone');
    await waitFor(() => expect(pointsOf(container)).toBe(3), WAIT);
    vi.advanceTimersByTime(60_000);
    await waitFor(() => expect(pointsOf(container)).toBe(0), WAIT);
  });
});
