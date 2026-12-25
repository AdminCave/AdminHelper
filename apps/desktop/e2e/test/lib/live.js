// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Shared helpers for the live (real-stack) desktop specs: login + Infrastructure
// navigation + a few robust click/read primitives. Selectors are by structure
// (not i18n text) so they stay language-independent.
//
// Two modal markups coexist: the legacy editors (server / server-connection /
// tunnel / connection / playbook) use `.editor-overlay > .editor-panel`, while
// the migrated ones (monitoring) use the shared Modal primitive's
// `.modal-backdrop > .modal-panel`. MODAL/MODAL_PANEL match either, so a spec
// keeps working when its dialog is migrated (a stale `.editor-overlay` selector
// silently timed the monitoring specs out after that migration).

import { execFileSync } from "node:child_process";

// Container of any open dialog, legacy or migrated (see the header note).
export const MODAL = ":is(.editor-overlay, .modal-backdrop)";
export const MODAL_PANEL = ":is(.editor-panel, .modal-panel)";

export const SERVER_URL = process.env.AH_SERVER_URL;
export const USER = process.env.AH_ADMIN_USER;
export const PASS = process.env.AH_ADMIN_PASS;

// Device enrollment before the first login, and only when the orchestrator asked
// for it. With MTLS_ENFORCE=true the gateway sets ssl_verify_client on for :443,
// so a login WITHOUT an enrolled identity is rejected at the TLS handshake — that
// is why the capstone's desktop stage could never be green against an enforced
// stack. A permissive stack leaves the variable unset and this is a no-op.
//
// Deliberately NOT AH_ENROLL_TOKEN: the tunnel specs enroll inline with that one,
// and a second attempt would spend an already-consumed one-time token.
let enrolled = false;
export async function enrollIfAsked() {
  const token = process.env.AH_DESKTOP_ENROLL_TOKEN;
  if (!token || enrolled) return;
  await $(".login-card").waitForExist({ timeout: 30000 });
  // Ask the app, not this module: `enrolled` only remembers THIS node process,
  // and an enrollment token is one-time — a second redeem of a spent one fails.
  const already = await browser.execute(async () => {
    return window.__TAURI__.core
      .invoke("is_device_enrolled")
      .then((v) => v === true)
      .catch(() => false);
  });
  if (already) {
    enrolled = true;
    return;
  }
  const err = await browser.execute(
    async (url, tok) => {
      return window.__TAURI__.core
        .invoke("enroll_with_token", { serverUrl: url, token: tok, allowSelfSigned: true })
        .then(() => null)
        .catch((e) => String((e && e.message) || e));
    },
    SERVER_URL,
    token,
  );
  if (err) throw new Error(`enroll_with_token failed: ${err}`);
  enrolled = true;
}

// The server URL on the login card, in the login and in the enroll form. A workspace without
// a URL asks for one in a field; from its first successful sign-in or registration on, the URL
// is fixed and only shown (R-0431). With the field this fills in SERVER_URL, without it it
// checks that the workspace is fixed on the server of this stack. Rust spells the URL its own
// way (a path "/" added, user part, query values and fragment masked), so the origins are
// compared, as in workspace-add-server.live.js.
export async function fillServerUrlIfAsked() {
  if (!SERVER_URL) {
    throw new Error(
      "AH_SERVER_URL is not set: run the live specs through scripts/tests/desktop_e2e_*.sh",
    );
  }
  const field = '.login-card input[type="url"]';
  const shown = '.login-card [data-testid="workspace-url"]';
  await browser.waitUntil(
    async () => (await $(field).isExisting()) || (await $(shown).isExisting()),
    {
      timeout: 30000,
      timeoutMsg: "the login card shows neither a server URL field nor the URL of the workspace",
    },
  );
  if (await $(field).isExisting()) {
    await $(field).setValue(SERVER_URL);
    return;
  }
  const url = await $(shown).getText();
  if (new URL(url).origin !== new URL(SERVER_URL).origin) {
    throw new Error(`the workspace is fixed on ${url}, not on ${SERVER_URL}`);
  }
}

export async function login() {
  // Fail fast with a clear pointer to the wrapper: reading these unset from the env
  // otherwise surfaces as a cryptic setValue(undefined) after the ~20-min build.
  for (const [name, value] of Object.entries({
    AH_SERVER_URL: SERVER_URL,
    AH_ADMIN_USER: USER,
    AH_ADMIN_PASS: PASS,
  })) {
    if (!value) {
      throw new Error(
        `${name} ist nicht gesetzt — Live-Specs über scripts/tests/desktop_e2e_*.sh starten, nicht direkt.`,
      );
    }
  }
  // After the validation above, so a missing AH_SERVER_URL is named rather than
  // handed to the enroll command as `undefined`.
  await enrollIfAsked();
  await $(".login-card").waitForExist({ timeout: 30000 });
  await fillServerUrlIfAsked();
  // By field type, not position: a workspace with its URL has no URL field.
  await $('.login-card input[type="text"]').setValue(USER);
  await $('.login-card input[type="password"]').setValue(PASS);
  await browser.keys("Enter");
  await $(".sidebar-nav").waitForExist({ timeout: 30000 });
}

// Inject one event into the hub from the test runner (Node context, not the
// webview). The gateway answers /api/internal itself with 404 (R-1604), so the
// event goes in on the compose network: `docker compose exec` runs Python in the
// server container against its own uvicorn. The key is read from the container's
// environment there, never passed through argv or this process (3.19); the event
// travels on stdin. AH_E2E_COMPOSE is the wrapper the orchestration script writes.
// Returns the parsed { notified: N } so a spec can assert the admin was a recipient.
// `extra` adds or overrides fields of the event, e.g. incident_key and new_status:
// events of one key fold into one incident, new_status "ok" resolves it (R-1079).
const INJECT_PY = [
  "import os, sys, urllib.request",
  "req = urllib.request.Request('http://127.0.0.1:8080/api/internal/events', data=sys.stdin.buffer.read(), method='POST',",
  "    headers={'X-Internal-Key': os.environ['MONITOR_API_KEY'], 'Content-Type': 'application/json'})",
  "sys.stdout.write(urllib.request.urlopen(req, timeout=30).read().decode())",
].join("\n");

export function injectEvent(title, severity = "critical", extra = {}) {
  const out = execFileSync(
    process.env.AH_E2E_COMPOSE,
    ["exec", "-T", "server", "python", "-c", INJECT_PY],
    {
      encoding: "utf8",
      input: JSON.stringify({
        event_type: "e2e.sse.push",
        severity,
        category: "monitoring",
        title,
        ...extra,
      }),
    },
  );
  try {
    return JSON.parse(out);
  } catch {
    throw new Error(`injectEvent: unexpected response: ${out.slice(0, 200)}`);
  }
}

// The admin's access token from the Node runner, through the permissive gateway (-k).
// The login body (password) goes via stdin, not argv, so it can't leak into the test
// log through a curl error (3.19).
function adminToken() {
  const loginOut = execFileSync(
    "curl",
    [
      "-sk",
      "-X",
      "POST",
      `${SERVER_URL}/api/auth/login`,
      "-H",
      "Content-Type: application/json",
      "--data",
      "@-",
    ],
    {
      encoding: "utf8",
      input: JSON.stringify({ username: USER, password: PASS }),
    },
  );
  let token;
  try {
    token = JSON.parse(loginOut).access_token;
  } catch {
    throw new Error(
      `adminToken: login response not JSON: ${loginOut.slice(0, 120)}`,
    );
  }
  if (!token)
    throw new Error("adminToken: login returned no access_token");
  return token;
}

// Give the logged-in admin a scope=all notification subscription so an injected
// event resolves them as a recipient. A fresh user carries NO subscription and
// there is no default, so `ingest_event` resolves 0 recipients and the SSE push
// has no destination — the real reason the push spec was red (4.32). Runs from the
// Node runner through the permissive gateway (-k), unlike injectEvent, which
// execs into the server container. Secrets go via stdin, not argv, so they can't
// leak into the test log through a curl error (3.19): the login body (password) as
// `--data @-`, the Bearer token as `-H @-`.
export function ensureAllSubscription() {
  const token = adminToken();

  const prefs = JSON.stringify({
    email: null,
    telegram_chat_id: null,
    subscriptions: [{ scope_type: "all", min_severity: "info", enabled: true }],
  });
  execFileSync(
    "curl",
    [
      "-sk",
      "-X",
      "PUT",
      `${SERVER_URL}/api/users/me/notification-prefs`,
      "-H",
      "Content-Type: application/json",
      "-H",
      "@-",
      "--data",
      prefs,
    ],
    { encoding: "utf8", input: `Authorization: Bearer ${token}` },
  );
}

// The admin's devices as the server lists them (R-0224): GET /api/users, then
// /api/users/{id}/devices, each line with its id, revoked_at and revoked_reason. The
// Bearer token goes via stdin (`-H @-`), as in ensureAllSubscription.
export function adminDevices() {
  const token = adminToken();
  const get = (path) =>
    execFileSync("curl", ["-sk", `${SERVER_URL}${path}`, "-H", "@-"], {
      encoding: "utf8",
      input: `Authorization: Bearer ${token}`,
    });
  const list = (path) => {
    const out = get(path);
    let value;
    try {
      value = JSON.parse(out);
    } catch {
      value = null;
    }
    if (!Array.isArray(value))
      throw new Error(`adminDevices: ${path}: unexpected response: ${out.slice(0, 200)}`);
    return value;
  };
  const me = list("/api/users").find((u) => u.username === USER);
  if (!me) throw new Error(`adminDevices: no user ${USER}`);
  return list(`/api/users/${me.id}/devices`);
}

// The FRP tunnels as the server lists them to an admin (GET /api/frp/tunnels), each with its
// name and visitorPort. The Bearer token goes via stdin (`-H @-`), as in adminDevices.
export function adminTunnels() {
  const out = execFileSync("curl", ["-sk", `${SERVER_URL}/api/frp/tunnels`, "-H", "@-"], {
    encoding: "utf8",
    input: `Authorization: Bearer ${adminToken()}`,
  });
  let value;
  try {
    value = JSON.parse(out);
  } catch {
    value = null;
  }
  if (!Array.isArray(value))
    throw new Error(`adminTunnels: unexpected response: ${out.slice(0, 200)}`);
  return value;
}

export async function gotoInfrastructure() {
  // By stable nav id, not a positional index — a reordered sidebar would silently
  // click the wrong section (4.31).
  await $('.sidebar-nav [data-nav="infrastructure"]').click();
  await $(".srv-item").waitForExist({ timeout: 30000 }); // the seeded server auto-selects
}

// Open a server-detail tab by its stable id (overview | connections | tunnels |
// monitoring | provisioning), not a positional index a reordered tab list would
// silently mismap (4.31).
export async function openServerTab(tabId) {
  const tab = await $(`.srv-detail [role="tab"][data-tab="${tabId}"]`);
  await tab.waitForExist({ timeout: 30000 });
  await tab.click();
}

// A click as a user makes it: centred first, so the fixed status bar does not lie over it, and
// through WebDriver, whose hit test rejects a covered element that JS .click() would still hit.
export async function click(el) {
  await el.waitForExist({ timeout: 30000 });
  await el.scrollIntoView({ block: 'center', inline: 'center' });
  await el.waitForClickable({ timeout: 30000 });
  await el.click();
}

// For a spec's own housekeeping, not for what it tests: it clicks what WebDriver's hit test would
// reject or find gone.
export async function jsClick(el) {
  await browser.execute((node) => node.click(), el);
}

export async function clickInModal(selector) {
  await click(await $(`${MODAL} ${selector}`));
}

// The text of `el` as the DOM holds it, for a name the UI cuts off with `overflow: hidden;
// text-overflow: ellipsis; white-space: nowrap` (the names in the picker). On the lane VM,
// WebKitWebDriver's getText() gave "" for such a `.picker-name` while the DOM and the
// screenshot showed "Standard" (R-0431). Whether that is a WebKit bug or the "rendered text"
// of the WebDriver spec is not verified.
export async function textContentOf(el) {
  return browser.execute((node) => node.textContent.trim(), el);
}

// Text of every element matching `selector`, through textContentOf: the list names
// (servers, connections, tunnels, checks, alert rules) are cut off with an ellipsis.
export async function texts(selector) {
  const out = [];
  for (const el of await $$(selector)) {
    out.push(await textContentOf(el));
  }
  return out;
}

export async function waitForRow(selector, name, present = true) {
  await browser.waitUntil(
    async () => (await texts(selector)).includes(name) === present,
    {
      timeout: 30000,
      timeoutMsg: `row "${name}" ${present ? "never appeared" : "never disappeared"} (${selector})`,
    },
  );
}

// Open the row whose name matches by clicking its edit button, the row's only `.ui-btn`.
export async function openRowByName(rowSel, nameSel, name) {
  // Re-query the list on each pass: a re-render between waitForRow and the click can
  // stale a row handle, so a single iteration throws "stale element reference" (4.97).
  await browser.waitUntil(
    async () => {
      try {
        for (const row of await $$(rowSel)) {
          if ((await textContentOf(await row.$(nameSel))) === name) {
            await row.$(".ui-btn").click();
            return true;
          }
        }
      } catch {
        return false; // a handle went stale mid-pass — retry the whole query
      }
      return false;
    },
    {
      timeout: 30000,
      timeoutMsg: `row "${name}" not found/clickable (${rowSel})`,
    },
  );
}

// The rows of the connections page; a single click selects, a double click connects.
export const CONN_ROW = '[data-testid="conn-row"]';

// Waits until the connections page lists at least one row (`$(CONN_ROW)` would match every row and
// fail under strictSelectors).
export async function waitForConnRows(timeout = 30000) {
  await browser.waitUntil(async () => (await $$(CONN_ROW)).length > 0, {
    timeout,
    timeoutMsg: `no connection row appeared (${CONN_ROW})`,
  });
}

// A mouse event on the connection row whose name matches, dispatched in the page like jsClick,
// so WebKitWebDriver's pointer actions play no part.
async function dispatchOnRow(name, type) {
  await browser.waitUntil(
    async () => {
      try {
        for (const row of await $$(CONN_ROW)) {
          if ((await textContentOf(await row.$(".conn-name"))) === name) {
            await browser.execute(
              (node, t) => node.dispatchEvent(new MouseEvent(t, { bubbles: true })),
              row,
              type,
            );
            return true;
          }
        }
      } catch {
        return false;
      }
      return false;
    },
    {
      timeout: 30000,
      timeoutMsg: `connection "${name}" not found/${type === "click" ? "selectable" : "connectable"} (${CONN_ROW})`,
    },
  );
}

// Connect the connection row whose name matches: a double click, in the console of the settings.
export async function connectByName(name) {
  await dispatchOnRow(name, "dblclick");
}

// Select the connection row whose name matches: a click, the inspector then shows it.
export async function selectByName(name) {
  await dispatchOnRow(name, "click");
}

// The pane of the session tab in front; the panes behind it stay mounted, hidden (R-1069).
export const TERM_PANE = ".terminal-pane:not(.hidden)";

// The lines of the terminal in front as the DOM renderer of xterm draws them, its blanks as
// plain spaces.
export async function terminalLines() {
  return browser.execute((pane) => {
    const rows = document.querySelector(`${pane} .xterm-rows`);
    return rows ? [...rows.children].map((r) => r.textContent.replace(/\u00a0/g, " ")) : [];
  }, TERM_PANE);
}

// The first line of the terminal in front that matches `re`, once there is one. A timeout
// names the last lines of the screen: what ssh said instead.
export async function waitForTerminalLine(re, timeout = 30000) {
  let lines = [];
  try {
    await browser.waitUntil(
      async () => {
        lines = await terminalLines();
        return lines.some((l) => re.test(l));
      },
      { timeout },
    );
  } catch {
    const screen = lines.map((l) => l.trimEnd()).filter(Boolean).slice(-8);
    throw new Error(`no line of the terminal matches ${re}; the screen ends with ${JSON.stringify(screen)}`);
  }
  return lines.find((l) => re.test(l));
}

// Type a line into the terminal in front through the keyboard of WebDriver, into the textarea
// xterm reads its keys from, and end it with Enter.
export async function typeInTerminal(line) {
  await $(`${TERM_PANE} .xterm-helper-textarea`).addValue(line);
  await browser.keys("Enter");
}

// Click the item (e.g. a server card) whose name matches. The name is read through
// textContentOf: the picker cuts its names off with an ellipsis.
export async function clickItemByName(itemSel, nameSel, name) {
  // Same staleness guard as openRowByName: re-query per pass so a re-render between
  // the list load and the click doesn't throw on a stale handle (4.97).
  await browser.waitUntil(
    async () => {
      try {
        for (const item of await $$(itemSel)) {
          if ((await textContentOf(await item.$(nameSel))) === name) {
            await item.click();
            return true;
          }
        }
      } catch {
        return false;
      }
      return false;
    },
    {
      timeout: 30000,
      timeoutMsg: `item "${name}" not found/clickable (${itemSel})`,
    },
  );
}
