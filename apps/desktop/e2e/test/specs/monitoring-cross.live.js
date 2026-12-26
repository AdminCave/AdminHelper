// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Live (arch-monitoring-neu-p2c T14, R-1886, R-1534, R-1535, R-1544): the tab "Objekte", the
// nine views of the tab "Querschnitte", an exception for a guest in its whole cluster and
// "Verbinden" on the server page, with a screenshot of every step in both themes.
// desktop_e2e_monitoring.sh passes the containers of both agents and the connection of the
// fixture server; the second spec made the checks of that server, the third its services check.
//
// The fixture agent never runs: the spec pushes the fixed report with disks, services and
// guests of its own. One guest has an old backup, one is stopped. The box may be reused: what
// an earlier run left (exceptions with the reason's prefix) goes before and after.

import {
  login,
  click,
  texts,
  textContentOf,
  typeInTerminal,
  waitForTerminalLine,
} from "../lib/live.js";
import {
  CROSS,
  CROSS_VIEWS,
  DIALOG,
  DRAWER,
  FIXTURE_CLUSTER,
  FIXTURE_VOLUMES,
  PAGE,
  agentReport,
  chosen,
  closeDrawer,
  createCheck,
  createException,
  endExceptions,
  endInHiddenTab,
  hiddenGroupOf,
  makeShot,
  objectOf,
  openCrossView,
  openListView,
  openServer,
  openTab,
  ownException,
  pushFixtureReport,
  serverId,
  waitForObjectRow,
} from "../lib/monitoring-live.js";

const AGENT = process.env.AH_E2E_AGENT;
const FIXTURE_AGENT = process.env.AH_E2E_FIXTURE_AGENT;
const SSH_CONNECTION = process.env.AH_E2E_SSH_CONNECTION;
const FIXTURE_SERVER = "e2e-fixture";
const OBJECTS = '.mon-tab-content[data-tab="objects"]';
const SESSION_TAB = ".session-tab-wrap .session-tab";
// The volume the fixture report fills to 96 %.
const FULL_VOLUME = "/rpool/data/subvol-231-disk-0";
// "/", "/boot/efi" and the volumes of the guests.
const MOUNTS = FIXTURE_VOLUMES + 2;
const OLD_GUEST = "LXC 231 (nextcloud)";
const STOPPED_GUEST = "LXC 240 (archive)";
const WORN_DISK = "/dev/sdb";
// What every view must show of the fixture server; "certificates" and "domains" have nothing to
// show there.
const EXPECTED = {
  disks: WORN_DISK,
  pools: "rpool",
  mounts: FULL_VOLUME,
  containers: "pbs-exporter",
  services: "cron",
  updates: "Security updates",
  backups: OLD_GUEST,
};
// Every reason this spec writes starts with it, so cleaning up finds its leftovers.
const PREFIX = "e2e cross";
const REASON = `${PREFIX} ${Date.now()}`;
// The bound of every wait for a condition (.claude/rules/testing.md).
const WAIT = 30000;

const shot = makeShot("cross", WAIT);

// The blocks this spec adds to the fixed report. Times are relative to the push.
function blocks() {
  const now = Math.floor(Date.now() / 1000);
  const hour = 3600;
  const iso = (ago) => new Date((now - ago) * 1000).toISOString();
  const disk = (device, model, serial, fields = {}) => ({
    device,
    model,
    serial,
    protocol: "ATA",
    kind: "HDD",
    smart_passed: true,
    temp_c: 34,
    power_on_hours: 21_400,
    smartctl_status: 0,
    reallocated_sectors: 0,
    spin_retry_count: 0,
    reallocation_events: 0,
    pending_sectors: 0,
    uncorrectable: 0,
    reported_uncorrect: 0,
    udma_crc_errors: 0,
    ...fields,
  });
  const unit = (name, fields = {}) => ({
    unit: name,
    active_state: "active",
    sub_state: "running",
    enabled_state: "enabled",
    result: "success",
    since: iso(72 * hour),
    restarts: "0",
    memory_bytes: String(6 * 1024 * 1024),
    ...fields,
  });
  // The view of the services lists only what does not run.
  const dead = {
    active_state: "failed",
    sub_state: "failed",
    result: "exit-code",
    exit: "status=1/FAILURE",
    since: iso(hour),
    memory_bytes: "",
  };
  const guest = (vmid, name, backupAge, fields = {}) => ({
    vmid,
    name,
    type: "lxc",
    status: "running",
    last_backup_ts: now - backupAge * hour,
    backup_storage: "pbs-main",
    backup_size: 61_000 * 1024 * 1024,
    backup_verify: "ok",
    backup_jobs: [{ id: "backup-nightly", schedule: "02:30", storage: "pbs-main" }],
    ...fields,
  });
  return {
    smart: [
      disk("/dev/sda", "ST4000VN008", "E2E-0001"),
      disk(WORN_DISK, "ST4000VN008", "E2E-0002", { pending_sectors: 3 }),
      {
        device: "/dev/nvme0n1",
        model: "SAMSUNG MZVL2512",
        serial: "E2E-0003",
        protocol: "NVMe",
        kind: "NVMe",
        smart_passed: true,
        temp_c: 41,
        power_on_hours: 8_760,
        smartctl_status: 0,
        available_spare_pct: 100,
        percentage_used: 12,
        media_errors: 0,
        critical_warning: 0,
      },
    ],
    systemd: {
      all_services: [unit("ssh.service"), unit("cron.service", dead), unit("pveproxy.service")],
      failed: ["cron.service"],
      failed_details: [{ unit: "cron.service", ...dead }],
      enabled_inactive: [],
      failed_logs: {},
    },
    proxmox: {
      available: true,
      cluster_name: FIXTURE_CLUSTER,
      vms: [
        guest(200, "dns", 7),
        guest(231, "nextcloud", 50),
        guest(240, "archive", 400, { status: "stopped" }),
      ],
    },
  };
}

async function push() {
  await pushFixtureReport(FIXTURE_AGENT, blocks());
}

async function cleanUp() {
  await endExceptions(PREFIX);
}

// The names of the rows as they stand, without the rows a page still holds back.
async function names(root) {
  return browser.execute(
    (sel) =>
      [...document.querySelectorAll(`${sel} .fleet-table tbody button.fleet-open`)].map((b) =>
        b.textContent.trim(),
      ),
    root,
  );
}

async function waitForNames(root, want, what) {
  let seen = [];
  await browser.waitUntil(
    async () => {
      seen = await names(root);
      return want(seen);
    },
    { timeout: WAIT, timeoutMsg: what },
  );
  return seen;
}

// "x von y" beside the filters, as two numbers.
async function shownOf() {
  const text = await textContentOf(await $(`${OBJECTS} span.count`));
  return (text.match(/\d+/g) ?? []).map(Number);
}

async function choosePart(part, value) {
  await $(`${OBJECTS} select[id$="-${part}"]`).selectByAttribute("value", value);
}

async function search(text) {
  await $(`${OBJECTS} .fleet-filters .search input`).setValue(text);
}

// The state of the row with `name` in the open view, null while it is not there.
async function crossState(name) {
  return browser.execute(
    (sel, wanted) => {
      const button = [...document.querySelectorAll(`${sel} button.fleet-open`)].find(
        (b) => b.textContent.trim() === wanted,
      );
      return button?.closest("tr").dataset.status ?? null;
    },
    CROSS,
    name,
  );
}

async function crossRow(name) {
  for (const row of await $$(`${CROSS} .fleet-table tbody tr[data-status]`)) {
    const open = await row.$("button.fleet-open");
    if ((await textContentOf(open)) === name) return row;
  }
  throw new Error(`the view shows no ${name}`);
}

describe("Monitoring across the servers", () => {
  before(async () => {
    for (const [name, value] of Object.entries({
      AH_E2E_AGENT: AGENT,
      AH_E2E_FIXTURE_AGENT: FIXTURE_AGENT,
      AH_E2E_SSH_CONNECTION: SSH_CONNECTION,
    })) {
      if (!value) {
        throw new Error(
          `${name} is not set: run the spec through scripts/tests/desktop_e2e_monitoring.sh`,
        );
      }
    }
    agentReport(AGENT);
    await login();
    await cleanUp();
    await createCheck(await serverId(FIXTURE_SERVER), "fixture-smart", "smart_health");
    await push();
  });

  after(async () => {
    await cleanUp();
  });

  it("filters, searches and sorts the objects of all servers, and opens one", async () => {
    await openListView();
    await openTab("objects");
    await waitForNames(OBJECTS, (n) => n.length > 0, "the tab lists no object");
    await shot("objects");

    await choosePart("server", await serverId(FIXTURE_SERVER));
    await choosePart("kind", "mount");
    const mounts = await waitForNames(
      OBJECTS,
      (n) => n.length === MOUNTS,
      `the tab does not list the ${MOUNTS} mounts of the fixture server`,
    );
    // Worst first, before anybody sorts.
    expect(mounts[0]).toBe(FULL_VOLUME);
    const [shown, total] = await shownOf();
    expect(shown).toBe(MOUNTS);
    expect(total).toBeGreaterThan(MOUNTS);
    await shot("objects-filtered");

    // The head of the name: ascending, then descending.
    const sort = (await $$(`${OBJECTS} th[aria-sort] button.fleet-sort`))[1];
    const order = new Intl.Collator("de", { numeric: true });
    const byName = [...mounts].sort(order.compare);
    await click(sort);
    await waitForNames(
      OBJECTS,
      (n) => n.length === MOUNTS && n.every((name, i) => name === byName[i]),
      "the first click does not sort by name",
    );
    await click(sort);
    await waitForNames(
      OBJECTS,
      (n) => n.length === MOUNTS && n.every((name, i) => name === byName[MOUNTS - 1 - i]),
      "the second click does not turn the order around",
    );

    await search("subvol-231");
    await waitForNames(
      OBJECTS,
      (n) => n.length === 1 && n[0] === FULL_VOLUME,
      "the search does not leave the one volume",
    );
    await click(await $(`${OBJECTS} button.fleet-open`));
    await $(DRAWER).waitForExist({ timeout: WAIT, timeoutMsg: "the row opened no drawer" });
    expect(await textContentOf(await $(`${DRAWER} .title h2`))).toBe(FULL_VOLUME);
    await shot("objects-drawer");
    await closeDrawer();

    await search("no such object");
    const reset = `${OBJECTS} .empty-state button`;
    await $(reset).waitForExist({ timeout: WAIT, timeoutMsg: "no way back from an empty list" });
    await click(await $(reset));
    await browser.waitUntil(
      async () => {
        const [all, of] = await shownOf();
        return all === of && of === total;
      },
      { timeout: WAIT, timeoutMsg: "the filters did not go" },
    );
  });

  for (const view of CROSS_VIEWS) {
    it(`shows the view ${view}`, async () => {
      await openCrossView(view);
      const expected = EXPECTED[view];
      if (expected) {
        await waitForNames(
          CROSS,
          (n) => n.some((name) => name.includes(expected)),
          `the view ${view} does not show ${expected}`,
        );
      }
      await shot(`view-${view}`);
    });
  }

  it("rates a disk with pending sectors in the view of the disks", async () => {
    await openCrossView("disks");
    const rows = await names(CROSS);
    const worn = rows.find((name) => name.includes(WORN_DISK));
    const calm = rows.find((name) => name.includes("/dev/sda"));
    expect(await crossState(worn)).toBe("warning");
    expect(await crossState(calm)).toBe("ok");
  });

  it("keeps a stopped guest in sight without rating it", async () => {
    await openCrossView("backups");
    await waitForNames(
      CROSS,
      (n) => n.includes(STOPPED_GUEST),
      "the view hides the stopped guest",
    );
    // Not rated: it stands below the rated guests, like one with an exception.
    expect(await crossState(STOPPED_GUEST)).toBe("hidden");
    expect(await crossState(OLD_GUEST)).toBe("warning");
    const row = await crossRow(STOPPED_GUEST);
    await row.scrollIntoView({ block: "center" });
    await shot("backups-stopped");
  });

  it("keeps a guest out of the rating in its whole cluster, and rates it again once ended", async () => {
    const guest = await objectOf(await serverId(FIXTURE_SERVER), "guest-backup", OLD_GUEST);
    await openCrossView("backups");
    await waitForNames(CROSS, (n) => n.includes(OLD_GUEST), "the view does not show the guest");
    await click(await (await crossRow(OLD_GUEST)).$("td.acts button"));
    await $(DIALOG).waitForExist({
      timeout: WAIT,
      timeoutMsg: "the row opened no exception dialog",
    });
    // A guest of a cluster starts with the cluster: any of its nodes may report it.
    expect(await chosen("scope", "cluster")).toBe(true);
    expect(await chosen("effect", "no_rating")).toBe(true);
    await createException(REASON, shot, "cluster");

    const exception = await ownException(REASON, "cluster");
    expect(exception).toMatchObject({
      effect: "no_rating",
      scopeValue: FIXTURE_CLUSTER,
      state: "active",
    });

    await push();
    await openListView();
    await openServer(FIXTURE_SERVER);
    const hidden = await waitForObjectRow(
      FIXTURE_SERVER,
      guest,
      (s) => s.status === "hidden",
      "the guest did not turn hidden after the next report",
    );
    expect(hidden.mark).toBe(true);
    await openCrossView("backups");
    await browser.waitUntil(async () => (await crossState(OLD_GUEST)) === "hidden", {
      timeout: WAIT,
      timeoutMsg: "the view still rates the guest",
    });
    await shot("cluster-hidden");

    expect(await hiddenGroupOf(exception.id)).toBe("active");
    await shot("cluster-tab");
    await endInHiddenTab(exception.id);

    await push();
    await openListView();
    await openServer(FIXTURE_SERVER);
    const rated = await waitForObjectRow(
      FIXTURE_SERVER,
      guest,
      (s) => s.status === "warning",
      "the guest was not rated again after the exception ended",
    );
    expect(rated.mark).toBe(false);
  });

  it("connects to the server from its page", async () => {
    await openListView();
    await openServer(FIXTURE_SERVER);
    const connect = `${PAGE} [data-action="connect"]`;
    await $(connect).waitForExist({ timeout: WAIT, timeoutMsg: "the page offers no connection" });
    await shot("connect");
    await click(await $(connect));

    const wanted = `${FIXTURE_SERVER} · ${SSH_CONNECTION}`;
    await browser.waitUntil(
      async () => (await texts(`${SESSION_TAB} .session-tab-name`)).includes(wanted),
      { timeout: WAIT, timeoutMsg: `no session tab "${wanted}" opened` },
    );
    const asked = await waitForTerminalLine(/\(yes\/no|password:/i);
    if (/\(yes\/no/i.test(asked)) {
      await typeInTerminal("yes");
      await waitForTerminalLine(/password:/i);
    }
    await typeInTerminal("e2e");
    // The shell computes it: the echo of the typed line does not match.
    await typeInTerminal("echo AH_E2E_$((40+2))");
    await waitForTerminalLine(/^AH_E2E_42/);
    await shot("connect-session");
  });
});
