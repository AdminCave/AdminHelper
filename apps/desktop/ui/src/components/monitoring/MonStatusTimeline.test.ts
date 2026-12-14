// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2081: a segment is as wide as its share of the time window, a stretch without samples is a
// neutral gap, and every segment names its state and time span.

import { describe, it, expect, afterEach } from 'vitest';
import { render, cleanup } from '@testing-library/svelte';
import type { MonitoringMetricSeries } from '$lib/api/types';
import MonStatusTimeline from './MonStatusTimeline.svelte';

afterEach(cleanup);

// Samples every 60 s: ok at 0..120, critical at 180, nothing until 600, ok at 600 and 660.
const history: MonitoringMetricSeries[] = [
  {
    metric: { __name__: 'monitor_check_status_value' },
    values: [
      [0, '0'],
      [60, '0'],
      [120, '0'],
      [180, '2'],
      [600, '0'],
      [660, '0'],
    ],
  },
];

function segs(el: HTMLElement): HTMLElement[] {
  return Array.from(el.querySelectorAll<HTMLElement>('.mon-timeline-seg'));
}

describe('MonStatusTimeline', () => {
  it('sizes each segment by its time and shows a gap without samples', () => {
    const { container } = render(MonStatusTimeline, { props: { statusHistory: history } });
    const widths = segs(container).map((s) => Number.parseFloat(s.style.width).toFixed(1));
    expect(widths).toEqual(['25.0', '8.3', '50.0', '16.7']);
    expect(segs(container)[2].classList.contains('mon-timeline-gap')).toBe(true);
  });

  it('names state and time span of each segment and describes the bar', () => {
    const { container } = render(MonStatusTimeline, { props: { statusHistory: history } });
    const labels = segs(container).map((s) => s.getAttribute('aria-label') ?? '');
    expect(labels[0]).toMatch(/^OK: .+ – .+$/);
    expect(labels[1]).toMatch(/^(Kritisch|Critical): /);
    expect(labels[2]).toMatch(/^(Keine Daten|No data): /);
    for (const s of segs(container)) expect(s.title).toBe(s.getAttribute('aria-label'));
    expect(container.querySelector('.mon-timeline-bar')?.getAttribute('aria-label')).toBeTruthy();
  });

  it('draws nothing without samples', () => {
    const { container } = render(MonStatusTimeline, { props: { statusHistory: [] } });
    expect(container.querySelector('.mon-status-timeline')).toBeNull();
  });

  // A new check or a service that stopped: the bar spans the asked period up to now, the
  // stretches without samples before and after are gaps instead of stretching the rest.
  it('spans the asked period and shows gaps before the first and after the last sample', () => {
    const series = (values: [number, string][]): MonitoringMetricSeries[] => [
      { metric: { __name__: 'monitor_check_status_value' }, values },
    ];
    const { container } = render(MonStatusTimeline, {
      props: {
        statusHistory: series([
          [1200, '0'],
          [1260, '0'],
          [1320, '0'],
        ]),
        period: '1h',
        now: () => 3600,
      },
    });
    const widths = segs(container).map((s) => Number.parseFloat(s.style.width).toFixed(1));
    expect(widths).toEqual(['33.3', '5.0', '61.7']);
    expect(segs(container).map((s) => s.classList.contains('mon-timeline-gap'))).toEqual([
      true,
      false,
      true,
    ]);
  });

  it('reads less than a step at either end of the period as the grid offset, not a gap', () => {
    const values: [number, string][] = [];
    for (let ts = 30; ts < 3600; ts += 60) values.push([ts, '0']);
    const { container } = render(MonStatusTimeline, {
      props: {
        statusHistory: [{ metric: { __name__: 'monitor_check_status_value' }, values }],
        period: '1h',
        now: () => 3600,
      },
    });
    expect(segs(container).map((s) => s.style.width)).toEqual(['100%']);
  });
});
