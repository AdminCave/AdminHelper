// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2 T9 (R-1560): the bar of a metric against its threshold. Pins where the
// ticks sit, which side the tinted zone takes (left for a lower bound), the colour hook, and
// that a value a bar cannot show renders nothing.

import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render } from '@testing-library/svelte';
import type { MonitorObjectMetric } from '$lib/api/types';
import Meter from './Meter.svelte';

afterEach(cleanup);

function metric(over: Partial<MonitorObjectMetric>): MonitorObjectMetric {
  return {
    key: 'used',
    value: 72,
    unit: '%',
    warn: 80,
    crit: 90,
    below: null,
    status: 'ok',
    ...over,
  };
}

function meterOf(m: MonitorObjectMetric) {
  const { container } = render(Meter, { metric: m });
  return container.querySelector<HTMLElement>('.meter');
}

const pct = (el: Element | null | undefined, prop: 'left' | 'width') =>
  parseFloat((el as HTMLElement).style[prop]);

describe('Meter', () => {
  it('fills to the value and marks warning and critical where they start', () => {
    const bar = meterOf(metric({}));
    expect(bar).not.toBeNull();
    expect(bar?.getAttribute('aria-hidden')).toBe('true');
    expect(pct(bar?.querySelector('.fill'), 'width')).toBe(72);
    expect(pct(bar?.querySelector('.tick.warn'), 'left')).toBe(80);
    expect(pct(bar?.querySelector('.tick.crit'), 'left')).toBe(90);
  });

  it('tints the bad side right of the nearer limit', () => {
    const zone = meterOf(metric({}))?.querySelector('.zone');
    expect(pct(zone, 'left')).toBe(80);
    expect(pct(zone, 'width')).toBe(20);
  });

  it('turns the zone to the left for a lower bound', () => {
    // 8 GB free, warning under 20, critical under 10: the bar ends at 25 GB.
    const bar = meterOf(metric({ value: 8, unit: 'GB', warn: 20, crit: 10, below: true }));
    expect(bar?.dataset.below).toBe('true');
    expect(pct(bar?.querySelector('.fill'), 'width')).toBe(32);
    expect(pct(bar?.querySelector('.tick.warn'), 'left')).toBe(80);
    expect(pct(bar?.querySelector('.tick.crit'), 'left')).toBe(40);
    const zone = bar?.querySelector('.zone');
    expect(pct(zone, 'left')).toBe(0);
    expect(pct(zone, 'width')).toBe(80);
  });

  it('draws only the limits that are set', () => {
    const bar = meterOf(metric({ warn: null }));
    expect(bar?.querySelector('.tick.warn')).toBeNull();
    expect(pct(bar?.querySelector('.tick.crit'), 'left')).toBe(90);
    expect(bar?.dataset.below).toBeUndefined();
  });

  it('carries the status of the value for its colour', () => {
    expect(meterOf(metric({ value: 93, status: 'critical' }))?.dataset.status).toBe('critical');
    cleanup();
    expect(meterOf(metric({ status: null }))?.dataset.status).toBe('ok');
  });

  it('renders nothing without a threshold or for a word', () => {
    expect(meterOf(metric({ warn: null, crit: null }))).toBeNull();
    expect(meterOf(metric({ value: 'yes', unit: null }))).toBeNull();
  });
});
