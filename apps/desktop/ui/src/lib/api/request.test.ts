// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { AuthSession } from '$lib/bridge/types';

vi.mock('$lib/bridge', () => ({ apiProxy: vi.fn(async () => ({ ok: true })) }));
vi.mock('$lib/stores/session', async () => {
  const { writable } = await import('svelte/store');
  return { sessionStore: writable({ settings: { allowSelfSignedCerts: true } }) };
});

import * as bridge from '$lib/bridge';
import { apiRequest, asList } from './request';

const session: AuthSession = {
  serverUrl: 'https://srv',
  username: 'admin',
  isAdmin: true,
};
const proxy = vi.mocked(bridge.apiProxy);

describe('apiRequest', () => {
  beforeEach(() => proxy.mockClear());

  it('forwards method + path, and the Rust session picks server and token', async () => {
    await apiRequest(session, 'GET', '/api/x');
    expect(proxy).toHaveBeenCalledWith('GET', '/api/x', undefined);
  });

  it('serializes a body to JSON', async () => {
    await apiRequest(session, 'POST', '/api/x', { a: 1 });
    expect(proxy).toHaveBeenCalledWith('POST', '/api/x', '{"a":1}');
  });

  it('passes undefined (not the string "undefined") when there is no body', async () => {
    await apiRequest(session, 'DELETE', '/api/x/1');
    expect(proxy).toHaveBeenCalledWith('DELETE', '/api/x/1', undefined);
  });

  it('sends no certificate choice: the sign-in fixed it in the Rust session (R-0430)', async () => {
    // Self-signed certificates are allowed in the settings mocked above.
    await apiRequest(session, 'GET', '/api/y');
    expect(proxy.mock.calls.at(-1)).toEqual(['GET', '/api/y', undefined]);
  });

  it('returns the proxy payload unchanged', async () => {
    const r = await apiRequest<{ ok: boolean }>(session, 'GET', '/api/z');
    expect(r).toEqual({ ok: true });
  });

  it('rejects after the backstop timeout if the proxy never resolves (4.4)', async () => {
    vi.useFakeTimers();
    try {
      proxy.mockReturnValueOnce(new Promise(() => {})); // never resolves
      const p = apiRequest(session, 'GET', '/api/hang');
      p.catch(() => {}); // pre-attach so the rejection isn't reported as unhandled
      await vi.advanceTimersByTimeAsync(90_000);
      await expect(p).rejects.toThrow('Request timed out');
    } finally {
      vi.useRealTimers();
    }
  });

  it('says a timed-out write may have gone through, a read just timed out', async () => {
    vi.useFakeTimers();
    try {
      proxy.mockReturnValueOnce(new Promise(() => {}));
      const p = apiRequest(session, 'POST', '/api/w', { a: 1 });
      p.catch(() => {});
      await vi.advanceTimersByTimeAsync(90_000);
      await expect(p).rejects.toThrow('result is unknown');
    } finally {
      vi.useRealTimers();
    }
  });

  it('ignores the answer that arrives after the timeout', async () => {
    vi.useFakeTimers();
    try {
      let late: (v: unknown) => void = () => {};
      proxy.mockReturnValueOnce(new Promise((r) => (late = r)));
      const p = apiRequest(session, 'GET', '/api/late');
      p.catch(() => {});
      await vi.advanceTimersByTimeAsync(90_000);
      late({ ok: true });
      await expect(p).rejects.toThrow('Request timed out');
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('asList', () => {
  it('keeps an array and turns anything else into an empty list', () => {
    expect(asList<number>([1, 2])).toEqual([1, 2]);
    expect(asList(null)).toEqual([]);
    expect(asList({ detail: 'x' })).toEqual([]);
    expect(asList('<html>')).toEqual([]);
  });
});
