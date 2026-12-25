// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Live (arch-monitoring-neu-p2b T11, R-1885, R-1826): exceptions made in the drawer of an object
// and listed in the tab "Ausgeblendet", with a screenshot of every step in both themes.
// desktop_e2e_monitoring.sh runs it last and passes the containers of both agents and the port
// finding the second spec adopted.
//
// - A nearly full volume of the fixture server is kept out of the rating until tomorrow: the
//   next report marks it, the tab lists the exception as active, and once it is ended the next
//   report rates the volume again. The fixture agent never runs: the spec pushes its fixed
//   report, for the exception holds from the next run of the check on.
// - A rule of the adopted port check (a catalog probe, the only kind with rules) is kept out:
//   the drawer marks that rule "ausgenommen".
// - The fixture server gets a tag, and "do not notify" for the tag in a weekly window three
//   days ahead rests now.
//
// The box may be reused: what an earlier run left (exceptions with the reason's prefix, the
// tag) goes before and after.

import { spawnSync } from "node:child_process";
import { login, clickItemByName, click } from "../lib/live.js";
import { makeShot, apiProxy, pushFixtureReport } from "../lib/monitoring-live.js";

const AGENT = process.env.AH_E2E_AGENT;
const FIXTURE_AGENT = process.env.AH_E2E_FIXTURE_AGENT;
const FINDING = process.env.AH_E2E_FINDING;
const SERVER_NAME = "e2e-server";
const FIXTURE_SERVER = "e2e-fixture";
// The volume the fixture report fills to 96 % and one it leaves calm.
const FULL_VOLUME = "/rpool/data/subvol-231-disk-0";
const CALM_VOLUME = "/rpool/data/subvol-200-disk-0";
const PAGE = ".page-objects";
const DRAWER = '.drawer[role="dialog"]';
const DIALOG = '.modal-panel[role="dialog"]';
const HIDDEN = '.mon-tab-content[data-tab="hidden"]';
const TAG = "e2e-exceptions";
// Every reason this spec writes starts with it, so cleaning up finds its leftovers.
const PREFIX = "e2e T11";
const REASON = `${PREFIX} ${Date.now()}`;
// The bound of every wait for a condition (.claude/rules/testing.md).
const WAIT = 30000;

const shot = makeShot("exceptions", WAIT);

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

async function openTab(id) {
  await $(`.mon-tabs [data-tab="${id}"]`).click();
}

async function openListView() {
  await $('.sidebar-nav [data-nav="monitoring"]').click();
  await openTab("overview");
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

async function openServer(name) {
  await clickItemByName(".mon-srv-item", ".mon-srv-name", name);
  await waitForPage(name);
}

async function servers() {
  return apiProxy("GET", "/api/servers");
}

async function serverId(name) {
  const server = (await servers()).find((s) => s.name === name);
  if (!server) throw new Error(`the hub has no server ${name}`);
  return server.id;
}

async function objectsOf(id) {
  return apiProxy("GET", `/api/monitoring/objects?server_id=${encodeURIComponent(id)}&limit=1000`);
}

async function mountOf(id, mount) {
  const object = (await objectsOf(id)).find((o) => o.kind === "mount" && o.name === mount);
  if (!object) throw new Error(`the fixture server has no object of the mount ${mount}`);
  return object;
}

const rowOf = (key) => `button.row[data-key="${key}"]`;

// The row of an object. A group draws rows once it is open, 60 at a time, and a hidden object
// sorts last. Searched within the group: an object with a problem has a second row under
// Probleme, and a page-wide selector would match both (strictSelectors).
async function findRow(object) {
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

async function rowState(object) {
  const row = await findRow(object);
  return {
    status: await row.getAttribute("data-status"),
    mark: await row.$("span.exception").isExisting(),
  };
}

// The page loads its objects when it mounts: leaving the tab and coming back shows what the
// last report made of them, until `want` holds for the row of `object`.
async function waitForRow(name, object, want, what) {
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

async function openDrawer(object) {
  await click(await findRow(object));
  await $(DRAWER).waitForExist({ timeout: WAIT, timeoutMsg: `the drawer of ${object.name} did not open` });
}

async function closeDrawer() {
  await browser.keys("Escape");
  await browser.waitUntil(async () => !(await $(DRAWER).isExisting()), {
    timeout: WAIT,
    timeoutMsg: "Escape did not close the drawer",
  });
}

// The exception dialog from the drawer's button (the object has no exception of its own yet).
async function openDialog() {
  await click(await $(`${DRAWER} section.exception button`));
  await $(DIALOG).waitForExist({ timeout: WAIT, timeoutMsg: "the exception dialog did not open" });
}

async function choose(name, value) {
  const input = await $(`${DIALOG} input[type="radio"][name="${name}"][value="${value}"]`);
  await input.waitForExist({ timeout: WAIT, timeoutMsg: `the dialog offers no ${name} ${value}` });
  // The input is 1px and transparent; its label is what a user clicks.
  await click(await input.parentElement());
  await browser.waitUntil(() => input.isSelected(), {
    timeout: WAIT,
    timeoutMsg: `the ${name} ${value} was not chosen`,
  });
}

async function chosen(name, value) {
  return $(`${DIALOG} input[type="radio"][name="${name}"][value="${value}"]`).isSelected();
}

// The duration switch: permanent, once, weekly.
async function chooseDuration(index) {
  const button = (await $$(`${DIALOG} .seg button[role="radio"]`))[index];
  await click(button);
  await browser.waitUntil(async () => (await button.getAttribute("aria-checked")) === "true", {
    timeout: WAIT,
    timeoutMsg: `the duration ${index} was not chosen`,
  });
}

async function setReason() {
  await $(`${DIALOG} .form input[name="reason"]`).setValue(REASON);
}

// Next, the summary, then create; the dialog closes once the exception is saved.
async function confirmAndCreate(name) {
  const primary = `${DIALOG} .modal-footer .ui-btn-primary`;
  expect(await $(`${DIALOG} p.problem`).isExisting()).toBe(false);
  await shot(`${name}-dialog`);
  await click(await $(primary));
  await $(`${DIALOG} dl.summary`).waitForExist({
    timeout: WAIT,
    timeoutMsg: "the dialog did not ask to confirm",
  });
  await shot(`${name}-confirm`);
  await click(await $(primary));
  await browser.waitUntil(async () => !(await $(DIALOG).isExisting()), {
    timeout: WAIT,
    timeoutMsg: "the dialog did not close after saving",
  });
}

// The exception of this run with `scopeKind`, as the service lists it now.
async function ownException(scopeKind) {
  const found = (await apiProxy("GET", "/api/monitoring/exceptions")).filter(
    (e) => e.reason === REASON && e.scopeKind === scopeKind,
  );
  if (found.length !== 1) {
    throw new Error(`expected one ${scopeKind} exception of this run, the service lists ${found.length}`);
  }
  return found[0];
}

// The tab "Ausgeblendet" loads when it opens: the group whose list holds the exception.
async function hiddenGroupOf(id) {
  const line = `${HIDDEN} li[data-id="${id}"]`;
  await openTab("overview");
  await openTab("hidden");
  await $(line).waitForExist({ timeout: WAIT, timeoutMsg: `the tab lists no exception ${id}` });
  return browser.execute((sel) => document.querySelector(sel).closest("section").dataset.group, line);
}

// Ends what a run of this spec made and takes the tag off the fixture server.
async function cleanUp() {
  for (const e of await apiProxy("GET", "/api/monitoring/exceptions")) {
    if (e.endedAt === null && (e.reason ?? "").startsWith(PREFIX)) {
      await apiProxy("DELETE", `/api/monitoring/exceptions/${encodeURIComponent(e.id)}`);
    }
  }
  const fixture = (await servers()).find((s) => s.name === FIXTURE_SERVER);
  const tags = fixture?.tags ?? [];
  if (tags.includes(TAG)) {
    await apiProxy("PUT", `/api/servers/${encodeURIComponent(fixture.id)}`, {
      tags: tags.filter((t) => t !== TAG),
    });
  }
}

describe("Monitoring: exceptions from the drawer and the tab Ausgeblendet (arch-monitoring-neu-p2b T11)", () => {
  before(async () => {
    for (const [name, value] of Object.entries({
      AH_E2E_AGENT: AGENT,
      AH_E2E_FIXTURE_AGENT: FIXTURE_AGENT,
      AH_E2E_FINDING: FINDING,
    })) {
      if (!value) {
        throw new Error(
          `${name} is not set: run the spec through scripts/tests/desktop_e2e_monitoring.sh`,
        );
      }
    }
    agentReport();
    await login();
    await cleanUp();
    await pushFixtureReport(FIXTURE_AGENT);
  });

  after(async () => {
    await cleanUp();
  });

  it("keeps a volume out of the rating until tomorrow, lists it and rates it again once ended", async () => {
    const volume = await mountOf(await serverId(FIXTURE_SERVER), FULL_VOLUME);
    await openListView();
    await openServer(FIXTURE_SERVER);
    const before = await rowState(volume);
    expect(before.status).not.toBe("hidden");
    expect(before.mark).toBe(false);

    await openDrawer(volume);
    await openDialog();
    // The dialog starts at the narrowest scope: this object, kept out of the rating.
    expect(await chosen("scope", "object")).toBe(true);
    expect(await chosen("effect", "no_rating")).toBe(true);
    await chooseDuration(1);
    // Tomorrow at this time, in the app's own zone, as the picker writes it.
    await browser.execute((sel) => {
      const d = new Date(Date.now() + 24 * 3600 * 1000);
      const p = (n) => String(n).padStart(2, "0");
      const input = document.querySelector(sel);
      input.value = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }, `${DIALOG} input[type="datetime-local"]`);
    await setReason();
    await confirmAndCreate("object");
    await closeDrawer();

    const exception = await ownException("object");
    expect(exception).toMatchObject({ effect: "no_rating", durationKind: "once", state: "active" });
    expect(exception.objectPattern).toContain("subvol-231");

    await pushFixtureReport(FIXTURE_AGENT);
    const hidden = await waitForRow(
      FIXTURE_SERVER,
      volume,
      (s) => s.status === "hidden",
      "the volume did not turn hidden after the next report",
    );
    expect(hidden.mark).toBe(true);
    await (await findRow(volume)).scrollIntoView({ block: "center" });
    await shot("object-hidden");

    expect(await hiddenGroupOf(exception.id)).toBe("active");
    const line = `${HIDDEN} li[data-id="${exception.id}"]`;
    expect(await $(line).getText()).toContain(REASON);
    await shot("tab-active");

    // End is the last action of the line, and it asks first.
    const actions = await $$(`${line} .actions button`);
    await click(actions[actions.length - 1]);
    const yes = await $(".confirm-layer .modal-panel .btn.danger");
    await yes.waitForExist({ timeout: WAIT, timeoutMsg: "ending did not ask first" });
    await click(yes);
    await browser.waitUntil(async () => !(await $(line).isExisting()), {
      timeout: WAIT,
      timeoutMsg: "the ended exception stayed in the tab",
    });

    await pushFixtureReport(FIXTURE_AGENT);
    const rated = await waitForRow(
      FIXTURE_SERVER,
      volume,
      (s) => s.status === before.status,
      "the volume was not rated again after the exception ended",
    );
    expect(rated.mark).toBe(false);
  });

  it("keeps a rule of a catalog probe out, and the drawer marks that rule", async () => {
    const e2eId = await serverId(SERVER_NAME);
    const probes = (await apiProxy("GET", "/api/monitoring/status")).filter(
      (c) => c.serverId === e2eId && c.moduleId && c.checkType === "probe",
    );
    const check = probes.find((c) => c.name.endsWith(` · ${FINDING}`)) ?? probes[0];
    if (!check) throw new Error(`${SERVER_NAME} has no catalog probe: the second spec adopts one`);
    const object = (await objectsOf(e2eId)).find((o) => o.checkId === check.id);
    if (!object) throw new Error(`the check ${check.name} has no object yet`);

    await openListView();
    await openServer(SERVER_NAME);
    await openDrawer(object);
    // The rule scope needs the rules of the check, which the drawer loads.
    const rules = `${DRAWER} section.rules table.tbl tr[data-origin]`;
    await $(rules).waitForExist({ timeout: WAIT, timeoutMsg: "the drawer shows no rules" });
    expect(await $$(`${rules}[data-excepted]`)).toHaveLength(0);

    await openDialog();
    await choose("scope", "rule");
    expect(await chosen("effect", "no_rating")).toBe(true);
    await setReason();
    await confirmAndCreate("rule");

    const exception = await ownException("rule");
    expect(exception).toMatchObject({ scopeValue: check.id, effect: "no_rating", state: "active" });
    expect(exception.ruleKey).toBeTruthy();
    // The drawer stays open and asks for the exceptions again once the dialog closes.
    await browser.waitUntil(async () => (await $$(`${rules}[data-excepted]`)).length === 1, {
      timeout: WAIT,
      timeoutMsg: "the drawer did not mark the excepted rule",
    });
    await shot("rule-excepted");
    await closeDrawer();

    expect(await hiddenGroupOf(exception.id)).toBe("active");
  });

  it("does not notify for a tag in a weekly window, and rests outside it", async () => {
    const fixture = (await servers()).find((s) => s.name === FIXTURE_SERVER);
    // The tag first, so the dialog offers it first.
    await apiProxy("PUT", `/api/servers/${encodeURIComponent(fixture.id)}`, {
      tags: [TAG, ...(fixture.tags ?? [])],
    });
    // The monitoring view reads the servers and their tags when it opens.
    await $('.sidebar-nav [data-nav="dashboard"]').click();
    await openListView();
    await openServer(FIXTURE_SERVER);
    await openDrawer(await mountOf(fixture.id, CALM_VOLUME));
    await openDialog();
    await choose("scope", "tag");
    expect(await $(`${DIALOG} select`).getValue()).toBe(TAG);
    expect(await chosen("effect", "no_notify")).toBe(true);
    await chooseDuration(2);
    // Only the day three days ahead (the days run from Monday, 0): the window does not hold now.
    await browser.execute((sel) => {
      const day = (new Date().getDay() + 6 + 3) % 7;
      document.querySelectorAll(sel).forEach((box, i) => {
        if (box.checked !== (i === day)) box.click();
      });
    }, `${DIALOG} .days label.check input`);
    await setReason();
    await confirmAndCreate("tag");
    await closeDrawer();

    const created = await ownException("tag");
    expect(created).toMatchObject({ scopeValue: TAG, effect: "no_notify", durationKind: "weekly" });
    // The hub tells the service of the new tag on its own: until then the exception takes in no
    // object.
    let exception = created;
    await browser.waitUntil(
      async () => {
        exception = await ownException("tag");
        return exception.affected > 0;
      },
      { timeout: WAIT, timeoutMsg: "the tag exception never took in the fixture server's objects" },
    );
    expect(exception).toMatchObject({ state: "resting", reviewReason: null });
    expect(await hiddenGroupOf(exception.id)).toBe("resting");
    await shot("tab-resting");
  });
});
