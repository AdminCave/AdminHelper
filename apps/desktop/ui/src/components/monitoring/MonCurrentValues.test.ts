// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2079: the unit of a current value comes from its series, not from the check type, so a
// temperature of a resources check reads °C and not %.

import { describe, it, expect, afterEach } from 'vitest';
import { render, cleanup } from '@testing-library/svelte';
import type { MonitoringMetricsResponse } from '$lib/api/types';
import MonCurrentValues from './MonCurrentValues.svelte';

afterEach(cleanup);

function metrics(): MonitoringMetricsResponse {
  return {
    checkId: 'c1',
    checkType: 'agent_resources',
    period: '1h',
    data: [
      { metric: { __name__: 'monitor_agent_cpu_percent_value' }, values: [[1, '12']] },
      { metric: { __name__: 'monitor_agent_temp_value', sensor: 'cpu' }, values: [[1, '54']] },
    ],
  } as MonitoringMetricsResponse;
}

describe('MonCurrentValues', () => {
  it('takes the unit of each value from its series', () => {
    const { container } = render(MonCurrentValues, {
      props: { metrics: metrics(), checkType: 'agent_resources' },
    });
    const items = Array.from(container.querySelectorAll('.mon-current-item')).map((e) =>
      e.textContent?.replace(/\s+/g, ' ').trim(),
    );
    expect(items).toEqual(['cpu percent 12%', 'temp cpu 54°C']);
  });

  it('reads a SMART temperature as °C though the check type has no unit', () => {
    const data = {
      checkId: 'c2',
      checkType: 'smart_health',
      period: '1h',
      data: [
        { metric: { __name__: 'monitor_smart_temp_sda_value' }, values: [[1, '38']] },
        { metric: { __name__: 'monitor_smart_reallocated_sda_value' }, values: [[1, '0']] },
      ],
    } as MonitoringMetricsResponse;
    const { container } = render(MonCurrentValues, {
      props: { metrics: data, checkType: 'smart_health' },
    });
    const items = Array.from(container.querySelectorAll('.mon-current-item')).map((e) =>
      e.textContent?.replace(/\s+/g, ' ').trim(),
    );
    expect(items).toEqual(['smart temp sda 38°C', 'smart reallocated sda 0']);
  });
});
