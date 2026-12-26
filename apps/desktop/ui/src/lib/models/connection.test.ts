// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect } from 'vitest';
import {
  normalizeConnection,
  parseTags,
  validateConnection,
  toCardMeta,
  displayUrl,
  emptyConnection,
  DEFAULT_PORTS,
  ownTextOf,
  shownName,
} from './connection';

describe('normalizeConnection', () => {
  it('trims strings and converts empty to null', () => {
    const out = normalizeConnection({
      name: '  Hetzner ',
      kind: 'ssh',
      host: '  example.com  ',
      username: '',
      domain: '',
    });
    expect(out.name).toBe('Hetzner');
    expect(out.host).toBe('example.com');
    expect(out.username).toBeNull();
    expect(out.domain).toBeNull();
  });

  it('parses port from string or number', () => {
    expect(normalizeConnection({ kind: 'ssh', port: '2222' as unknown as number }).port).toBe(2222);
    expect(normalizeConnection({ kind: 'ssh', port: 22 }).port).toBe(22);
    expect(normalizeConnection({ kind: 'ssh', port: '' as unknown as number }).port).toBeNull();
  });

  it('drops out-of-range and non-integer ports to null (4.104)', () => {
    expect(normalizeConnection({ kind: 'ssh', port: -1 }).port).toBeNull();
    expect(normalizeConnection({ kind: 'ssh', port: 0 }).port).toBeNull();
    expect(normalizeConnection({ kind: 'ssh', port: 99999 }).port).toBeNull();
    expect(normalizeConnection({ kind: 'ssh', port: 22.5 }).port).toBeNull();
    // Boundaries stay valid.
    expect(normalizeConnection({ kind: 'ssh', port: 1 }).port).toBe(1);
    expect(normalizeConnection({ kind: 'ssh', port: 65535 }).port).toBe(65535);
  });

  it('drops empty tags and trims them', () => {
    const out = normalizeConnection({ kind: 'ssh', tags: [' a ', '', 'b'] });
    expect(out.tags).toEqual(['a', 'b']);
  });

  it('generates stable id when missing', () => {
    const out = normalizeConnection({ name: 'x', kind: 'ssh' });
    expect(typeof out.id).toBe('string');
    expect(out.id.length).toBeGreaterThan(0);
  });
});

describe('parseTags', () => {
  it('splits on comma and trims', () => {
    expect(parseTags('a, b ,,c')).toEqual(['a', 'b', 'c']);
    expect(parseTags('')).toEqual([]);
  });

  it('de-duplicates (audit 2.22: connection previously skipped the Set)', () => {
    expect(parseTags('a, a, b ,a')).toEqual(['a', 'b']);
  });
});

describe('validateConnection', () => {
  it('rejects empty name', () => {
    const c = emptyConnection('ssh');
    expect(validateConnection(c).ok).toBe(false);
  });

  it('web needs url', () => {
    const c = { ...emptyConnection('web'), name: 'Docs' };
    expect(validateConnection(c).ok).toBe(false);
    c.url = 'https://x';
    expect(validateConnection(c).ok).toBe(true);
  });

  it('web rejects non-http(s) schemes (3.67)', () => {
    const c = { ...emptyConnection('web'), name: 'Docs', url: 'javascript:alert(1)' };
    expect(validateConnection(c).ok).toBe(false);
    c.url = 'file:///etc/passwd';
    expect(validateConnection(c).ok).toBe(false);
    c.url = 'not a url';
    expect(validateConnection(c).ok).toBe(false);
    c.url = 'http://ok.example';
    expect(validateConnection(c).ok).toBe(true);
    c.url = 'example.com'; // bare domain: backend prepends https://, so accept it too
    expect(validateConnection(c).ok).toBe(true);
  });

  it('web takes host:port without scheme as the backend does (R-1972)', () => {
    const c = { ...emptyConnection('web'), name: 'Docs', url: 'nas.example:8080' };
    expect(validateConnection(c).ok).toBe(true);
    c.url = 'localhost:5000/path';
    expect(validateConnection(c).ok).toBe(true);
    c.url = '192.0.2.4:8443';
    expect(validateConnection(c).ok).toBe(true);
    c.url = 'javascript:alert';
    expect(validateConnection(c).ok).toBe(false);
    c.url = 'mailto://x@y';
    expect(validateConnection(c).ok).toBe(false);
  });

  it.each([
    'https:/example.com',
    ' HTTPS:/example.com',
    'https:example.com',
    'http:\\\\example.com',
    'https:/example.com/?next=https://example.org',
    'ftp:/example.com',
    'https//example.com',
    '//https:/example.com',
    '\u200bhttps:/example.com',
    'ht\ttps:/example.com',
    'https:8080',
    'https:user:pw@example.com',
  ])('web rejects an incomplete scheme as the backend does: %j', (url) => {
    expect(validateConnection({ ...emptyConnection('web'), name: 'Docs', url }).ok).toBe(false);
  });

  it.each(['HTTP://example.com', 'https.example/x:/y', 'https://https/x'])(
    'web takes %s',
    (url) => {
      expect(validateConnection({ ...emptyConnection('web'), name: 'Docs', url }).ok).toBe(true);
    },
  );

  it('ssh/rdp need host', () => {
    const c = { ...emptyConnection('ssh'), name: 'srv' };
    expect(validateConnection(c).ok).toBe(false);
    c.host = '192.0.2.4';
    expect(validateConnection(c).ok).toBe(true);
  });
});

describe('toCardMeta', () => {
  it('uses default port when missing', () => {
    const c = { ...emptyConnection('ssh'), name: 'srv', host: '192.0.2.4', username: 'root' };
    expect(toCardMeta(c)).toBe(`root@192.0.2.4:${DEFAULT_PORTS.ssh}`);
  });
  it('uses url for web', () => {
    const c = { ...emptyConnection('web'), url: 'https://x' };
    expect(toCardMeta(c)).toBe('https://x');
  });
});

// A stored URL may carry user and password; no display shows them (R-2070).
describe('displayUrl', () => {
  it('drops user and password and keeps the rest', () => {
    expect(displayUrl('https://admin:s3cret@portal.example:8443/ui/?a=1#x')).toBe(
      'https://portal.example:8443/ui/?a=1#x',
    );
    expect(displayUrl('http://admin@portal.example/')).toBe('http://portal.example/');
  });
  it('keeps a URL without user unchanged', () => {
    expect(displayUrl('https://portal.example')).toBe('https://portal.example');
    expect(displayUrl('intranet.example')).toBe('intranet.example');
    expect(displayUrl('nas:/x@y')).toBe('nas:/x@y');
  });
  it('drops user and password from a URL without scheme', () => {
    expect(displayUrl('admin:s3cret@intranet.example/x')).toBe('intranet.example/x');
    expect(displayUrl('admin:p@ss@intranet.example/x@y')).toBe('intranet.example/x@y');
    expect(displayUrl('//admin:pw@intranet.example/')).toBe('//intranet.example/');
  });
  it.each([
    ['https://admin:s3/cret@portal.example/ui', 'https://portal.example/ui'],
    ['https://admin:s3#cret@portal.example/ui', 'https://portal.example/ui'],
    ['https://admin:s3?cret@portal.example/ui', 'https://portal.example/ui'],
    ['https:/admin:s3/cret@portal.example', 'https:/portal.example'],
    ['HTTP:admin:s3/cret@portal.example', 'HTTP:portal.example'],
    ['admin:s3/cret@portal.example', 'portal.example'],
    ['admin:s3 cret@portal.example/x@y', 'portal.example/x@y'],
    ['//admin:s3 c/ret@portal.example', '//portal.example'],
  ])('drops user and password with unencoded characters: %s', (url, shown) => {
    expect(displayUrl(url)).toBe(shown);
  });
  it('is empty for no URL', () => {
    expect(displayUrl(null)).toBe('');
    expect(displayUrl(undefined)).toBe('');
  });
  it('is what the card shows for web', () => {
    const c = { ...emptyConnection('web'), url: 'https://admin:s3cret@x.example/' };
    expect(toCardMeta(c)).toBe('https://x.example/');
  });
});

describe('display names of a server (R-1210)', () => {
  it('shownName mirrors the server: own text, else the kind, FRP marked', () => {
    expect(shownName('web01.example.org', ' root ', 'ssh')).toBe('web01.example.org · root');
    expect(shownName('web01.example.org', '', 'rdp')).toBe('web01.example.org · RDP');
    expect(shownName('web01.example.org', '', 'web', true)).toBe('web01.example.org · Web (FRP)');
  });

  const server = {
    name: 'web01.example.org',
    connections: [{ id: 'c-label', label: 'backup' }],
  };

  it('ownTextOf takes the stored label from the server list', () => {
    const c = { id: 'c-label', name: 'web01.example.org · backup', kind: 'ssh' as const };
    expect(ownTextOf(c, server)).toBe('backup');
  });

  it('ownTextOf reads a connection the list lacks back from its display name', () => {
    const own = { id: 'c-x', name: 'web01.example.org · root (FRP)', kind: 'ssh' as const };
    const none = { id: 'c-y', name: 'web01.example.org · RDP', kind: 'rdp' as const };
    const other = { id: 'c-z', name: 'Prod-Gateway', kind: 'ssh' as const };
    expect(ownTextOf(own, server)).toBe('root');
    expect(ownTextOf(none, server)).toBe('');
    expect(ownTextOf(other, server)).toBe('Prod-Gateway');
    expect(ownTextOf(other, undefined)).toBe('Prod-Gateway');
  });
});
