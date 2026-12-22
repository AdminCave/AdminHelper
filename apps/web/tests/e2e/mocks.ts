// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import type { Page, Route } from '@playwright/test';

interface JsonOk {
  status?: number;
  body: unknown;
}

function json({ status = 200, body }: JsonOk): Parameters<Route['fulfill']>[0] {
  return {
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  };
}

// Baut Regex, der NUR Origin-gebundene /api/... Pfade matcht (nicht Vite-Source
// wie /src/lib/api/*). Grund: der Glob `**/api/**` ist nicht pfad-anchored und
// verschluckt auch Source-Module, wodurch JS mit JSON-MIME geliefert wird und
// main.ts nicht bootet.
export function api(path: string): RegExp {
  const escaped = path.replace(/[.+?^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*');
  return new RegExp(`^https?://[^/]+/api/${escaped}(\\?.*)?$`);
}

const ADMIN_USER = {
  id: 1,
  username: 'admin',
  is_admin: true,
  created_at: '2025-01-01T00:00:00Z',
  server_ids: [],
};

// GET /api/auth/me answers UserMe — five fields, not the full user row. The
// mock used to hand back ADMIN_USER here, so the suite could not have caught a
// UI that reads created_at/server_ids from a place that never sends them.
/** A UserMe body — five fields, the shape GET /api/auth/me declares. Exported so
 * a spec that overrides the route describes it once, here, and not a second time
 * beyond the reach of mocks.contract.test.ts. */
export const userMe = (id: number, username: string, isAdmin: boolean) => ({
  id,
  username,
  is_admin: isAdmin,
  idle_timeout_minutes: 30,
  version: '0.0.0-test',
});

const ADMIN_ME = userMe(ADMIN_USER.id, ADMIN_USER.username, ADMIN_USER.is_admin);

// What the three DELETE routes answer (declared 204 by the server); MOCK_FIXTURES pins it.
const NO_CONTENT = 204;

// POST /api/auth/logout answers 200 with LogoutOut (auth_router.py), not 204.
const LOGOUT = { detail: 'Logged out' };

const TOKENS = {
  access_token: 'test-access-token',
  refresh_token: 'test-refresh-token',
  token_type: 'bearer',
};

// One certificate per traffic light, and an agent whose server is gone (R-1022).
const CERTIFICATES = {
  infrastructure: [
    {
      name: 'gateway',
      subject: 'CN=gateway',
      fingerprint: 'aa'.repeat(32),
      not_after: '2026-01-20T00:00:00Z',
      days_left: 20,
      status: 'warning',
    },
    {
      name: 'root',
      subject: 'CN=AdminHelper Root CA',
      fingerprint: 'bb'.repeat(32),
      not_after: '2036-01-01T00:00:00Z',
      days_left: 3650,
      status: 'ok',
    },
  ],
  agents: [
    {
      server_id: 's1',
      server_name: 'web-01',
      fingerprint: 'cc'.repeat(32),
      not_after: '2026-01-04T00:00:00Z',
      days_left: 3,
      status: 'critical',
    },
    {
      server_id: 's-gone',
      server_name: null,
      fingerprint: 'dd'.repeat(32),
      not_after: '2026-03-01T00:00:00Z',
      days_left: 59,
      status: 'ok',
    },
  ],
};

// The panel leaves the relay to the .env and keeps a password; no secret is unreadable (R-1531).
const NOTIFY_CHANNELS = {
  smtpHost: null,
  smtpPort: null,
  smtpUser: null,
  smtpFrom: null,
  privateTargets: null,
  passwordSet: true,
  tokenSet: false,
  sources: {
    smtp_host: 'env',
    smtp_port: 'env',
    smtp_user: 'none',
    smtp_password: 'panel',
    smtp_from: 'env',
    telegram_token: 'none',
    private_targets: 'none',
  },
  unreadable: [],
  effective: {
    smtpHost: 'relay.example',
    smtpPort: 587,
    smtpUser: '',
    smtpFrom: 'hub@example.com',
    privateTargets: [],
  },
  updatedAt: null,
  updatedBy: null,
};

// The default design: nothing stored, no logo (R-1533).
const NOTIFY_TEMPLATE = {
  subjectPrefix: '',
  fromName: '',
  html: '',
  text: '',
  logoSet: false,
  logoType: null,
  placeholders: ['title', 'body', 'severity', 'category', 'time', 'source', 'logo'],
  updatedAt: null,
  updatedBy: null,
};

const AUDIT_ROWS: Record<string, unknown>[] = [
  {
    id: 2,
    timestamp: '2026-01-02T00:00:00Z',
    actorType: 'user',
    actorId: null,
    actorLabel: 'admin',
    action: 'server.created',
    objectType: 'server',
    objectId: null,
    objectLabel: 'srv-a',
    sourceIp: null,
    status: 'success',
    detail: null,
  },
  {
    id: 1,
    timestamp: '2026-01-01T00:00:00Z',
    actorType: 'user',
    actorId: null,
    actorLabel: 'admin',
    action: 'user.created',
    objectType: 'user',
    objectId: null,
    objectLabel: 'bob',
    sourceIp: null,
    status: 'success',
    detail: null,
  },
];

// The response shapes, as functions, so mockApi and MOCK_FIXTURES below cannot
// drift apart: the fixture table is these same builders called with example
// input, not a hand-kept second copy of the bodies.
const makeUser = (body: Record<string, unknown>, id: number): Record<string, unknown> => ({
  id,
  username: body.username,
  is_admin: body.is_admin ?? false,
  created_at: '2026-01-01T00:00:00Z',
  server_ids: body.server_ids ?? [],
});

const makeApiKey = (body: Record<string, unknown>, id: number): Record<string, unknown> => ({
  id,
  name: body.name,
  permission: body.permission,
  created_at: '2026-01-01T00:00:00Z',
});

// The create response carries the secret exactly once (ApiKeyCreateResult.key).
const makeApiKeyCreated = (body: Record<string, unknown>, id: number): Record<string, unknown> => ({
  id,
  name: body.name,
  permission: body.permission,
  key: `ah_e2e_${id}`,
});

// HookResponse — what the list and the toggle answer with. No `script`: that
// field lives on HookDetailResponse, which the UI fetches per hook when editing.
const makeHook = (body: Record<string, unknown>, id: string): Record<string, unknown> => ({
  id,
  name: body.name,
  hook_type: body.hook_type,
  enabled: true,
});

// HookCreatedResponse — the script plus a one-time token (revealed once).
const makeHookCreated = (body: Record<string, unknown>, id: string): Record<string, unknown> => ({
  ...makeHook(body, id),
  script: body.script,
  token: body.hook_type === 'webhook' ? `whk_${id}` : null,
});

// The grant POST /api/enrollment/token/for answers with (router.py _mint_token).
// expiresAt counts from a fixed instant, not from now, so a spec can assert the
// rendered expiry of the validity it picked.
const makeEnrollmentGrant = (body: Record<string, unknown>): Record<string, unknown> => ({
  token: `enr_e2e_${body.username}`,
  subjectId: body.username,
  scope: 'access',
  browser: body.browser ?? false,
  enrollPort: 8444,
  expiresAt: new Date(Date.UTC(2026, 0, 1) + Number(body.ttl_minutes ?? 10) * 60_000)
    .toISOString()
    .replace('.000Z', 'Z'),
});

// FrpServerConfigOut — every key the server sends, the unset ones as null. GET never
// returns the stored secret (`_token`).
const frpPub = (c: Record<string, unknown>): Record<string, unknown> => ({
  id: c.id,
  name: c.name,
  serverAddr: c.serverAddr,
  bindPort: c.bindPort,
  vhostHttpsPort: null,
  authToken: null,
  subdomainHost: null,
  maxPortsPerClient: null,
  dashboardPort: null,
  dashboardUser: null,
  dashboardPassword: null,
  extraConfig: null,
  createdAt: '2026-01-01T00:00:00',
  updatedAt: '2026-01-01T00:00:00',
});

const FRP_EXAMPLE = {
  id: 'frp-1',
  name: 'edge',
  serverAddr: 'frp.example.com',
  bindPort: 7000,
  _token: 'secret',
};

// FrpSupervisorStatus as GET /api/frp/supervisor-status answers it: without an FRP
// config the supervisor waits, with one it runs it. Fixed instants, not now, so
// the rendered times and the screenshot stay the same.
const makeSupervisorStatus = (hasConfig: boolean): Record<string, unknown> =>
  hasConfig
    ? {
        state: 'running',
        reason: 'none',
        since: '2026-01-01T00:00:05Z',
        stale: false,
        lastEvent: 'started',
        lastEventAt: '2026-01-01T00:00:05Z',
        publishedBindPort: 7000,
      }
    : {
        state: 'waiting',
        reason: 'config_missing',
        since: '2026-01-01T00:00:00Z',
        stale: false,
        lastEvent: null,
        lastEventAt: null,
        publishedBindPort: 7000,
      };

export interface MockFixture {
  method: 'GET' | 'POST' | 'PUT' | 'DELETE';
  /** Path below /api, in OpenAPI template form where it carries an id. */
  path: string;
  status: number;
  body: unknown;
}

/**
 * Every mockApi response body with checkable content, as data.
 *
 * The E2E mocks are a second description of the server API, and nothing checked
 * them against the first — a renamed response field kept the Playwright suite
 * green while the real app broke. src/lib/api/mocks.contract.test.ts pins this
 * table to apps/server/tests/openapi.snapshot.json, including each fixture's status.
 * 204 fixtures carry no body, so only their status is compared.
 */
export const MOCK_FIXTURES: MockFixture[] = [
  { method: 'POST', path: 'auth/logout', status: 200, body: LOGOUT },
  { method: 'DELETE', path: 'users/{user_id}', status: NO_CONTENT, body: undefined },
  { method: 'DELETE', path: 'api-keys/{key_id}', status: NO_CONTENT, body: undefined },
  { method: 'DELETE', path: 'hooks/{hook_id}', status: NO_CONTENT, body: undefined },
  { method: 'POST', path: 'auth/login', status: 200, body: TOKENS },
  { method: 'POST', path: 'auth/refresh', status: 200, body: TOKENS },
  { method: 'GET', path: 'auth/me', status: 200, body: ADMIN_ME },
  { method: 'GET', path: 'users', status: 200, body: [ADMIN_USER] },
  {
    method: 'POST',
    path: 'users',
    status: 201,
    body: makeUser({ username: 'bob', is_admin: false, server_ids: [] }, 101),
  },
  {
    method: 'GET',
    path: 'api-keys',
    status: 200,
    body: [makeApiKey({ name: 'ci', permission: 'read' }, 201)],
  },
  {
    method: 'POST',
    path: 'api-keys',
    status: 201,
    body: makeApiKeyCreated({ name: 'ci', permission: 'read' }, 201),
  },
  {
    method: 'GET',
    path: 'hooks',
    status: 200,
    body: [makeHook({ name: 'h', hook_type: 'webhook', script: 'print(1)' }, 'hook-1')],
  },
  {
    method: 'POST',
    path: 'hooks',
    status: 201,
    body: makeHookCreated({ name: 'h', hook_type: 'webhook', script: 'print(1)' }, 'hook-1'),
  },
  {
    method: 'POST',
    path: 'hooks/{hook_id}/toggle',
    status: 200,
    body: makeHook({ name: 'h', hook_type: 'webhook', script: 'print(1)' }, 'hook-1'),
  },
  { method: 'GET', path: 'frp/server-config', status: 200, body: [frpPub(FRP_EXAMPLE)] },
  { method: 'POST', path: 'frp/server-config', status: 201, body: frpPub(FRP_EXAMPLE) },
  {
    method: 'PUT',
    path: 'frp/server-config/{config_id}',
    status: 200,
    body: frpPub(FRP_EXAMPLE),
  },
  { method: 'GET', path: 'audit', status: 200, body: AUDIT_ROWS },
  { method: 'GET', path: 'enrollment/certificates', status: 200, body: CERTIFICATES },
  { method: 'GET', path: 'admin/notify/channels', status: 200, body: NOTIFY_CHANNELS },
  { method: 'GET', path: 'admin/notify/template', status: 200, body: NOTIFY_TEMPLATE },
  { method: 'GET', path: 'frp/status', status: 200, body: { proxies: [], total: 0 } },
  { method: 'GET', path: 'frp/supervisor-status', status: 200, body: makeSupervisorStatus(false) },
  { method: 'GET', path: 'frp/supervisor-status', status: 200, body: makeSupervisorStatus(true) },
  {
    method: 'POST',
    path: 'enrollment/token/for',
    status: 200,
    body: makeEnrollmentGrant({ username: 'bob', ttl_minutes: 10 }),
  },
  {
    method: 'GET',
    path: 'servers/summary',
    status: 200,
    body: [{ id: 's1', name: 'web-01', hostname: 'web-01.example' }],
  },
];

export async function mockApi(page: Page): Promise<void> {
  // Stateful In-Memory-"DB" pro Test: POST/DELETE mutieren den Stand, GET
  // liefert ihn aus — noetig fuer CRUD-Roundtrips (anlegen -> Liste -> loeschen).
  const db = {
    users: [{ ...ADMIN_USER }] as Record<string, unknown>[],
    apikeys: [] as Record<string, unknown>[],
    hooks: [] as Record<string, unknown>[],
    // FRP server-config is a singleton (0 or 1). `_token` is the stored secret,
    // never returned by GET — used to prove an edit with an empty token keeps it.
    frp: [] as Record<string, unknown>[],
    audit: AUDIT_ROWS.map((row) => ({ ...row })),
  };
  let seq = 1;

  // Playwright prueft Routes in LIFO-Reihenfolge (zuletzt registriert zuerst),
  // deshalb wird der generische Fallback ZUERST angelegt und von den spezifischen
  // Handlern unten ueberschrieben.
  // An unmocked API call must break the test loudly, not silently return [] — else a
  // forgotten mock (or a new endpoint) renders an empty list and the test passes blind (6.93).
  await page.route(/^https?:\/\/[^/]+\/api\//, async (route) => {
    return route.fulfill({
      status: 500,
      contentType: 'application/json',
      body: JSON.stringify({
        detail: `unmocked: ${route.request().method()} ${route.request().url()}`,
      }),
    });
  });

  await page.route(api('auth/login'), async (route) => route.fulfill(json({ body: TOKENS })));
  await page.route(api('auth/refresh'), async (route) => route.fulfill(json({ body: TOKENS })));
  await page.route(api('auth/me'), async (route) => route.fulfill(json({ body: ADMIN_ME })));
  await page.route(api('auth/logout'), async (route) => route.fulfill(json({ body: LOGOUT })));

  // The user modal fetches the server summary; empty is fine for the current suites.
  // Any other unmocked /api call now 500s loudly instead of silently returning [] (6.93).
  await page.route(api('servers/summary'), async (route) => route.fulfill(json({ body: [] })));

  await page.route(api('users'), async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      const created = makeUser(body, 100 + seq++);
      db.users.push(created);
      return route.fulfill(json({ status: 201, body: created }));
    }
    return route.fulfill(json({ body: db.users }));
  });
  await page.route(api('users/*'), async (route) => {
    if (route.request().method() === 'DELETE') {
      const id = Number(new URL(route.request().url()).pathname.split('/').pop());
      db.users = db.users.filter((u) => u.id !== id);
      return route.fulfill({ status: NO_CONTENT, body: '' });
    }
    return route.fallback();
  });
  await page.route(api('api-keys'), async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      const id = 200 + seq++;
      db.apikeys.push(makeApiKey(body, id));
      return route.fulfill(json({ status: 201, body: makeApiKeyCreated(body, id) }));
    }
    return route.fulfill(json({ body: db.apikeys }));
  });
  await page.route(api('api-keys/*'), async (route) => {
    if (route.request().method() === 'DELETE') {
      const id = Number(new URL(route.request().url()).pathname.split('/').pop());
      db.apikeys = db.apikeys.filter((k) => k.id !== id);
      return route.fulfill({ status: NO_CONTENT, body: '' });
    }
    return route.fallback();
  });
  await page.route(api('hooks'), async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      const id = `hook-${seq++}`;
      db.hooks.push(makeHook(body, id));
      return route.fulfill(json({ status: 201, body: makeHookCreated(body, id) }));
    }
    return route.fulfill(json({ body: db.hooks }));
  });
  await page.route(api('hooks/*'), async (route) => {
    const method = route.request().method();
    const parts = new URL(route.request().url()).pathname.split('/');
    if (method === 'DELETE') {
      db.hooks = db.hooks.filter((h) => h.id !== parts.pop());
      return route.fulfill({ status: NO_CONTENT, body: '' });
    }
    if (method === 'POST' && parts.pop() === 'toggle') {
      const hook = db.hooks.find((h) => h.id === parts.pop());
      if (hook) hook.enabled = !hook.enabled;
      return route.fulfill(json({ body: hook ?? {} }));
    }
    return route.fallback();
  });

  // FRP-Server-Config: a singleton (POST creates, PUT edits). GET never returns
  // the secret; a PUT that omits auth_token must keep the stored one.
  await page.route(api('frp/server-config'), async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      const id = `frp-${seq++}`;
      db.frp = [
        {
          id,
          name: body.name,
          serverAddr: body.server_addr,
          bindPort: body.bind_port,
          _token: (body.auth_token as string) || `auto_${id}`,
        },
      ];
      return route.fulfill(json({ status: 201, body: frpPub(db.frp[0]) }));
    }
    return route.fulfill(json({ body: db.frp.map(frpPub) }));
  });
  await page.route(api('frp/server-config/*'), async (route) => {
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      const cfg = db.frp[0];
      if (cfg) {
        if (body.name !== undefined) cfg.name = body.name;
        if (body.server_addr !== undefined) cfg.serverAddr = body.server_addr;
        if (body.bind_port !== undefined) cfg.bindPort = body.bind_port;
        if (body.auth_token !== undefined && body.auth_token !== null) cfg._token = body.auth_token;
      }
      return route.fulfill(json({ body: cfg ? frpPub(cfg) : {} }));
    }
    return route.fallback();
  });

  // Audit trail (read-only); `action` is an exact match, like the server (audit/router.py).
  await page.route(api('audit'), async (route) => {
    const action = new URL(route.request().url()).searchParams.get('action');
    const rows = action ? db.audit.filter((e) => e.action === action) : db.audit;
    return route.fulfill(json({ body: rows }));
  });
  await page.route(api('frp/status*'), async (route) =>
    route.fulfill(json({ body: { proxies: [], total: 0 } })),
  );
  await page.route(api('frp/supervisor-status'), async (route) =>
    route.fulfill(json({ body: makeSupervisorStatus(db.frp.length > 0) })),
  );
  await page.route(api('enrollment/certificates'), async (route) =>
    route.fulfill(json({ body: CERTIFICATES })),
  );
  await page.route(api('admin/notify/channels'), async (route) =>
    route.fulfill(json({ body: NOTIFY_CHANNELS })),
  );
  await page.route(api('admin/notify/template'), async (route) =>
    route.fulfill(json({ body: NOTIFY_TEMPLATE })),
  );
  await page.route(api('enrollment/token/for'), async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    return route.fulfill(json({ body: makeEnrollmentGrant(body) }));
  });
}

// Note: there is no seedAuth() helper anymore. The access token lives only in
// memory now (no localStorage), so a session is established on load via the
// mocked POST /api/auth/refresh (which mockApi answers with valid tokens by
// default). Tests that need to be logged out override that route to 401.
