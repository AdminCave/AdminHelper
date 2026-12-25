// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// What the live monitoring specs (monitoring-*.live.js) share: the theme switch and the
// screenshot of a step in both themes, a call through the app's API proxy, the helpers that seed
// a fixture agent's server (its monitor.conf, a check, the agent's push with its key and the
// fixed report it pushes), a run of the real agent, and the way through the pages: the tabs, the
// server page, the row of an object, its drawer and the exception dialog.

import path from "node:path";
import https from "node:https";
import { spawnSync } from "node:child_process";
import { ahOutDir } from "../../wdio.conf.js";
import { click, clickItemByName, jsClick } from "./live.js";

// The server page, the drawer of an object and the exception dialog.
export const PAGE = ".page-objects";
export const DRAWER = '.drawer[role="dialog"]';
export const DIALOG = '.modal-panel[role="dialog"]';
// The tab "Ausgeblendet", which lists the exceptions.
export const HIDDEN = '.mon-tab-content[data-tab="hidden"]';
// The bound of every wait for a condition (.claude/rules/testing.md).
const WAIT = 30000;

async function themeIs(theme) {
  return (await browser.execute(() => document.documentElement.dataset.theme ?? "dark")) === theme;
}

export async function setTheme(theme, timeout) {
  if (await themeIs(theme)) return;
  // The only item of the sidebar footer with an aria-label (theme-toggle.live.js).
  // In a narrow window or under an open drawer the switch is covered; the screenshot needs the theme
  // all the same (theme-toggle.live.js clicks it as a user).
  await jsClick(await $(".sidebar-bottom .sidebar-item[aria-label]"));
  await browser.waitUntil(() => themeIs(theme), {
    timeout,
    timeoutMsg: `the theme did not switch to ${theme}`,
  });
}

// An alarm toast sits in the corner of the screenshot and hides what is below it.
async function dismissToasts() {
  // A toast can close by itself between the listing and the click.
  for (const button of await $$(".toast .dismiss")) await jsClick(button);
  await browser.waitUntil(async () => (await $$(".toast")).length === 0, {
    timeout: 30000,
    timeoutMsg: "the toasts did not close",
  });
}

// The screenshot function of one spec: the file names start with `prefix` and count the
// steps of that spec alone. Each step is taken in the dark and the light theme, back in dark
// afterwards; `themeTimeout` bounds the wait for a theme switch.
export function makeShot(prefix, themeTimeout) {
  let step = 0;
  return async function shot(name) {
    step += 1;
    const base = `${prefix}-${String(step).padStart(2, "0")}-${name}`;
    for (const theme of ["dark", "light"]) {
      await setTheme(theme, themeTimeout);
      // Let the theme's transitions settle before the capture.
      await browser.pause(400);
      await dismissToasts();
      await browser.saveScreenshot(path.join(ahOutDir, "screenshots", `${base}-${theme}.png`));
    }
    await setTheme("dark", themeTimeout);
  };
}

// The provisioned fixture agent's monitor.conf (KEY="value" lines). Its output holds the
// agent's API key: an error names the exit code only.
export function fixtureAgentConf(container) {
  const run = spawnSync("docker", ["exec", container, "cat", "/etc/adminhelper/monitor.conf"], {
    encoding: "utf8",
    timeout: 30000,
  });
  if (run.status !== 0) throw new Error(`cannot read the fixture agent's config (exit ${run.status})`);
  const conf = {};
  for (const line of run.stdout.split("\n")) {
    const m = /^([A-Z_]+)="(.*)"$/.exec(line);
    if (m) conf[m[1]] = m[2];
  }
  for (const key of ["MONITOR_URL", "API_KEY", "SERVER_ID"]) {
    if (!conf[key]) throw new Error(`the fixture agent's config has no ${key}`);
  }
  return conf;
}

// A call through the app's own API proxy, signed in as the views are; `body` goes as JSON.
// Returns the parsed answer.
export async function apiProxy(method, path, body) {
  const result = await browser.execute(
    async (m, p, b) =>
      window.__TAURI__.core
        .invoke("api_proxy", { method: m, path: p, body: b ?? undefined })
        .then((value) => ({ value }))
        .catch((e) => ({ rejected: String((e && e.message) || e) })),
    method,
    path,
    body === undefined ? null : JSON.stringify(body),
  );
  if (result.rejected !== undefined) throw new Error(`${method} ${path}: ${result.rejected}`);
  return result.value;
}

// Creates a check as the check editor does. The first bad report rates it (consecutive_fails
// 1), so the views show their problem state.
export async function createCheck(serverId, name, checkType, config = {}) {
  try {
    await apiProxy("POST", "/api/monitoring/checks", {
      name,
      server_id: serverId,
      check_type: checkType,
      interval: "5m",
      consecutive_fails: 1,
      config,
    });
  } catch (e) {
    throw new Error(`creating ${name}: ${e.message}`, { cause: e });
  }
}

// The agent's push, with its key as the agent sends it. The local test stack's gateway has a
// self-signed certificate, which the app accepts with allowSelfSignedCerts.
export function postReport(url, apiKey, report) {
  const data = JSON.stringify(report);
  return new Promise((resolve, reject) => {
    const req = https.request(
      url,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Content-Length": Buffer.byteLength(data),
          "X-API-Key": apiKey,
        },
        rejectUnauthorized: false,
        timeout: 30000,
      },
      (res) => {
        let text = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => (text += chunk));
        res.on("end", () => resolve({ status: res.statusCode, text }));
      },
    );
    req.on("timeout", () => req.destroy(new Error("the report timed out")));
    req.on("error", reject);
    req.end(data);
  });
}

// The fixed report of the fixture server (fixtureReport), pushed with its agent's key. It rates
// the checks the earlier specs created on that server, and with them what an exception changes:
// an object exception holds from the next run of its check on. `blocks` replaces or adds
// blocks of the report.
export async function pushFixtureReport(container, blocks = {}) {
  const conf = fixtureAgentConf(container);
  const url = `${conf.MONITOR_URL}/agent/${encodeURIComponent(conf.SERVER_ID)}/report`;
  const res = await postReport(url, conf.API_KEY, { ...fixtureReport(), ...blocks });
  if (res.status !== 200) throw new Error(`the fixture report was refused: ${res.status} ${res.text}`);
  if (!(JSON.parse(res.text).checksUpdated > 0)) {
    throw new Error(
      "the fixture report updated no check: the earlier specs create the fixture server's checks",
    );
  }
}

// The cluster the fixture host reports, for the exceptions of a guest on all of its nodes.
export const FIXTURE_CLUSTER = "e2e-cluster";

// The container volumes the fixture report mounts: more than a group shows at first.
export const FIXTURE_VOLUMES = 64;

// A fixed report in the agent's wire form, invented for the look of the page: a Proxmox host on
// ZFS whose containers each have a volume mounted (one nearly full), two guests, an exporter
// container, pending security updates and a busy CPU. Times are relative to the push.
export function fixtureReport() {
  const now = Math.floor(Date.now() / 1000);
  const hour = 3600;
  const day = 24 * hour;
  const mib = 1024 * 1024;
  const volumes = Array.from({ length: FIXTURE_VOLUMES }, (_, i) => {
    const vmid = 200 + i;
    const total = 8 + (i % 5) * 8;
    const percent = vmid === 231 ? 96 : 12 + ((i * 7) % 61);
    return {
      mount: `/rpool/data/subvol-${vmid}-disk-0`,
      percent,
      total_gb: total,
      used_gb: Math.round((total * percent) / 100),
      free_gb: Math.round((total * (100 - percent)) / 100),
      fstype: "zfs",
    };
  });
  const guest = (vmid, name, size) => ({
    vmid,
    name,
    type: "lxc",
    status: "running",
    last_backup_ts: now - 5 * hour,
    backup_storage: "pbs-main",
    backup_size: size * mib,
    backup_verify: "ok",
    backup_jobs: [{ id: "backup-nightly", schedule: "21:00", storage: "pbs-main" }],
  });
  return {
    uptime_seconds: 41 * day,
    resources: {
      cpu_percent: 88.6,
      memory_percent: 63.9,
      memory_used_mb: 83755,
      memory_total_mb: 131072,
      swap_percent: 0,
      swap_total_mb: 0,
      swap_used_mb: 0,
      load_1m: 21.4,
      load_5m: 18.2,
      load_15m: 15.9,
      cpu_count: 32,
      disks: [
        { mount: "/", percent: 37, used_gb: 35, total_gb: 94, free_gb: 59, fstype: "zfs" },
        { mount: "/boot/efi", percent: 1, used_gb: 0, total_gb: 1, free_gb: 1, fstype: "vfat" },
        ...volumes,
      ],
    },
    system_state: {
      reboot_required: false,
      time_synchronized: true,
      security_updates: 3,
      oom_kills: 0,
      security_packages: ["openssl", "libssl3", "pve-qemu-kvm"],
      reboot_packages: [],
      oom_processes: [],
    },
    zfs: {
      available: true,
      pools: [
        {
          name: "rpool",
          health: "ONLINE",
          capacity_percent: 58,
          fragmentation_percent: 21,
          scrub: { state: "FINISHED", errors: 0, end: now - 6 * day },
          vdev_errors: [],
        },
      ],
    },
    docker: {
      available: true,
      containers: [
        {
          id: "7c1e0a94d3b2",
          name: "pbs-exporter",
          image: "ghcr.io/example/pbs-exporter:0.6",
          state: "running",
          restart_count: 0,
          exit_code: 0,
          oom_killed: false,
          restart_policy: "unless-stopped",
          ports: ["127.0.0.1:9101->9101/tcp"],
          started_at: now - 9 * day,
        },
      ],
    },
    proxmox: {
      available: true,
      cluster_name: FIXTURE_CLUSTER,
      vms: [guest(200, "dns", 1_200), guest(231, "nextcloud", 61_000)],
    },
    // Every unit runs: the services check of the fixture server rates OK.
    systemd: {
      all_services: [],
      failed: [],
      failed_details: [],
      enabled_inactive: [],
      failed_logs: {},
    },
  };
}

// Whether a check came with the adopted finding of this instance: the server names it
// "<module> (<instance>): <check>" (module_sync.py).
export const adoptedFrom = (checkName, instance) => checkName.includes(` (${instance}): `);

// One run of the real agent in its container: it fetches its plan, runs the due probes and
// reports.
export function agentReport(container) {
  const run = spawnSync("docker", ["exec", container, "/agent", "run", "--once"], {
    encoding: "utf8",
    timeout: 120000,
  });
  const out = `${run.stdout ?? ""}${run.stderr ?? ""}`;
  if (run.status !== 0 || !out.includes("Report gesendet")) {
    throw new Error(`the agent did not report (exit ${run.status}):\n${out}`);
  }
}

// Waits for at least one match: $() stands for exactly one element (strictSelectors).
export async function waitForAny(selector, timeoutMsg, timeout = WAIT) {
  await browser.waitUntil(
    () => browser.execute((sel) => document.querySelector(sel) !== null, selector),
    { timeout, timeoutMsg },
  );
}

export async function openTab(id) {
  await $(`.mon-tabs [data-tab="${id}"]`).click();
}

export async function openListView() {
  await $('.sidebar-nav [data-nav="monitoring"]').click();
  await openTab("overview");
  // The list view, which holds the server page: the first option of the view switch.
  await $('.mon-overview-toolbar [role="radio"]:first-of-type').click();
}

// The views of the whole fleet in the order of their switch (CROSS_IDS in
// lib/models/monitorCross.ts).
export const CROSS = '.mon-tab-content[data-tab="cross"]';
export const CROSS_VIEWS = [
  "disks",
  "pools",
  "mounts",
  "containers",
  "services",
  "certificates",
  "domains",
  "updates",
  "backups",
];

// Opens one of them and waits for its table or its empty state.
export async function openCrossView(view) {
  await openTab("cross");
  const options = `${CROSS} .cross-switch [role="radio"]`;
  await waitForAny(options, "the fleet views have no switch");
  await click((await $$(options))[CROSS_VIEWS.indexOf(view)]);
  await browser.waitUntil(
    () =>
      browser.execute(
        (sel, choice, index) => {
          const root = document.querySelector(sel);
          return (
            root !== null &&
            document.querySelectorAll(choice)[index]?.getAttribute("aria-checked") === "true" &&
            root.querySelector(".fleet-loading") === null &&
            root.querySelector(".fleet-table, .empty-state") !== null
          );
        },
        CROSS,
        options,
        CROSS_VIEWS.indexOf(view),
      ),
    { timeout: WAIT, timeoutMsg: `the view ${view} shows nothing` },
  );
}

// Waits for the new page of the server with its objects loaded.
export async function waitForPage(name) {
  await browser.waitUntil(
    () =>
      browser.execute(
        (sel, want) => {
          const page = document.querySelector(sel);
          return (
            page !== null &&
            page.querySelector("h2")?.textContent.trim() === want &&
            page.querySelector(".groups") !== null
          );
        },
        PAGE,
        name,
      ),
    { timeout: WAIT, timeoutMsg: `the server page of ${name} did not load its objects` },
  );
}

export async function openServer(name) {
  await clickItemByName(".mon-srv-item", ".mon-srv-name", name);
  await waitForPage(name);
}

export async function serverId(name) {
  const server = (await apiProxy("GET", "/api/servers")).find((s) => s.name === name);
  if (!server) throw new Error(`the hub has no server ${name}`);
  return server.id;
}

export async function objectsOf(id) {
  return apiProxy("GET", `/api/monitoring/objects?server_id=${encodeURIComponent(id)}&limit=1000`);
}

// The object of a server with this kind and name, as the service lists it.
export async function objectOf(id, kind, name) {
  const object = (await objectsOf(id)).find((o) => o.kind === kind && o.name === name);
  if (!object) throw new Error(`the server has no object ${kind} ${name}`);
  return object;
}

const rowOf = (key) => `button.row[data-key="${key}"]`;

// The row of an object. A group draws rows once it is open, 60 at a time, and a hidden object
// sorts last. Searched within the group: an object with a problem has a second row under
// Probleme, and a page-wide selector would match both (strictSelectors).
export async function findRow(object) {
  const group = await $(`${PAGE} details.group[data-kind="${object.kind}"]`);
  await group.waitForExist({ timeout: WAIT, timeoutMsg: `the page has no group ${object.kind}` });
  if (!(await group.getProperty("open"))) await click(await group.$("summary"));
  await browser.waitUntil(
    async () => {
      if (await group.$(rowOf(object.key)).isExisting()) return true;
      for (const more of await group.$$(".page-btn")) await click(more);
      return false;
    },
    { timeout: WAIT, timeoutMsg: `the row of ${object.name} is not on the page` },
  );
  return group.$(rowOf(object.key));
}

export async function rowState(object) {
  const row = await findRow(object);
  return {
    status: await row.getAttribute("data-status"),
    mark: await row.$("span.exception").isExisting(),
  };
}

// The page loads its objects when it mounts: leaving the tab and coming back shows what the
// last report made of them, until `want` holds for the row of `object`.
export async function waitForObjectRow(name, object, want, what) {
  let state = null;
  await browser.waitUntil(
    async () => {
      await openTab("hidden");
      await openTab("overview");
      await waitForPage(name);
      state = await rowState(object);
      return want(state);
    },
    { timeout: WAIT, interval: 2000, timeoutMsg: `${what}: the row stayed ${JSON.stringify(state)}` },
  );
  return state;
}

export async function openDrawer(object) {
  await click(await findRow(object));
  await $(DRAWER).waitForExist({ timeout: WAIT, timeoutMsg: `the drawer of ${object.name} did not open` });
}

export async function closeDrawer() {
  await browser.keys("Escape");
  await browser.waitUntil(async () => !(await $(DRAWER).isExisting()), {
    timeout: WAIT,
    timeoutMsg: "Escape did not close the drawer",
  });
}

// The exception dialog from the drawer's button (the object has no exception of its own yet).
export async function openDialog() {
  await click(await $(`${DRAWER} section.exception button`));
  await $(DIALOG).waitForExist({ timeout: WAIT, timeoutMsg: "the exception dialog did not open" });
}

export async function choose(name, value) {
  const input = await $(`${DIALOG} input[type="radio"][name="${name}"][value="${value}"]`);
  await input.waitForExist({ timeout: WAIT, timeoutMsg: `the dialog offers no ${name} ${value}` });
  // The input is 1px and transparent; its label is what a user clicks.
  await click(await input.parentElement());
  await browser.waitUntil(() => input.isSelected(), {
    timeout: WAIT,
    timeoutMsg: `the ${name} ${value} was not chosen`,
  });
}

export async function chosen(name, value) {
  return $(`${DIALOG} input[type="radio"][name="${name}"][value="${value}"]`).isSelected();
}

// Fills in the reason and saves what the dialog holds: next, the summary, then create; the
// dialog closes once the exception is saved. `shot` takes both steps under `name`.
export async function createException(reason, shot, name) {
  const primary = `${DIALOG} .modal-footer .ui-btn-primary`;
  await $(`${DIALOG} .form input[name="reason"]`).setValue(reason);
  expect(await $(`${DIALOG} p.problem`).isExisting()).toBe(false);
  await shot(`${name}-dialog`);
  await click(await $(primary));
  await $(`${DIALOG} dl.summary`).waitForExist({
    timeout: WAIT,
    timeoutMsg: "the dialog did not ask to confirm",
  });
  await shot(`${name}-confirm`);
  // For a cluster the dialog first looks up which servers it covers.
  await $(primary).waitForEnabled({ timeout: WAIT });
  await click(await $(primary));
  await browser.waitUntil(async () => !(await $(DIALOG).isExisting()), {
    timeout: WAIT,
    timeoutMsg: "the dialog did not close after saving",
  });
}

// The tab "Ausgeblendet" loads when it opens: the group whose list holds the exception.
export async function hiddenGroupOf(id) {
  const line = `${HIDDEN} li[data-id="${id}"]`;
  await openTab("overview");
  await openTab("hidden");
  await $(line).waitForExist({ timeout: WAIT, timeoutMsg: `the tab lists no exception ${id}` });
  return browser.execute((sel) => document.querySelector(sel).closest("section").dataset.group, line);
}

// Ends the exception from its line in the tab "Ausgeblendet": the last action, and it asks first.
export async function endInHiddenTab(id) {
  const line = `${HIDDEN} li[data-id="${id}"]`;
  const actions = await $$(`${line} .actions button`);
  await click(actions[actions.length - 1]);
  const yes = await $(".confirm-layer .modal-panel .btn.danger");
  await yes.waitForExist({ timeout: WAIT, timeoutMsg: "ending did not ask first" });
  await click(yes);
  await browser.waitUntil(async () => !(await $(line).isExisting()), {
    timeout: WAIT,
    timeoutMsg: "the ended exception stayed in the tab",
  });
}

// The one exception with this reason and `scopeKind`, as the service lists it now.
export async function ownException(reason, scopeKind) {
  const found = (await apiProxy("GET", "/api/monitoring/exceptions")).filter(
    (e) => e.reason === reason && e.scopeKind === scopeKind,
  );
  if (found.length !== 1) {
    throw new Error(`expected one ${scopeKind} exception of this run, the service lists ${found.length}`);
  }
  return found[0];
}

// Housekeeping: ends every open exception whose reason starts with `prefix`.
export async function endExceptions(prefix) {
  for (const e of await apiProxy("GET", "/api/monitoring/exceptions")) {
    if (e.endedAt === null && (e.reason ?? "").startsWith(prefix)) {
      await apiProxy("DELETE", `/api/monitoring/exceptions/${encodeURIComponent(e.id)}`);
    }
  }
}
