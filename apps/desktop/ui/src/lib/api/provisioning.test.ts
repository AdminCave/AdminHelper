// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { AuthSession } from '$lib/bridge/types';

vi.mock('$lib/bridge', () => ({ apiProxy: vi.fn(async () => ({})) }));

import * as bridge from '$lib/bridge';
import { provisioningApi } from './provisioning';

const session: AuthSession = {
  serverUrl: 'https://srv',
  username: 'admin',
  isAdmin: true,
};
const proxy = vi.mocked(bridge.apiProxy);

describe('provisioningApi', () => {
  beforeEach(() => proxy.mockClear());

  it('listTokens → GET /api/servers/:id/provision/tokens', async () => {
    await provisioningApi.listTokens(session, 's1');
    expect(proxy).toHaveBeenCalledWith('GET', '/api/servers/s1/provision/tokens', undefined);
  });

  it('createToken → POST /api/servers/:id/provision/token', async () => {
    await provisioningApi.createToken(session, 's1');
    expect(proxy).toHaveBeenCalledWith('POST', '/api/servers/s1/provision/token', undefined);
  });
  it('revokeToken → DELETE /api/servers/:id/provision/tokens/:token, both encoded', async () => {
    await provisioningApi.revokeToken(session, 'a/b', 't 1');
    expect(proxy).toHaveBeenCalledWith(
      'DELETE',
      '/api/servers/a%2Fb/provision/tokens/t%201',
      undefined,
    );
  });

  it('platforms → GET /api/provisioning/platforms', async () => {
    await provisioningApi.platforms(session);
    expect(proxy).toHaveBeenCalledWith('GET', '/api/provisioning/platforms', undefined);
  });

  it('progress → GET /api/servers/:id/provision/progress, id encoded', async () => {
    await provisioningApi.progress(session, 'a/b');
    expect(proxy).toHaveBeenCalledWith('GET', '/api/servers/a%2Fb/provision/progress', undefined);
  });
});
