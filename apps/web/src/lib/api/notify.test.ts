// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect, vi, beforeEach } from 'vitest';

vi.mock('./client', () => ({ http: { post: vi.fn(() => Promise.resolve({})) } }));

import { http } from './client';
import { testChannel, testTemplate } from './notify';
import type { NotifyChannelTest, NotifyTemplateTest } from './types';

describe('notify api', () => {
  beforeEach(() => vi.clearAllMocks());

  it('waits for a channel test longer than the server send deadline (R-2091)', async () => {
    const data: NotifyChannelTest = { channel: 'telegram', target: '123456' };
    await testChannel(data);
    expect(http.post).toHaveBeenCalledWith('/api/admin/notify/channels/test', data, {
      timeoutMs: 45_000,
    });
  });

  it('waits for a template test longer than the server send deadline (R-2091)', async () => {
    const data: NotifyTemplateTest = { target: 'admin@example.invalid' };
    await testTemplate(data);
    expect(http.post).toHaveBeenCalledWith('/api/admin/notify/template/test', data, {
      timeoutMs: 45_000,
    });
  });
});
