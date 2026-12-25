// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// What the live monitoring specs (monitoring-server-page.live.js, monitoring-services.live.js,
// monitoring-objects.live.js, monitoring-exceptions.live.js) share: the theme switch and the
// screenshot of a step in both themes, the switch to the previous server page, a call through
// the app's API proxy, and the helpers that seed a fixture agent's server: its monitor.conf, a
// check, the agent's push with its key and the fixed report it pushes.

import path from "node:path";
import https from "node:https";
import { spawnSync } from "node:child_process";
import { ahOutDir } from "../../wdio.conf.js";
import { jsClick } from "./live.js";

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

// The server page of the list view before the server page of objects (R-1560): the specs
// written for it switch to it after they pick a server. The choice holds while the app runs, so
// a later pick finds the switch on.
export async function previousServerPage(timeout) {
  const toggle = await $('.mon-main-head [role="switch"]');
  await toggle.waitForExist({ timeout, timeoutMsg: "the switch of the server page is missing" });
  if ((await toggle.getAttribute("aria-checked")) !== "true") await toggle.click();
  await $(".mon-dashboard-name").waitForExist({
    timeout,
    timeoutMsg: "the previous server page did not open",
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
// an object exception holds from the next run of its check on.
export async function pushFixtureReport(container) {
  const conf = fixtureAgentConf(container);
  const url = `${conf.MONITOR_URL}/agent/${encodeURIComponent(conf.SERVER_ID)}/report`;
  const res = await postReport(url, conf.API_KEY, fixtureReport());
  if (res.status !== 200) throw new Error(`the fixture report was refused: ${res.status} ${res.text}`);
  if (!(JSON.parse(res.text).checksUpdated > 0)) {
    throw new Error(
      "the fixture report updated no check: the earlier specs create the fixture server's checks",
    );
  }
}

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
