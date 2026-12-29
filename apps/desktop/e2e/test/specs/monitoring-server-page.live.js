// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Live (arch-monitoring-ui T11, R-1225): the server page of the seeded server and the
// fleet views, against a real agent, with a screenshot of every step in both themes for the
// look before the merge. desktop_e2e_monitoring.sh runs it after monitoring-check.live.js,
// whose agent_resources check stays on the server, and passes the container of the agent
// and the port finding its first report made.
//
// The agent runs once per call here (no timer): the spec lets it report before the page
// opens, so the dead man's warning (10 min without a result) does not count the app build
// and the first spec, and again after the adoption, so the new check shows the agent's own
// result for the port.
//
// The second part (arch-monitoring-ui-2 T11, R-1227) shows the detail views on a second
// server: its agent is provisioned and never runs, and the spec pushes a fixed report through
// the real agent route with that agent's own key, so every view has data a test box does not
// have (compose projects, Proxmox guests, ZFS pools, package and process names).

import { login, clickItemByName, click, textContentOf } from "../lib/live.js";
import {
  CROSS,
  DRAWER,
  PAGE,
  adoptedFrom,
  agentReport,
  closeDrawer,
  createCheck,
  fixtureAgentConf,
  makeShot,
  objectOf,
  objectsOf,
  openCrossView,
  openDrawer,
  openListView,
  openServer,
  openTab,
  postReport,
  serverId,
  waitForAny,
  waitForObjectRow,
  waitForPage,
} from "../lib/monitoring-live.js";

const AGENT = process.env.AH_E2E_AGENT;
const FINDING = process.env.AH_E2E_FINDING;
const FIXTURE_AGENT = process.env.AH_E2E_FIXTURE_AGENT;
const SERVER_NAME = "e2e-server";
const FIXTURE_SERVER = "e2e-fixture";
// One check per detail view; every type is push only, so only the pushed report rates it.
const FIXTURE_CHECKS = {
  "fixture-live": "agent_resources",
  "fixture-system": "system_state",
  "fixture-zfs": "zfs_health",
  "fixture-docker": "docker_health",
  "fixture-backups": "proxmox_backup",
};
const SECURITY_PACKAGES = [
  "openssl",
  "libssl3",
  "linux-image-amd64",
  "libc6",
  "curl",
  "libcurl4",
  "sudo",
];
const SILENT = '.status-footer [data-field="silent"]';
// The checks without a result: they have no object yet.
const WAITING = `${PAGE} .off-row .off-name`;
const WAIT = 30000;
// The auto-refresh of the monitoring page is 30 s, the pulse of the status bar 60 s.
const REFRESH_WAIT = 75000;

// The id of the fixture server, once its agent is known.
let fixtureId;

const shot = makeShot("server-page", WAIT);

describe("Monitoring server page against a real agent (arch-monitoring-ui T11)", () => {
  before(() => {
    for (const [name, value] of Object.entries({
      AH_E2E_AGENT: AGENT,
      AH_E2E_FINDING: FINDING,
    })) {
      if (!value) {
        throw new Error(
          `${name} is not set: run the spec through scripts/tests/desktop_e2e_monitoring.sh`,
        );
      }
    }
    agentReport(AGENT);
  });

  it("opens the server page with the agent's port finding", async () => {
    await login();
    await openListView();
    await openServer(SERVER_NAME);
    // Findings stand above the problems and the groups of objects.
    await browser.waitUntil(
      async () => (await domTexts(`${PAGE} .inbox-item .inbox-instance`)).includes(FINDING),
      { timeout: REFRESH_WAIT, timeoutMsg: `the finding ${FINDING} is not on the server page` },
    );
    await shot("overview");
  });

  it("adopts the port finding into a check that shows the agent's result", async () => {
    const adopted = (name) => adoptedFrom(name, FINDING);
    const item = await findingItem(FINDING);
    // The first action of a finding adopts it, the second dismisses it.
    await click(await item.$(".inbox-actions button:first-of-type"));
    // Adopted and not run yet: no object, so the page names it among the checks that wait.
    await browser.waitUntil(async () => (await domTexts(WAITING)).some(adopted), {
      timeout: REFRESH_WAIT,
      timeoutMsg: `the check of ${FINDING} is not on the server page`,
    });
    expect(await domTexts(`${PAGE} .inbox-item .inbox-instance`)).not.toContain(FINDING);
    await shot("adopted");

    // The port answers: the gateway the agent reports to listens on it.
    agentReport(AGENT);
    const id = await serverId(SERVER_NAME);
    let object = null;
    await browser.waitUntil(
      async () => {
        object = (await objectsOf(id)).find((o) => adopted(o.checkName)) ?? null;
        return object !== null;
      },
      { timeout: WAIT, interval: 1000, timeoutMsg: `the check of ${FINDING} has no object` },
    );
    expect(object.status).toBe("ok");
    await waitForObjectRow(SERVER_NAME, object, (row) => row.status === "ok", FINDING);
    // The checks of the page come with its refresh, slower than its objects.
    await browser.waitUntil(async () => !(await domTexts(WAITING)).some(adopted), {
      timeout: REFRESH_WAIT,
      timeoutMsg: `the check of ${FINDING} still waits for its first result`,
    });

    await openDrawer(object);
    expect(await textContentOf(await $(`${DRAWER} .title`))).toContain(FINDING);
    // The values of the module's result: its chart, closed until asked for.
    const chart = await $(`${DRAWER} section.chart > button`);
    expect(await chart.getAttribute("aria-expanded")).toBe("false");
    await click(chart);
    expect(await $(`${DRAWER} section.chart > button`).getAttribute("aria-expanded")).toBe("true");
    // A probe check stores no series (CHECK_TYPE_METRICS in routers/checks.py), so no curve is
    // drawn: its chart is the status bar, with a measured section for the result just pushed.
    await waitForAny(
      `${DRAWER} section.chart .mon-timeline-seg:not(.mon-timeline-gap)`,
      "the status bar of the module has no measured section",
      REFRESH_WAIT,
    );
    await shot("module-result");
    await closeDrawer();
  });

  it("opens the tile of the processor on a click", async () => {
    const tile = await $(`${PAGE} .vital[data-vital="cpu"]`);
    await tile.waitForExist({ timeout: WAIT, timeoutMsg: "the page has no tile of the processor" });
    await click(tile);
    await waitForAny(
      `${DRAWER} section.metrics [data-metric]`,
      "the drawer of the processor shows no values",
    );
    await shot("processor-open");
    await closeDrawer();
  });

  for (const view of ["certificates", "updates", "backups"]) {
    it(`opens the view ${view} of the whole fleet`, async () => {
      await openCrossView(view);
      await shot(`cross-${view}`);
    });
  }

  it("lists the findings of every server without the adopted one", async () => {
    await openTab("findings");
    const content = '.mon-tab-content[data-tab="findings"]';
    // A table or its empty state; nothing while the tab is not the active one.
    await browser.waitUntil(
      () =>
        browser.execute(
          (sel) => (document.querySelector(sel)?.childElementCount ?? 0) > 0,
          content,
        ),
      { timeout: WAIT, timeoutMsg: "the tab of the findings shows nothing" },
    );
    const text = await browser.execute((sel) => document.querySelector(sel).textContent, content);
    expect(text).not.toContain(FINDING);
    await shot("tab-findings");
  });

  it("shows no dead man's warning while the agent reports", async () => {
    // The positive half: the status bar loaded the monitoring state, and the checks are
    // enabled, so the warning would be shown (it is never shown without an enabled check).
    await $('.status-footer [data-field="problems"]').waitForExist({ timeout: REFRESH_WAIT });
    const summary = await browser.execute(async () =>
      window.__TAURI__.core
        .invoke("api_proxy", { method: "GET", path: "/api/monitoring/status/summary" })
        .then((value) => ({ value }))
        .catch((e) => ({ rejected: String((e && e.message) || e) })),
    );
    if (summary.rejected !== undefined) throw new Error(`status summary: ${summary.rejected}`);
    expect(summary.value.minIntervalS).not.toBeNull();
    expect(Date.now() - Date.parse(summary.value.lastResultAt)).toBeLessThan(10 * 60000);
    expect(await $(SILENT).isExisting()).toBe(false);
    expect(await $(".mon-silent").isExisting()).toBe(false);
    await openTab("overview");
    await shot("status-bar");
  });
});

describe("Monitoring detail views with a fixture report (arch-monitoring-ui-2 T11)", () => {
  before(async () => {
    if (!FIXTURE_AGENT) {
      throw new Error(
        "AH_E2E_FIXTURE_AGENT is not set: run the spec through scripts/tests/desktop_e2e_monitoring.sh",
      );
    }
    const conf = fixtureAgentConf(FIXTURE_AGENT);
    fixtureId = conf.SERVER_ID;
    for (const [name, type] of Object.entries(FIXTURE_CHECKS)) {
      await createCheck(conf.SERVER_ID, name, type);
    }
    const url = `${conf.MONITOR_URL}/agent/${encodeURIComponent(conf.SERVER_ID)}/report`;
    const res = await postReport(url, conf.API_KEY, fixtureReport());
    if (res.status !== 200) throw new Error(`the fixture report was refused: ${res.status} ${res.text}`);
    expect(JSON.parse(res.text).checksUpdated).toBe(Object.keys(FIXTURE_CHECKS).length);
  });

  it("opens the fixture server's page with every check of the report", async () => {
    await openListView();
    // The checks were made past the app's store: the list names the server, and its page shows
    // them, only after the store's refresh, which is slower than clickItemByName waits.
    await browser.waitUntil(
      async () =>
        (
          await browser.execute(() =>
            [...document.querySelectorAll(".mon-srv-item .mon-srv-name")].map((el) =>
              el.textContent.trim(),
            ),
          )
        ).includes(FIXTURE_SERVER),
      { timeout: REFRESH_WAIT, timeoutMsg: `the server list does not name ${FIXTURE_SERVER}` },
    );
    await clickItemByName(".mon-srv-item", ".mon-srv-name", FIXTURE_SERVER);
    await waitForPage(FIXTURE_SERVER);
    const named = new Set((await objectsOf(fixtureId)).map((o) => o.checkName));
    expect([...named].sort()).toEqual(Object.keys(FIXTURE_CHECKS).sort());
    await shot("fixture-page");
  });

  it("shows the top processes behind a processor and a memory above their limit", async () => {
    await openObject("cpu", "CPU");
    await waitForDetail("table.tbl tbody tr");
    expect(await detailTexts("table.tbl tbody tr td.mono")).toEqual([
      "php-fpm8.2",
      "mysqld",
      "clamd",
      "dovecot",
      "nginx",
    ]);
    await shot("fixture-cpu");
    await closeDrawer();

    await openObject("memory", "Memory");
    await waitForDetail("table.tbl tbody tr");
    expect(await detailTexts("table.tbl tbody tr td.mono")).toEqual([
      "mysqld",
      "clamd",
      "php-fpm8.2",
      "redis-server",
      "dovecot",
    ]);
    await shot("fixture-memory");
    await closeDrawer();
  });

  it("names the packages and the killed process behind the system state", async () => {
    await openOnly("updates");
    await waitForDetail("ul.names li");
    expect(await detailTexts("ul.names li")).toEqual(SECURITY_PACKAGES);
    await shot("fixture-updates");
    await closeDrawer();

    await openOnly("reboot");
    await waitForDetail("ul.names li");
    expect(await detailTexts("ul.names li")).toEqual(["linux-image-amd64"]);
    await shot("fixture-reboot");
    await closeDrawer();

    // No object stands for a killed process: the check itself does, beside its objects.
    await openObject("check", "fixture-system");
    await waitForAny(`${DRAWER} section.killed li`, "the drawer names no killed process");
    expect(await domTexts(`${DRAWER} section.killed li`)).toEqual(["php-fpm8.2 (PID 48213)"]);
    await shot("fixture-killed");
    await closeDrawer();
  });

  it("shows scrub, fragmentation and vdev errors of each ZFS pool", async () => {
    await openObject("pool", "rpool");
    await waitForDetail("dl.meta dd");
    expect((await detailTexts("dl.meta dd")).join(" ")).toContain("12");
    expect((await detailTexts("dl.meta dd")).join(" ")).toMatch(/Scrub (abgeschlossen|finished)/);
    expect(await $(`${DRAWER} section.detail table.tbl`).isExisting()).toBe(false);
    await shot("fixture-pool-rpool");
    await closeDrawer();

    await openObject("pool", "tank");
    await waitForDetail("table.tbl tbody tr");
    expect((await detailTexts("dl.meta dd")).join(" ")).toContain("37");
    expect((await detailTexts("dl.meta dd")).join(" ")).toMatch(/Scrub (läuft|running)/);
    // The one vdev with errors: read, write, checksum.
    expect(await detailTexts("table.tbl tbody th.mono")).toEqual(["sdc"]);
    expect(await detailTexts("table.tbl tbody td")).toEqual(["0", "0", "14"]);
    await shot("fixture-pool-tank");
    await closeDrawer();
  });

  // R-1892: the server list is sticky in its grid, so it stays in view while the page
  // scrolls. Sticky holds to the nearest ancestor that is a scroll container: when that is
  // not the element that scrolls, the list scrolls away. The log names both.
  it("keeps the server list in view when the page scrolls", async () => {
    const scrolled = await browser.execute(() => {
      const side = document.querySelector(".mon-split-sidebar");
      for (let el = side.parentElement; el; el = el.parentElement) {
        const y = getComputedStyle(el).overflowY;
        if ((y === "auto" || y === "scroll") && el.scrollHeight > el.clientHeight) {
          el.scrollTop = el.scrollHeight;
          return true;
        }
      }
      return false;
    });
    expect(scrolled).toBe(true);
    const layout = await browser.execute(() => {
      const label = (el) =>
        el ? el.tagName.toLowerCase() + [...el.classList].map((c) => `.${c}`).join("") : "none";
      const side = document.querySelector(".mon-split-sidebar");
      const ancestors = [];
      for (let el = side.parentElement; el; el = el.parentElement) ancestors.push(el);
      const scroller = ancestors.find((el) => el.scrollTop > 0);
      const container = ancestors.find((el) => {
        const s = getComputedStyle(el);
        return ![s.overflowX, s.overflowY].every((o) => o === "visible" || o === "clip");
      });
      return {
        position: getComputedStyle(side).position,
        scroller: label(scroller),
        container: label(container),
        scrollerTop: scroller ? scroller.getBoundingClientRect().top : NaN,
        gridTop: side.parentElement.getBoundingClientRect().top,
        listTop: side.getBoundingClientRect().top,
      };
    });
    console.log(`[R-1892] ${JSON.stringify(layout)}`);
    expect(layout.position).toBe("sticky");
    // The page scrolled past the start of the grid: a list that is not held would be gone.
    expect(layout.gridTop).toBeLessThan(layout.scrollerTop);
    expect(layout.listTop).toBeGreaterThanOrEqual(layout.scrollerTop);
    await shot("fixture-scrolled");
  });

  it("shows a container's compose service, uptime and ports", async () => {
    // Running since a known time: the values before the ports are the uptime and the service.
    await openObject("container", "shop-web-1");
    await waitForDetail("dl.meta dd");
    const web = await detailTexts("dl.meta dd");
    expect(web).toHaveLength(3);
    expect(web[0]).toMatch(/\d/);
    expect(web[1]).toBe("web");
    expect(web[2]).toContain("127.0.0.1:8080->80/tcp");
    // The compose project is an attribute of the object.
    expect(await textContentOf(await $(`${DRAWER} section.attributes`))).toContain("shop");
    await shot("fixture-container");
    await closeDrawer();

    // A stopped worker of the same project is a problem: it stands above the groups too.
    const worker = await objectOf(fixtureId, "container", "shop-worker-1");
    expect(["warning", "critical"]).toContain(worker.status);
    expect(
      await $(`${PAGE} section[aria-labelledby="objects-problems"] ${rowSelector(worker)}`).isExisting(),
    ).toBe(true);

    await openObject("container", "mailcowdockerized-nginx-mailcow-1");
    await waitForDetail("dl.meta dd");
    expect((await detailTexts("dl.meta dd")).join(" ")).toContain("0.0.0.0:443->443/tcp");
    await shot("fixture-container-mailcow");
    await closeDrawer();
  });

  it("shows storage, jobs, verification and the last error of each guest", async () => {
    await openGuest("101");
    const mail = (await detailTexts("dl.meta dd")).join(" ");
    expect(mail).toContain("pbs-main");
    expect(mail).toContain("backup-nightly");
    expect(await $(`${DRAWER} section.detail p.error`).isExisting()).toBe(false);
    await shot("fixture-guest-ok");
    await closeDrawer();

    await openGuest("104");
    expect(await textContentOf(await $(`${DRAWER} section.detail p.error`))).toContain(
      "ERROR: Backup of VM 104 failed",
    );
    await shot("fixture-guest-failed");
    await closeDrawer();

    // Never backed up and in no job: these two lines, nothing about a backup there is not.
    await openGuest("110");
    expect(await detailTexts("dl.meta dd")).toHaveLength(2);
    await shot("fixture-guest-none");
    await closeDrawer();
  });

  it("lists the guests and the last error in the view of the backups", async () => {
    await openCrossView("backups");
    const rows = `${CROSS} .fleet-table tbody tr[data-status]`;
    await browser.waitUntil(async () => (await $$(rows)).length === 3, {
      timeout: WAIT,
      timeoutMsg: "the view of the backups does not list the fixture guests",
    });
    // The worst first: never backed up, too old, up to date.
    expect(
      await browser.execute(
        (sel) => [...document.querySelectorAll(sel)].map((tr) => tr.dataset.status),
        rows,
      ),
    ).toEqual(["critical", "warning", "ok"]);
    expect((await domTexts(`${CROSS} .backup-reason`)).join(" ")).toContain(
      "No space left on device",
    );
    await shot("fixture-cross-backups");
  });

  it("counts the updates in their view and names the packages one click away", async () => {
    await openCrossView("updates");
    const rows = `${CROSS} .fleet-table tbody tr[data-status]`;
    await waitForAny(`${rows} .updates-reason`, "the view of the updates lists no server");
    const own = await browser.execute(
      (sel, name) =>
        [...document.querySelectorAll(sel)].findIndex((tr) => tr.textContent.includes(name)),
      rows,
      FIXTURE_SERVER,
    );
    expect(own).toBeGreaterThanOrEqual(0);
    const row = (await $$(rows))[own];
    expect(await textContentOf(await row.$(".updates-reason"))).toContain(
      `${SECURITY_PACKAGES.length} security updates pending`,
    );
    await shot("fixture-cross-updates");
    await click(await row.$("button.fleet-open"));
    await waitForDetail("ul.names li");
    expect(await detailTexts("ul.names li")).toEqual(SECURITY_PACKAGES);
    await closeDrawer();
  });
});

const rowSelector = (object) => `button.row[data-key="${object.key}"]`;

async function openObject(kind, name) {
  await openDrawer(await objectOf(fixtureId, kind, name));
}

// The one object of this kind the fixture server has, whatever its name.
async function openOnly(kind) {
  const own = (await objectsOf(fixtureId)).filter((o) => o.kind === kind);
  expect(own).toHaveLength(1);
  await openDrawer(own[0]);
}

// A guest by its VMID: its name also says its type.
async function openGuest(vmid) {
  const guest = (await objectsOf(fixtureId)).find(
    (o) => o.kind === "guest-backup" && o.attributes.some((a) => a.key === "vmid" && a.value === vmid),
  );
  if (!guest) throw new Error(`the fixture server has no guest ${vmid}`);
  await openDrawer(guest);
  await waitForDetail("dl.meta dd");
}

// The block of the open drawer that only this kind of object has.
async function waitForDetail(selector) {
  await waitForAny(`${DRAWER} section.detail ${selector}`, `the drawer shows no ${selector}`);
}

const detailTexts = (selector) => domTexts(`${DRAWER} section.detail ${selector}`);

// The texts of every match in one call: the page re-renders on its refresh, and a handle per
// element (texts() of live.js) can go stale between two of them.
async function domTexts(selector) {
  return browser.execute(
    (sel) => [...document.querySelectorAll(sel)].map((el) => el.textContent.trim()),
    selector,
  );
}

// A finding named after its module (an md RAID found by its package) has no .inbox-instance,
// so the item is found in the page and not by asking each one. The script returns the element
// itself: an index followed by a second query could point at another item after a re-render.
async function findingItem(instance) {
  const ref = await browser.execute(
    (want) =>
      [...document.querySelectorAll(".inbox-item")].find(
        (el) => el.querySelector(".inbox-instance")?.textContent.trim() === want,
      ) ?? null,
    instance,
  );
  if (!ref) throw new Error(`no finding ${instance} in the inbox`);
  return $(ref);
}

// A fixed report in the agent's wire form, invented for the look of the views: a mail and a
// shop stack, three guests (one backed up, one outdated with a failed run, one never), a
// healthy and a degraded pool, pending security updates with a reboot and an OOM kill, and a
// busy CPU. Times are relative to the push.
function fixtureReport() {
  const now = Math.floor(Date.now() / 1000);
  const hour = 3600;
  const day = 24 * hour;
  const mib = 1024 * 1024;
  const container = (fields) => ({
    state: "running",
    restart_count: 0,
    exit_code: 0,
    oom_killed: false,
    restart_policy: "unless-stopped",
    ports: [],
    ...fields,
  });
  const mailcow = (id, service, image, ports) =>
    container({
      id,
      name: `mailcowdockerized-${service}-mailcow-1`,
      image,
      compose_project: "mailcow",
      compose_service: `${service}-mailcow`,
      ports,
      started_at: now - 12 * day,
    });
  return {
    uptime_seconds: 3 * day,
    docker: {
      available: true,
      containers: [
        mailcow("3f8a1c6d2e07", "postfix", "ghcr.io/mailcow/postfix:1.80", [
          "0.0.0.0:25->25/tcp",
          "0.0.0.0:587->587/tcp",
        ]),
        mailcow("9c41f0a7be32", "nginx", "ghcr.io/mailcow/nginx:1.03", [
          "0.0.0.0:80->80/tcp",
          "0.0.0.0:443->443/tcp",
        ]),
        mailcow("d27b5e90a1f4", "dovecot", "ghcr.io/mailcow/dovecot:2.33", ["0.0.0.0:993->993/tcp"]),
        container({
          id: "5b0e7d21c4a9",
          name: "shop-web-1",
          image: "nginx:1.27",
          compose_project: "shop",
          compose_service: "web",
          ports: ["127.0.0.1:8080->80/tcp"],
          started_at: now - 2 * hour,
        }),
        container({
          id: "e61c09b47d58",
          name: "shop-worker-1",
          image: "registry.example.com/shop/worker:2.4",
          state: "exited",
          exit_code: 1,
          restart_policy: "no",
          compose_project: "shop",
          compose_service: "worker",
          started_at: now - 40 * 60,
        }),
        container({
          id: "a90d3b7c55e1",
          name: "watchtower",
          image: "containrrr/watchtower:latest",
          started_at: now - 3 * day,
        }),
      ],
    },
    proxmox: {
      available: true,
      vms: [
        {
          vmid: 101,
          name: "mail",
          type: "qemu",
          status: "running",
          last_backup_ts: now - 6 * hour,
          backup_storage: "pbs-main",
          backup_size: 18_400 * mib,
          backup_verify: "ok",
          backup_jobs: [{ id: "backup-nightly", schedule: "21:00", storage: "pbs-main" }],
        },
        {
          vmid: 104,
          name: "shop-db",
          type: "qemu",
          status: "running",
          last_backup_ts: now - 50 * hour,
          backup_storage: "pbs-main",
          backup_size: 41_200 * mib,
          backup_verify: "failed",
          backup_jobs: [{ id: "backup-nightly", schedule: "21:00", storage: "pbs-main" }],
          backup_error:
            "ERROR: Backup of VM 104 failed - vma_queue_write: write error - No space left on device",
          backup_error_ts: now - 3 * hour,
        },
        { vmid: 110, name: "ci-runner", type: "lxc", status: "running", backup_jobs: [] },
      ],
    },
    zfs: {
      available: true,
      pools: [
        {
          name: "rpool",
          health: "ONLINE",
          capacity_percent: 41,
          fragmentation_percent: 12,
          scrub: { state: "FINISHED", errors: 0, end: now - 4 * day },
          vdev_errors: [],
        },
        {
          name: "tank",
          health: "DEGRADED",
          capacity_percent: 83,
          fragmentation_percent: 37,
          scrub: { state: "SCANNING", errors: 0 },
          vdev_errors: [{ name: "sdc", read: 0, write: 0, checksum: 14 }],
        },
      ],
    },
    system_state: {
      reboot_required: true,
      time_synchronized: true,
      security_updates: SECURITY_PACKAGES.length,
      oom_kills: 1,
      security_packages: SECURITY_PACKAGES,
      reboot_packages: ["linux-image-amd64"],
      oom_processes: [{ pid: 48213, name: "php-fpm8.2" }],
    },
    resources: {
      cpu_percent: 93.4,
      memory_percent: 88.2,
      memory_used_mb: 14451,
      memory_total_mb: 16384,
      swap_percent: 4.1,
      swap_total_mb: 2048,
      swap_used_mb: 84,
      load_1m: 7.9,
      load_5m: 5.2,
      load_15m: 3.4,
      cpu_count: 8,
      disks: [{ mount: "/", percent: 58, used_gb: 116, total_gb: 200, free_gb: 84, fstype: "ext4" }],
      top_processes: {
        cpu: [
          { pid: 48213, name: "php-fpm8.2", cpu_pct: 41.7 },
          { pid: 2210, name: "mysqld", cpu_pct: 22.3 },
          { pid: 31877, name: "clamd", cpu_pct: 12.9 },
          { pid: 1543, name: "dovecot", cpu_pct: 6.1 },
          { pid: 912, name: "nginx", cpu_pct: 3.8 },
        ],
        memory: [
          { pid: 2210, name: "mysqld", rss: 4300 * mib },
          { pid: 31877, name: "clamd", rss: 1330 * mib },
          { pid: 48213, name: "php-fpm8.2", rss: 512 * mib },
          { pid: 4411, name: "redis-server", rss: 310 * mib },
          { pid: 1543, name: "dovecot", rss: 96 * mib },
        ],
      },
    },
  };
}
