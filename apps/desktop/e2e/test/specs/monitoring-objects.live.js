// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Live (arch-monitoring-neu-p2 T13, R-1560): the server page of the new kind, the default of
// the list view, with a screenshot of every step in both themes for the look before the merge.
// desktop_e2e_monitoring.sh runs it last and passes the containers of both agents.
//
// The seeded server shows what the real agent reports of the test box: its tiles and the
// drawer of a tile. The fixture server gets a fixed report through the real agent route with
// its agent's own key, for what a test box does not have: a Proxmox host whose 64 container
// volumes are mounted, so its mount group holds more rows than it shows at first, and a root
// mount whose attributes are known. The report rates the checks the specs before this one
// created on the fixture server.
//
// Then the switch to the previous server page and back, the order of the server list, and the
// list as a drawer of a narrow window.

import { spawnSync } from "node:child_process";
import { login, clickItemByName, textContentOf } from "../lib/live.js";
import { makeShot, fixtureAgentConf, postReport } from "../lib/monitoring-live.js";

const AGENT = process.env.AH_E2E_AGENT;
const FIXTURE_AGENT = process.env.AH_E2E_FIXTURE_AGENT;
const SERVER_NAME = "e2e-server";
const FIXTURE_SERVER = "e2e-fixture";
const PAGE = ".page-objects";
const DRAWER = '.drawer[role="dialog"]';
const SWITCH = '.mon-main-head [role="switch"]';
const ORDER = '.mon-srv-order [role="radio"]';
const PICK = ".mon-pick";
const NAV = "#mon-server-nav";
const MOUNTS_GROUP = 'details.group[data-kind="mount"]';
// The mounts of the fixture report: the root, the EFI partition and a volume per container.
const VOLUMES = 64;
const MOUNTS = VOLUMES + 2;
// The rows a group shows before its "more" button (PAGE in KindGroups.svelte).
const GROUP_PAGE = 60;
// Below the 760 px at which the server list becomes a drawer (MonitoringOverview.svelte).
const NARROW = 700;
// The rank of a status in the server list by the label of its dot: STATUS_PRIORITY in
// lib/models/monitoring.ts under the labels of both languages of the app, which follows the
// system's (English on the box).
const RANK = {
  Kritisch: 4, Critical: 4,
  Warnung: 3, Warning: 3,
  Unknown: 2,
  Pending: 1,
  OK: 0, Hinweis: 0, Hint: 0,
};
// The bound of every wait for a condition (.claude/rules/testing.md).
const WAIT = 30000;

const shot = makeShot("objects", WAIT);

// One run of the real agent in its container: it fetches its plan, runs the due probes and
// reports.
function agentReport() {
  const run = spawnSync("docker", ["exec", AGENT, "/agent", "run", "--once"], {
    encoding: "utf8",
    timeout: 120000,
  });
  const out = `${run.stdout ?? ""}${run.stderr ?? ""}`;
  if (run.status !== 0 || !out.includes("Report gesendet")) {
    throw new Error(`the agent did not report (exit ${run.status}):\n${out}`);
  }
}

async function openListView() {
  await $('.sidebar-nav [data-nav="monitoring"]').click();
  await $('.mon-tabs [data-tab="overview"]').click();
  // The list view, which holds the server page: the first option of the view switch.
  await $('.mon-overview-toolbar [role="radio"]:first-of-type').click();
}

// Waits for the new page of the server with its objects loaded.
async function waitForPage(name) {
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

// What has the focus: its classes, its object key, and as a server of the list its name.
async function focused() {
  return browser.execute(() => {
    const el = document.activeElement;
    return {
      cls: el?.className ?? "",
      key: el?.getAttribute("data-key") ?? null,
      dialog: el?.getAttribute("role") === "dialog",
      current: el?.getAttribute("aria-current") ?? null,
      server: el?.querySelector(".mon-srv-name")?.firstChild?.textContent.trim() ?? null,
    };
  });
}

async function waitForFocus(test, what) {
  await browser.waitUntil(async () => test(await focused()), {
    timeout: WAIT,
    timeoutMsg: `the focus is not on ${what}`,
  });
}

async function escapeCloses(selector) {
  await browser.keys("Escape");
  await browser.waitUntil(async () => !(await $(selector).isExisting()), {
    timeout: WAIT,
    timeoutMsg: `Escape did not close ${selector}`,
  });
}

// The servers of the list in the order shown, each with the rank of its dot, and the same
// list sorted by the browser's own collation (the list sorts with localeCompare there).
async function listServers() {
  return browser.execute((rank) => {
    const shown = [...document.querySelectorAll(".mon-srv-item")].map((el) => ({
      name: el.querySelector(".mon-srv-name")?.firstChild?.textContent.trim() ?? "",
      rank: rank[el.querySelector(".dot[aria-label]")?.getAttribute("aria-label") ?? ""] ?? null,
    }));
    const byName = (a, b) => a.name.localeCompare(b.name);
    return {
      shown: shown.map((s) => s.name),
      ranks: shown.map((s) => s.rank),
      byState: [...shown].sort((a, b) => b.rank - a.rank || byName(a, b)).map((s) => s.name),
      byName: [...shown].sort(byName).map((s) => s.name),
    };
  }, RANK);
}

async function chooseOrder(index) {
  const radio = (await $$(ORDER))[index];
  await radio.click();
  await browser.waitUntil(async () => (await radio.getAttribute("aria-checked")) === "true", {
    timeout: WAIT,
    timeoutMsg: `the order option ${index} was not taken`,
  });
}

async function rowCount(selector) {
  return browser.execute((sel) => document.querySelectorAll(sel).length, selector);
}

describe("Monitoring: the server page of objects (arch-monitoring-neu-p2 T13)", () => {
  let windowSize = null;

  before(() => {
    for (const [name, value] of Object.entries({
      AH_E2E_AGENT: AGENT,
      AH_E2E_FIXTURE_AGENT: FIXTURE_AGENT,
    })) {
      if (!value) {
        throw new Error(
          `${name} is not set: run the spec through scripts/tests/desktop_e2e_monitoring.sh`,
        );
      }
    }
    agentReport();
  });

  after(async () => {
    if (windowSize) await browser.setWindowSize(windowSize.width, windowSize.height);
  });

  it("opens the new server page by default, with the tiles of the agent's data", async () => {
    await login();
    await openListView();
    await clickItemByName(".mon-srv-item", ".mon-srv-name", SERVER_NAME);
    await waitForPage(SERVER_NAME);
    expect(await $(SWITCH).getAttribute("aria-checked")).toBe("false");
    expect(await $(".mon-dashboard").isExisting()).toBe(false);

    const tiles = await browser.execute(() =>
      [...document.querySelectorAll(".vitals .vital")].map((el) => ({
        kind: el.dataset.vital,
        value: el.querySelector(".v-value")?.textContent.trim() ?? "",
      })),
    );
    const kinds = tiles.map((t) => t.kind);
    expect(kinds).toContain("cpu");
    expect(kinds).toContain("memory");
    // CPU and memory show the percentage of the agent's report.
    for (const tile of tiles.filter((t) => t.kind === "cpu" || t.kind === "memory")) {
      expect(tile.value).toMatch(/\d.*%/);
    }
    await shot("server");
  });

  it("opens the drawer of a tile with metrics, history and rules; Escape closes it", async () => {
    const tile = await $('.vitals .vital[data-vital="cpu"]');
    const key = await tile.getAttribute("data-key");
    await tile.click();
    await $(DRAWER).waitForDisplayed({ timeout: WAIT });
    await waitForFocus((f) => f.dialog, "the drawer");
    await browser.waitUntil(
      async () =>
        (await $(`${DRAWER} .history-block`).getAttribute("aria-busy")) === "false" &&
        (await $(`${DRAWER} .rules`).getAttribute("aria-busy")) === "false",
      { timeout: WAIT, timeoutMsg: "the history and the rules of the object did not load" },
    );
    const drawer = await browser.execute((sel) => {
      const d = document.querySelector(sel);
      return {
        title: d.querySelector(".title")?.textContent.trim() ?? "",
        metrics: [...d.querySelectorAll(".metrics [data-metric]")].map((r) => r.dataset.metric),
        changes: d.querySelectorAll(".history li").length,
        rules: [...d.querySelectorAll(".rules [data-metric]")].map((r) => r.dataset.metric),
        errors: d.querySelectorAll(".callout-danger").length,
      };
    }, DRAWER);
    expect(drawer.title).toContain("CPU");
    expect(drawer.metrics).toContain("usage");
    // Both routes answered: no error callout, the agent's report moved the object from
    // pending to OK, and the threshold of its usage is a rule.
    expect(drawer.errors).toBe(0);
    expect(drawer.changes).toBeGreaterThanOrEqual(1);
    expect(drawer.rules).toContain("usage");
    await shot("drawer");

    await escapeCloses(DRAWER);
    await waitForFocus((f) => f.key === key, "the tile that opened the drawer");
  });

  it("shows 60 rows of the fixture's 66 mounts, then the rest, and a mount's attributes", async () => {
    const conf = fixtureAgentConf(FIXTURE_AGENT);
    const url = `${conf.MONITOR_URL}/agent/${encodeURIComponent(conf.SERVER_ID)}/report`;
    const res = await postReport(url, conf.API_KEY, fixtureReport());
    if (res.status !== 200) throw new Error(`the fixture report was refused: ${res.status} ${res.text}`);
    if (!(JSON.parse(res.text).checksUpdated > 0)) {
      throw new Error(
        "the fixture report updated no check: the earlier specs create the fixture server's checks",
      );
    }

    // The page loads the objects when it opens, after the report.
    await clickItemByName(".mon-srv-item", ".mon-srv-name", FIXTURE_SERVER);
    await waitForPage(FIXTURE_SERVER);
    expect(await textContentOf(await $(`${MOUNTS_GROUP} .g-count`))).toBe(String(MOUNTS));

    await $(`${MOUNTS_GROUP} > summary`).click();
    const rows = `${MOUNTS_GROUP} .rows .row`;
    await browser.waitUntil(async () => (await rowCount(rows)) === GROUP_PAGE, {
      timeout: WAIT,
      timeoutMsg: `the mount group did not show ${GROUP_PAGE} rows`,
    });
    // "60 von 66" and "6 weitere anzeigen", or their English: the numbers carry the check.
    const numbers = async (el) => (await textContentOf(el)).match(/\d+/g);
    expect(await numbers(await $(`${MOUNTS_GROUP} .page span`))).toEqual([
      String(GROUP_PAGE),
      String(MOUNTS),
    ]);
    const more = await $(`${MOUNTS_GROUP} .page-btn`);
    expect(await numbers(more)).toEqual([String(MOUNTS - GROUP_PAGE)]);
    await shot("groups");

    await more.click();
    await browser.waitUntil(async () => (await rowCount(rows)) === MOUNTS, {
      timeout: WAIT,
      timeoutMsg: `the mount group did not show all ${MOUNTS} rows`,
    });
    expect(await $(`${MOUNTS_GROUP} .page-btn`).isExisting()).toBe(false);

    // The root mount of the report: zfs, 94 GB.
    const rootKey = await browser.execute(
      (sel) =>
        [...document.querySelectorAll(sel)].find(
          (el) => el.querySelector(".name")?.textContent.trim() === "/",
        )?.dataset.key ?? null,
      rows,
    );
    expect(rootKey).not.toBeNull();
    await $(`${MOUNTS_GROUP} .row[data-key="${rootKey}"]`).click();
    await $(DRAWER).waitForDisplayed({ timeout: WAIT });
    const attributes = await textContentOf(await $(`${DRAWER} .attributes`));
    expect(attributes).toContain("zfs");
    expect(attributes).toContain("94 GB");
    await shot("drawer-mount");
    await escapeCloses(DRAWER);
    await waitForFocus((f) => f.key === rootKey, "the row that opened the drawer");

    // "Alle aufklappen" ("Expand all") opens every group of the page.
    const toggle = await $(`${PAGE} .objects-head button.toggle`);
    await toggle.click();
    await browser.waitUntil(async () => (await toggle.getAttribute("aria-pressed")) === "true", {
      timeout: WAIT,
      timeoutMsg: "the expand-all toggle was not taken",
    });
    const closed = await browser.execute(
      () => [...document.querySelectorAll("details.group")].filter((d) => !d.open).length,
    );
    expect(closed).toBe(0);
    await shot("all-open");
  });

  it("switches to the previous server page and back", async () => {
    await $(SWITCH).click();
    await $(".mon-dashboard-name").waitForExist({ timeout: WAIT });
    expect(await textContentOf(await $(".mon-dashboard-name"))).toBe(FIXTURE_SERVER);
    expect(await $(SWITCH).getAttribute("aria-checked")).toBe("true");
    expect(await $(PAGE).isExisting()).toBe(false);
    await shot("previous");

    await $(SWITCH).click();
    await waitForPage(FIXTURE_SERVER);
    expect(await $(SWITCH).getAttribute("aria-checked")).toBe("false");
    expect(await $(".mon-dashboard").isExisting()).toBe(false);
  });

  it("orders the server list by state, then by name", async () => {
    // By state, the default: the worst first, servers of one rank by name.
    expect(await (await $$(ORDER))[0].getAttribute("aria-checked")).toBe("true");
    const byState = await listServers();
    expect(byState.shown.length).toBeGreaterThanOrEqual(2);
    expect(byState.ranks).not.toContain(null);
    expect(byState.shown).toEqual(byState.byState);

    await chooseOrder(1);
    const byName = await listServers();
    expect(byName.shown).toEqual(byName.byName);
    await shot("list-by-name");

    // The choice holds while the app runs: another tab and back keeps it.
    await $('.mon-tabs [data-tab="history"]').click();
    await openListView();
    expect(await (await $$(ORDER))[1].getAttribute("aria-checked")).toBe("true");
    await chooseOrder(0);
  });

  it("in a narrow window the server list is a drawer behind the pick button", async () => {
    windowSize = await browser.getWindowSize();
    await browser.setWindowSize(NARROW, windowSize.height);
    await $(PICK).waitForDisplayed({ timeout: WAIT });
    await browser.waitUntil(async () => !(await $(NAV).isDisplayed()), {
      timeout: WAIT,
      timeoutMsg: "the closed server list is shown in a narrow window",
    });
    expect(await textContentOf(await $(`${PICK} .mon-pick-name`))).toBe(FIXTURE_SERVER);
    expect(await $(PICK).getAttribute("aria-expanded")).toBe("false");
    await shot("narrow");

    // Opening puts the focus on the server shown; Escape closes and gives it back.
    await $(PICK).click();
    await browser.waitUntil(async () => $(NAV).isDisplayed(), {
      timeout: WAIT,
      timeoutMsg: "the server list did not open",
    });
    expect(await $(PICK).getAttribute("aria-expanded")).toBe("true");
    await waitForFocus(
      (f) => f.current === "true" && f.server === FIXTURE_SERVER,
      "the server shown, in the opened list",
    );
    await shot("narrow-open");
    await browser.keys("Escape");
    await browser.waitUntil(async () => !(await $(NAV).isDisplayed()), {
      timeout: WAIT,
      timeoutMsg: "Escape did not close the server list",
    });
    await waitForFocus((f) => f.cls.includes("mon-pick"), "the pick button");

    // Picking a server closes the list and shows its page.
    await $(PICK).click();
    await browser.waitUntil(async () => $(NAV).isDisplayed(), {
      timeout: WAIT,
      timeoutMsg: "the server list did not open again",
    });
    await clickItemByName(".mon-srv-item", ".mon-srv-name", SERVER_NAME);
    await waitForPage(SERVER_NAME);
    await browser.waitUntil(async () => !(await $(NAV).isDisplayed()), {
      timeout: WAIT,
      timeoutMsg: "picking a server did not close the list",
    });
    expect(await textContentOf(await $(`${PICK} .mon-pick-name`))).toBe(SERVER_NAME);
    await waitForFocus((f) => f.cls.includes("mon-pick"), "the pick button after the pick");

    await browser.setWindowSize(windowSize.width, windowSize.height);
    windowSize = null;
    await browser.waitUntil(async () => !(await $(PICK).isDisplayed()), {
      timeout: WAIT,
      timeoutMsg: "the pick button stayed in a wide window",
    });
    expect(await $(NAV).isDisplayed()).toBe(true);
  });
});

// A fixed report in the agent's wire form, invented for the look of the page: a Proxmox host on
// ZFS whose containers each have a volume mounted (one nearly full), two guests, an exporter
// container, pending security updates and a busy CPU. Times are relative to the push.
function fixtureReport() {
  const now = Math.floor(Date.now() / 1000);
  const hour = 3600;
  const day = 24 * hour;
  const mib = 1024 * 1024;
  const volumes = Array.from({ length: VOLUMES }, (_, i) => {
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
