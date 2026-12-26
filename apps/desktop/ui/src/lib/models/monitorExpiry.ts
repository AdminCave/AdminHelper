// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// What a check reports about a certificate or a domain (R-1886): what it looks at, who issued it
// and when it expires. No rating: that is the check's, on its object. One place for the shapes
// the sources use: an HTTPS check, the probes of the agent and the central checks.

import type { MonitorCheck } from '$lib/api/types';
import { probeDetails } from './checkDetails';
import { centralSensorOf } from './monitorCheck';

export interface Expiry {
  kind: 'certificate' | 'domain';
  /** URL, file, server name or domain; null when the check names none. */
  target: string | null;
  issuer: string | null;
  /** Unix seconds; null while the check has no date. */
  notAfter: number | null;
  /** Unix seconds of a report of whole days left, from which notAfter is counted: right to a day,
   *  and up to a day too early. There is no date to name, and it is not the moment it expires. */
  countedAt?: number;
  /** The check looks at this many certificates and reports the one that expires first. */
  count?: number;
}

const DAY_S = 86_400;

function isObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

const record = (v: unknown): Record<string, unknown> => (isObject(v) ? v : {});

function seconds(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null;
}

function text(v: unknown): string | null {
  return typeof v === 'string' && v.trim() ? v.trim() : null;
}

/** Unix seconds of an RFC 3339 time, as the central checks store their dates. */
function isoSeconds(v: unknown): number | null {
  const ms = typeof v === 'string' ? Date.parse(v) : NaN;
  return Number.isFinite(ms) ? ms / 1000 : null;
}

/**
 * The CN of a distinguished name as the agent sends it (Go `pkix.Name.String()`,
 * "CN=R11,O=Let's Encrypt,C=US"), else its O, else the text as it came. The HTTP
 * check already sends CN or O alone.
 */
export function issuerName(issuer: string | null): string | null {
  if (!issuer) return null;
  for (const attr of ['CN', 'O']) {
    const m = new RegExp(`(?:^|,)${attr}=((?:[^,\\\\]|\\\\.)*)`).exec(issuer);
    if (m && m[1]) return m[1].replace(/\\(.)/g, '$1');
  }
  return issuer;
}

function httpExpiry(check: MonitorCheck): Expiry | null {
  const cert = record(record(check.state?.details).cert);
  const notAfter = seconds(cert.not_after);
  // An HTTP check without TLS has no certificate to list.
  if (notAfter === null) return null;
  return {
    kind: 'certificate',
    target: text(check.config?.url),
    issuer: issuerName(text(cert.issuer)),
    notAfter,
  };
}

function probeExpiry(check: MonitorCheck): Expiry | null {
  const raw: unknown = check.config?.fields;
  const fields: unknown[] = Array.isArray(raw) ? raw : [];
  const details = probeDetails(check.state?.details);
  const values = details?.values ?? {};
  // A probe's target is an object ({kind, name, …}), unlike the string of ping/tcp.
  const params = record(check.config?.params);
  const target =
    text(params.path) ?? text(params.server_name) ?? text(record(check.config?.target).name);
  if (fields.includes('not_after')) {
    return {
      kind: 'certificate',
      target,
      issuer: issuerName(text(values.issuer)),
      notAfter: seconds(values.not_after),
    };
  }
  // The modules that look at a store or a virtual host report the days left alone. A field
  // min_days_left without a count of certificates is about something else (RDS licences).
  const many = fields.includes('certs') && fields.includes('min_days_left');
  if (!many && !fields.includes('served_days_left')) return null;
  const days = seconds(many ? values.min_days_left : values.served_days_left);
  const count = many ? seconds(values.certs) : null;
  if (count === 0) return null;
  const measured = seconds(details?.measured_ts) ?? seconds(details?.ts);
  return {
    kind: 'certificate',
    target: many ? null : target,
    issuer: null,
    ...(days === null || measured === null
      ? { notAfter: null }
      : { notAfter: measured + days * DAY_S, countedAt: measured }),
    ...(count === null ? {} : { count }),
  };
}

function centralExpiry(check: MonitorCheck): Expiry | null {
  const sensor = centralSensorOf(check.config);
  const details = record(check.state?.details);
  const host = text(check.config?.host);
  if (sensor === 'tls') {
    const port = check.config?.port;
    return {
      kind: 'certificate',
      target: host && typeof port === 'number' && port !== 443 ? `${host}:${port}` : host,
      issuer: issuerName(text(details.issuer)),
      notAfter: isoSeconds(details.not_after),
    };
  }
  if (sensor === 'rdap') {
    const rdap = record(details.rdap);
    return {
      kind: 'domain',
      target: text(rdap.domain) ?? host,
      issuer: null,
      notAfter: isoSeconds(rdap.expires),
    };
  }
  return null;
}

const READ: Partial<Record<MonitorCheck['checkType'], (check: MonitorCheck) => Expiry | null>> = {
  http: httpExpiry,
  probe: probeExpiry,
  central: centralExpiry,
};

/** By check id, the enabled checks that watch when something expires. A probe or a central check
 *  that failed to read the date stays, without it: its object says what is wrong. An HTTP check
 *  has no entry then: without a certificate it cannot be told from one without TLS. */
export function expiries(checks: readonly MonitorCheck[]): Map<string, Expiry> {
  return new Map(
    checks.flatMap((check): [string, Expiry][] => {
      const found = check.enabled === false ? null : READ[check.checkType]?.(check);
      return found ? [[check.id, found]] : [];
    }),
  );
}
