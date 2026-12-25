// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T7 (R-1886): what a check reports about a certificate or a domain.
// Pins each source with its own shape (HTTPS check, probes of the agent, central checks), that a
// check without a date stays in the list with what it looks at, and which checks are not about
// a certificate at all. It took over the cases of the former certificates tab.

import { describe, expect, it } from 'vitest';
import type { MonitorCheck } from '$lib/api/types';
import { expiries, issuerName, type Expiry } from './monitorExpiry';

const NOW = Date.UTC(2026, 11, 25, 12) / 1000;
const DAY = 86_400;
const iso = (s: number) => new Date(s * 1000).toISOString();

function check(id: string, over: object): MonitorCheck {
  return { id, name: id, enabled: true, config: {}, state: null, ...over } as MonitorCheck;
}

const https = (id: string, cert: object | null, over: object = {}) =>
  check(id, {
    checkType: 'http',
    config: { url: `https://${id}.example/` },
    state: { status: 'ok', details: cert ? { cert } : { status_code: 200 } },
    ...over,
  });

/** A probe of the agent; `values: null` stands for a report without values. */
const probe = (id: string, fields: string[], values: object | null, config: object = {}) =>
  check(id, {
    checkType: 'probe',
    config: { sensor: 'tls', fields, params: { server_name: `${id}.example` }, ...config },
    state: {
      status: 'ok',
      details: { sensor: 'tls', status: values ? 'ok' : 'denied', ts: NOW, values: values ?? {} },
    },
  });

const central = (id: string, config: object, details: object) =>
  check(id, { checkType: 'central', config, state: { status: 'ok', details } });

/** The one expiry of the check. */
function read(c: MonitorCheck): Expiry | undefined {
  const all = expiries([c]);
  expect([...all.keys()].filter((id) => id !== c.id)).toEqual([]);
  return all.get(c.id);
}

describe('expiries', () => {
  it('reads the certificate an HTTPS check saw', () => {
    expect(read(https('web', { not_after: NOW + 30 * DAY, issuer: "Let's Encrypt" }))).toEqual({
      kind: 'certificate',
      target: 'https://web.example/',
      issuer: "Let's Encrypt",
      notAfter: NOW + 30 * DAY,
    });
  });

  it('reads the certificate a probe saw, and keeps one that could not look', () => {
    expect(
      read(
        probe('tls', ['not_after', 'issuer'], {
          not_after: NOW + 10 * DAY,
          issuer: "CN=R11,O=Let's Encrypt,C=US",
        }),
      ),
    ).toEqual({
      kind: 'certificate',
      target: 'tls.example',
      issuer: 'R11',
      notAfter: NOW + 10 * DAY,
    });
    expect(
      read(
        probe('file', ['not_after'], null, {
          sensor: 'certfile',
          params: { path: '/etc/ssl/certs/mail.pem' },
        }),
      ),
    ).toEqual({
      kind: 'certificate',
      target: '/etc/ssl/certs/mail.pem',
      issuer: null,
      notAfter: null,
    });
    expect(
      read(
        probe(
          'host',
          ['not_after'],
          { not_after: NOW },
          { params: {}, target: { kind: 'host', name: 'pve-1' } },
        ),
      )?.target,
    ).toBe('pve-1');
  });

  it('counts the days of a check over several certificates from when it was measured', () => {
    expect(
      read(probe('store', ['certs', 'min_days_left'], { certs: 4, min_days_left: 12 })),
    ).toEqual({
      kind: 'certificate',
      target: null,
      issuer: null,
      notAfter: NOW + 12 * DAY,
      countedAt: NOW,
      count: 4,
    });
    // Nothing in the store, nothing to list.
    expect(read(probe('empty', ['certs', 'min_days_left'], { certs: 0 }))).toBeUndefined();
    // No report yet: the row says so with a dash instead of a date.
    expect(read(probe('denied', ['certs', 'min_days_left'], null))).toEqual({
      kind: 'certificate',
      target: null,
      issuer: null,
      notAfter: null,
    });
  });

  it('reads the days left of a served certificate', () => {
    expect(read(probe('vhost', ['served_days_left'], { served_days_left: 9 }))).toEqual({
      kind: 'certificate',
      target: 'vhost.example',
      issuer: null,
      notAfter: NOW + 9 * DAY,
      countedAt: NOW,
    });
  });

  it('leaves out days that are not those of a certificate', () => {
    // The licences of a terminal server run out too.
    expect(read(probe('rds', ['min_days_left'], { min_days_left: 9 }))).toBeUndefined();
  });

  it('reads the certificate a central check saw, with the port where it is not 443', () => {
    const details = {
      not_after: iso(NOW + 30 * DAY),
      issuer: "CN=R11,O=Let's Encrypt,C=US",
    };
    expect(
      read(central('web', { sensor: 'tls', host: 'web.example', port: 443 }, details)),
    ).toEqual({
      kind: 'certificate',
      target: 'web.example',
      issuer: 'R11',
      notAfter: NOW + 30 * DAY,
    });
    // No handshake, no certificate: the row stays, its check says why.
    expect(read(central('mail', { sensor: 'tls', host: 'mail.example', port: 465 }, {}))).toEqual({
      kind: 'certificate',
      target: 'mail.example:465',
      issuer: null,
      notAfter: null,
    });
  });

  it('reads the domain of a central check', () => {
    expect(
      read(
        central(
          'reg',
          { sensor: 'rdap', host: 'www.example.org' },
          { rdap: { domain: 'example.org', expires: iso(NOW + 20 * DAY) } },
        ),
      ),
    ).toEqual({ kind: 'domain', target: 'example.org', issuer: null, notAfter: NOW + 20 * DAY });
    expect(read(central('new', { sensor: 'rdap', host: 'example.net' }, {}))).toEqual({
      kind: 'domain',
      target: 'example.net',
      issuer: null,
      notAfter: null,
    });
  });

  it('leaves out what is disabled or has no expiry', () => {
    const cert = { not_after: NOW + DAY };
    const checks = [
      https('off', cert, { enabled: false }),
      { ...probe('off-tls', ['not_after'], cert), enabled: false },
      https('plain', null),
      probe('load', ['load1'], { load1: 0.2 }),
      central('dns', { sensor: 'dns', host: 'example.org' }, {}),
      check('ping', { checkType: 'ping', config: { target: '192.0.2.1' } }),
    ];
    expect([...expiries(checks).keys()]).toEqual([]);
  });
});

describe('issuerName', () => {
  it('takes the CN, else the O of a distinguished name, else the text', () => {
    expect(issuerName("CN=R11,O=Let's Encrypt,C=US")).toBe('R11');
    expect(issuerName('OU=Unit,O=Acme\\, Inc.,C=DE')).toBe('Acme, Inc.');
    expect(issuerName('CN=,O=Fallback')).toBe('Fallback');
    expect(issuerName('C=US')).toBe('C=US');
    expect(issuerName('R11')).toBe('R11');
    expect(issuerName(null)).toBeNull();
  });
});
