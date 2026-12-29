// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Live (arch-monitoring-neu-p2b T11, R-1885, R-1826): exceptions made in the drawer of an object
// and listed in the tab "Ausgeblendet", with a screenshot of every step in both themes.
// desktop_e2e_monitoring.sh passes the containers of both agents and the port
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
// - The full matrix (R-1903), each from the drawer: the fixture server is not checked until
//   tomorrow (every object hidden at once, the check without its switch) and checked again once
//   ended; its check of the volumes is not rated (hidden, the values stay); one volume is not
//   notified (its colour stays, next to the mark).
//
// The box may be reused: what an earlier run left (exceptions with the reason's prefix, the
// tag) goes before and after.

import { login, click } from "../lib/live.js";
import {
  DIALOG,
  DRAWER,
  HIDDEN,
  adoptedFrom,
  agentReport,
  apiProxy,
  choose,
  chosen,
  closeDrawer,
  createException,
  endExceptions,
  endInHiddenTab,
  findRow,
  hiddenGroupOf,
  makeShot,
  objectOf,
  objectsOf,
  openDialog,
  openDrawer,
  openListView,
  openServer,
  ownException,
  pushFixtureReport,
  rowState,
  serverId,
  waitForObjectRow,
} from "../lib/monitoring-live.js";

const AGENT = process.env.AH_E2E_AGENT;
const FIXTURE_AGENT = process.env.AH_E2E_FIXTURE_AGENT;
const FINDING = process.env.AH_E2E_FINDING;
const SERVER_NAME = "e2e-server";
const FIXTURE_SERVER = "e2e-fixture";
// The volume the fixture report fills to 96 % and one it leaves calm.
const FULL_VOLUME = "/rpool/data/subvol-231-disk-0";
const CALM_VOLUME = "/rpool/data/subvol-200-disk-0";
const TAG = "e2e-exceptions";
// Every reason this spec writes starts with it, so cleaning up finds its leftovers.
const PREFIX = "e2e T11";
const REASON = `${PREFIX} ${Date.now()}`;
// The bound of every wait for a condition (.claude/rules/testing.md).
const WAIT = 30000;

const shot = makeShot("exceptions", WAIT);

async function servers() {
  return apiProxy("GET", "/api/servers");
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

// Once, until tomorrow at this time, in the app's own zone, as the picker writes it.
async function untilTomorrow() {
  await chooseDuration(1);
  await browser.execute((sel) => {
    const d = new Date(Date.now() + 24 * 3600 * 1000);
    const p = (n) => String(n).padStart(2, "0");
    const input = document.querySelector(sel);
    input.value = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, `${DIALOG} input[type="datetime-local"]`);
}

// Ends what a run of this spec made and takes the tag off the fixture server.
async function cleanUp() {
  await endExceptions(PREFIX);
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
    agentReport(AGENT);
    await login();
    await cleanUp();
    await pushFixtureReport(FIXTURE_AGENT);
  });

  after(async () => {
    await cleanUp();
  });

  it("keeps a volume out of the rating until tomorrow, lists it and rates it again once ended", async () => {
    const volume = await objectOf(await serverId(FIXTURE_SERVER), "mount", FULL_VOLUME);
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
    await untilTomorrow();
    await createException(REASON, shot, "object");
    await closeDrawer();

    const exception = await ownException(REASON, "object");
    expect(exception).toMatchObject({ effect: "no_rating", durationKind: "once", state: "active" });
    expect(exception.objectPattern).toContain("subvol-231");

    await pushFixtureReport(FIXTURE_AGENT);
    const hidden = await waitForObjectRow(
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

    await endInHiddenTab(exception.id);

    await pushFixtureReport(FIXTURE_AGENT);
    const rated = await waitForObjectRow(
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
    const check = probes.find((c) => adoptedFrom(c.name, FINDING)) ?? probes[0];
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
    await createException(REASON, shot, "rule");

    const exception = await ownException(REASON, "rule");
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
    await openDrawer(await objectOf(fixture.id, "mount", CALM_VOLUME));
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
    await createException(REASON, shot, "tag");
    await closeDrawer();

    const created = await ownException(REASON, "tag");
    expect(created).toMatchObject({ scopeValue: TAG, effect: "no_notify", durationKind: "weekly" });
    // The hub tells the service of the new tag on its own: until then the exception takes in no
    // object.
    let exception = created;
    await browser.waitUntil(
      async () => {
        exception = await ownException(REASON, "tag");
        return exception.affected > 0;
      },
      { timeout: WAIT, timeoutMsg: "the tag exception never took in the fixture server's objects" },
    );
    expect(exception).toMatchObject({ state: "resting", reviewReason: null });
    expect(await hiddenGroupOf(exception.id)).toBe("resting");
    await shot("tab-resting");
  });

  it("does not check a server until tomorrow, and checks it again once ended", async () => {
    const id = await serverId(FIXTURE_SERVER);
    await pushFixtureReport(FIXTURE_AGENT);
    const volume = await objectOf(id, "mount", FULL_VOLUME);
    await openListView();
    await openServer(FIXTURE_SERVER);
    const before = await rowState(volume);
    expect(before.status).not.toBe("hidden");
    await openDrawer(volume);
    await openDialog();
    await choose("scope", "server");
    await choose("effect", "skip");
    await untilTomorrow();
    await createException(REASON, shot, "server-skip");
    await closeDrawer();

    const exception = await ownException(REASON, "server");
    expect(exception).toMatchObject({ scopeValue: id, effect: "skip", state: "active" });
    // No report: the service marks what it stopped itself.
    const objects = await objectsOf(id);
    expect(objects.length).toBeGreaterThan(0);
    expect(objects.filter((o) => o.status !== "not_collected")).toEqual([]);
    expect(objects.filter((o) => o.exception?.id !== exception.id)).toEqual([]);
    await waitForObjectRow(
      FIXTURE_SERVER,
      volume,
      (s) => s.status === "hidden" && s.mark,
      "the volume of a server that is not checked did not turn hidden",
    );
    await shot("server-skipped");
    await openDrawer(volume);
    // The check of a server skip has no switch: the drawer names what stopped it.
    const stopped = await $(`${DRAWER} section.check p.note`);
    await stopped.waitForExist({ timeout: WAIT, timeoutMsg: "the drawer does not say what stopped the check" });
    expect(await stopped.getText()).toContain(REASON);
    await stopped.scrollIntoView({ block: "center" });
    await shot("server-skipped-drawer");
    await closeDrawer();
    // The page knows by now that the checks do not run: they stand with their objects, not among
    // the switched-off ones, whose switch the service would refuse.
    expect(await $("#objects-off").isExisting()).toBe(false);

    expect(await hiddenGroupOf(exception.id)).toBe("active");
    await endInHiddenTab(exception.id);
    await pushFixtureReport(FIXTURE_AGENT);
    const rated = await waitForObjectRow(
      FIXTURE_SERVER,
      volume,
      (s) => s.status === before.status,
      "the volume was not rated again after the server skip ended",
    );
    expect(rated.mark).toBe(false);
  });

  it("does not rate a whole check, and its values stay", async () => {
    const id = await serverId(FIXTURE_SERVER);
    const volume = await objectOf(id, "mount", FULL_VOLUME);
    await openListView();
    await openServer(FIXTURE_SERVER);
    const before = await rowState(volume);
    await openDrawer(volume);
    await openDialog();
    await choose("scope", "check");
    await choose("effect", "no_rating");
    await createException(REASON, shot, "check-unrated");
    await closeDrawer();

    const exception = await ownException(REASON, "check");
    expect(exception).toMatchObject({ scopeValue: volume.checkId, effect: "no_rating" });
    await waitForObjectRow(
      FIXTURE_SERVER,
      volume,
      (s) => s.status === "hidden" && s.mark,
      "the volume of a check that is not rated did not turn hidden",
    );
    // What it measures stays, without a threshold or a rating.
    const now = (await objectsOf(id)).find((o) => o.key === volume.key);
    const values = (o) => o.metrics.map((m) => [m.key, m.value]);
    expect(volume.metrics.length).toBeGreaterThan(0);
    expect(values(now)).toEqual(values(volume));
    expect(now.metrics.filter((m) => m.warn !== null || m.status !== null)).toEqual([]);
    await openDrawer(volume);
    await shot("check-unrated-drawer");
    await closeDrawer();

    expect(await hiddenGroupOf(exception.id)).toBe("active");
    await endInHiddenTab(exception.id);
    await waitForObjectRow(
      FIXTURE_SERVER,
      volume,
      (s) => s.status === before.status && !s.mark,
      "the volume was not rated again after the check exception ended",
    );
  });

  it("does not notify for one volume, whose colour stays", async () => {
    const volume = await objectOf(await serverId(FIXTURE_SERVER), "mount", FULL_VOLUME);
    await openListView();
    await openServer(FIXTURE_SERVER);
    const before = await rowState(volume);
    await openDrawer(volume);
    await openDialog();
    expect(await chosen("scope", "object")).toBe(true);
    await choose("effect", "no_notify");
    await createException(REASON, shot, "object-muted");
    await closeDrawer();

    // The first test left an ended exception of the same scope: the list names the running ones.
    const exception = await ownException(REASON, "object");
    expect(exception).toMatchObject({ effect: "no_notify", state: "active" });
    const muted = await waitForObjectRow(
      FIXTURE_SERVER,
      volume,
      (s) => s.mark,
      "the muted volume got no mark",
    );
    expect(muted.status).toBe(before.status);
    await (await findRow(volume)).scrollIntoView({ block: "center" });
    await shot("object-muted");
    await openDrawer(volume);
    await shot("object-muted-drawer");
    await closeDrawer();
    expect(await hiddenGroupOf(exception.id)).toBe("active");
  });
});
