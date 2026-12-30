// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2079: each unit of a chart gets its own scale and axis; only a percent scale is fixed to
// 0-100, a temperature follows its values.

import { describe, it, expect, afterEach, beforeAll, vi } from 'vitest';
import type { Options } from 'uplot';

const built = vi.hoisted(() => ({ opts: [] as Options[] }));
vi.mock('uplot', () => ({
  default: class {
    constructor(opts: Options) {
      built.opts.push(opts);
    }
    destroy(): void {}
    setSize(): void {}
  },
}));

import { render, cleanup, waitFor } from '@testing-library/svelte';
import type { MonitoringMetricsResponse } from '$lib/api/types';
import MonChart from './MonChart.svelte';
import { setLanguage } from '$lib/i18n';

beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'offsetWidth', {
    configurable: true,
    get: () => 600,
  });
  globalThis.ResizeObserver ??= class {
    observe(): void {}
    disconnect(): void {}
    unobserve(): void {}
  } as unknown as typeof ResizeObserver;
});

afterEach(() => {
  cleanup();
  built.opts.length = 0;
});

function data(series: [string, string?][]): MonitoringMetricsResponse {
  return {
    checkId: 'c1',
    checkType: 'agent_resources',
    period: '1h',
    data: series.map(([name, sensor]) => ({
      metric: { __name__: name, ...(sensor ? { sensor } : {}) },
      values: [
        [1, '40'],
        [2, '45'],
      ],
    })),
  } as MonitoringMetricsResponse;
}

async function optsFor(metrics: MonitoringMetricsResponse): Promise<Options> {
  render(MonChart, { props: { metrics, checkType: 'agent_resources' } });
  await waitFor(() => expect(built.opts.length).toBeGreaterThan(0));
  return built.opts[built.opts.length - 1];
}

describe('MonChart', () => {
  it('numbers a series without a name in the language of the app', async () => {
    setLanguage('de');
    const opts = await optsFor(data([['']]));
    expect(opts.series[1].label).toBe('Reihe 1');
  });

  it('puts a temperature on its own °C axis without the 100 limit', async () => {
    const opts = await optsFor(
      data([['monitor_agent_cpu_percent_value'], ['monitor_agent_temp_value', 'cpu']]),
    );
    const scaleOf = (i: number) => opts.series[i].scale ?? 'y';
    const pct = scaleOf(1);
    const temp = scaleOf(2);
    expect(pct).not.toBe(temp);
    expect(opts.scales?.[pct]).toMatchObject({ min: 0, max: 100 });
    expect(opts.scales?.[temp]?.max).toBeUndefined();
    const labels = (opts.axes ?? []).map((a) => [a.scale ?? 'y', a.label]);
    expect(labels).toContainEqual([pct, '%']);
    expect(labels).toContainEqual([temp, '°C']);
  });

  it('keeps a percent-only chart at 0-100 with one value axis', async () => {
    const opts = await optsFor(
      data([['monitor_agent_cpu_percent_value'], ['monitor_agent_memory_percent_value']]),
    );
    expect(opts.series[1].scale).toBe(opts.series[2].scale);
    expect(opts.scales?.[opts.series[1].scale ?? 'y']).toMatchObject({ min: 0, max: 100 });
    expect(opts.axes).toHaveLength(2);
  });
});
