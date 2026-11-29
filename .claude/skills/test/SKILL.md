---
name: test
description: Run AdminHelper's real test suites — the quick local one, and the heavy tier on ephemeral Proxmox VMs (docker/GUI/multi-host) including the weekly run heavy.sh. Use for integration/e2e/heavy tests, verifying on real Linux, reading the last weekly report, or before a release.
---

# Testing AdminHelper

The fast unit/lint suites run anywhere (and in GitHub CI). The **heavy tier** — real
docker-compose stack, mTLS enrollment, Redis SSE fan-out, agent monitoring, apt/rpm repo
build, the upgrade path from the last release, and multi-host scenarios (cross-distro rpm,
3-host FRP tunnel, monitoring closed-loop, the real Tauri desktop GUI) — needs real Linux
with Docker + a display, which the sandboxed dev box lacks. `scripts/vm/vm.py` clones
ephemeral Proxmox VMs, rsyncs the tree, runs, and destroys them. The token lives in
`~/.config/adminhelper/pve.env` (0600, R-0229), the provider env in the gitignored
`.claude/settings.local.json` (nothing infra-bearing in the public `settings.json`); confirm
with `python3 scripts/vm/vm.py doctor`. Driving a VM by hand is the `/vm` skill; this one is
about the suites.

## The five verbs

| `/test …`  | What happens |
|---|---|
| `quick`    | run it here and now: `bash scripts/dev/verify.sh all --strict` (a digest on stdout, the whole output in the log it names) |
| `all`      | START `heavy.sh all` supervised (below), watch it to the report, quote the verdict |
| `capstone` | same for `heavy.sh capstone` |
| `weekly`   | same for `heavy.sh weekly` |
| `status`   | read the newest weekly report and quote its first line |

**The Sammellauf starts by itself at night (Kevin 2026-11-11):** `scripts/tests/nightly.sh` runs
from cron at 01:30, `heavy.sh all` and on Saturdays `weekly` with the capstone, in tmux
`ah-nightly`; it skips a night (reason in `.ah-out/nightly.log`) when the main checkout is not
clean on `main`, an `ah-*` tmux session runs, `main` does not fast-forward or `vm.py list` is
not clean. While `ah-nightly` runs, no session touches the main checkout (no ff-merge, no
branch switch). **By hand, `capstone`, `weekly` and `all` start only on Kevin's explicit ask —
and then the session runs them SUPERVISED, never fire-and-forget (Kevin, 2026-09-15).** Apart
from that cron line nothing here starts by itself (CLAUDE.md §2). But once Kevin says
`/test weekly`, the tmux line is not handed back to him — the session does this:

1. Pre-flight, and stop on any red: no `ah-nightly` tmux session is running (`tmux has-session -t
   ah-nightly` fails — the nightly run holds the same lane and boxes); `python3 scripts/vm/vm.py list`
   shows nothing of another lane and nothing leaked on ours (a foreign box aborts the run with 74 in its first
   minute); no `Status: aktiv` build touching `scripts/tests/heavy.sh` or
   `scripts/tests/multibox.sh` (a running bash script must never be edited in the same
   checkout); the checkout is the tree that should be measured (`git status --short --branch`) — for the
   Sammellauf the clean main checkout pulled to `origin/main` (`git fetch origin`, `git merge --ff-only
   origin/main`), or it measures an old main.
2. Start it detached, so it survives the session:
   ```
   tmux new -d -s ah-<mode> 'bash scripts/tests/heavy.sh <mode>'
   ```
3. Watch it with a background waiter (a `tmux has-session` poll every 2–5 min, or the
   Monitor tool on `.ah-out/weekly/*/report.md`). Do not poll by hand, do not end the
   task early; other lanes may lease VMs meanwhile (`vm.py` checks the host's RAM before every
   clone). `all` takes about 1 h on its two boxes (not verified until the first run; ~1.5 h
   on one box before), `capstone` ~3 h, `weekly` both. If the session is compacted or
   resumed, re-attach the waiter first (`tmux has-session -t ah-<mode>`); the run itself is
   not affected.
4. When it ends: quote the report's FIRST line verbatim (the verdict), the summary lines
   (`[rest] run.sh[all]`, `[gui] run.sh[all]`, `multibox`), and the classification rows; then `vm.py list`
   (must be empty — a leak is a finding, not a footnote; a GUI box kept after a red part `gui`
   is no leak, see below). `heavy.sh` has already written
   `history.csv` and `seen.md` and committed them in `tasks/private/`; a REG/REL row went in
   through `roadmap.py add`, which commits it itself (a refused row — an open
   duplicate — is in the report's notes). Nothing is left to commit; the session pushes the
   private repo (`git -C tasks/private push`, CLAUDE.md §11).
5. Report to Kevin with the next action: rerun (infra), fix (reg), or nothing (pass). A
   rerun is again Kevin's word, never automatic.

Abort only on Kevin's word: `tmux kill-session -t ah-<mode>`, then `bash scripts/vm/reap.sh`
and `vm.py list`. An aborted run leaves an empty `report.md` — `status` skips it.

**Name these two before ending the turn** — both cost a whole run otherwise:
`vm.py list` must be clean (a foreign box aborts the run with 74 in its first
minute, long after the terminal is closed), and `capstone`/`weekly` have never
run against the enforced gateway `--capstone` now sets — the desktop stage
enrolls a device identity first (T7a), but only a real run proves it.

## `status` — what the last weekly run said

Newest report first; its FIRST line is the verdict and is quoted verbatim, never
paraphrased. Glob on `report.md`, not on the directory: heavy.sh creates the run
directory before it starts and writes the report at the end, so while a run is
going — and after a hard abort — the newest DIRECTORY holds no verdict, and
taking it would hide the last real one:

```
ls -1d .ah-out/weekly/*/report.md | sort -r             # newest first
head -1 <the first one whose first line is not empty>   # PASS | FAIL | UNVERIFIED (<reason>)
```

The first report with a VERDICT wins, not the newest file: an aborted run leaves an
empty `report.md`, and taking it would hide the last real one. `session-status.sh`
does exactly this for line 4 of `AH-STATUS`.

The same line is on the `AH-STATUS` block's fourth line at session start.

## The weekly run — `scripts/tests/heavy.sh`

```
bash scripts/tests/heavy.sh all|capstone|weekly [--base <sha>] [--no-second-vm] [--notify]
```

- `all` = `run.sh all --strict` on two boxes at once: part `rest` (`--part rest --exclude
  server-pytest`: the CI runs the server suite on every `main` commit, the report notes it) on
  the warm box of slot `desktop`, part `gui` (`--part gui`, the desktop GUI E2E) on a second box
  of the lane (`warm.sh gui`, `iter.sh --slot gui`). PASS only with both parts green; a part that
  did not run or brought no evidence makes it UNVERIFIED (the reason names the part, and a
  red other part as `FAIL in part …`). One layer row `all|-|…|<wall>|<box-rest>+<box-gui>|rest
  <s> s, gui <s> s`; each part has `all-<part>.log` and its pull directory `<part>/`.
  After the run the GUI box goes (`reap.sh --role gui`) if part `gui` is green (a flaky step
  is not red); a red or infra part `gui` leaves it up for inspection until its ttl runs out,
  and the report's notes name `python3 scripts/vm/vm.py ssh <vmid>` — unless it already went
  before a second VM or the capstone, which need its room.
  `capstone` = `multibox.sh --capstone --strict`;
  `weekly` = both, serially. The capstone is skipped only when the `all` layer ended
  UNVERIFIED (seven VMs must not burn into a broken environment) — a plain FAIL does not
  stop it.
- It is a **wrapper**: every VM operation goes through warm.sh / iter.sh / multibox.sh, which
  is what let stage 2b swap the VM tool underneath while the summary lines stayed.
- Pre-flight: `vm.py doctor --roles <what this mode will clone>`, and `vm.py list --json` must
  show no box of another lane and nothing leaked on ours — a foreign box means the capacity is
  not there, and the run stops before burning any.
- Results: `.ah-out/weekly/<jjjj-mm-tt-hhmm>/report.md` plus the pulled artifacts. The
  report's first line is the verdict, then the wrappers' summary lines **verbatim**, then the
  step table, `Kevin sichtet`, `Notizen`, the audit.yml verdict and the VM list. Facts, never
  a judgement.
- History: `tasks/private/history.csv` (one row per step per run plus a layer row), committed
  in the private repo — never pushed.
- `--notify` posts the verdict line + report path to `AH_NOTIFY_URL` (from `.devenv.sh`).
  Default off.
- Exit: **0 = PASS · 1 = FAIL · 74 = UNVERIFIED** (infrastructure — the run could not happen,
  so nothing about the code was learned) · `2` = usage.

### How a red step is classified

| Verdict | How it is reached | What it means |
|---|---|---|
| `infra` | the box could not be had, or the step could not RUN: no warm box, a failed server lease, `vm.py: capacity/privilege`, on the one-box layer also `vm.py: no ip/no ssh/timeout/sync failed/clone … failed`, `strict-failed: no step ran`, `strict-failed: … (SKIP)`, wrapper exit 74, on the one-box layer a full disk (`no space left on device` from `OCI runtime … failed` / `Error response from daemon`, outside the steps' `###` blocks or in two steps or more) | never a regression, report reads UNVERIFIED |
| `flaky` | green within 3 retries on the same box (`AH_NO_SYNC=1`) | quarantined in `tasks/private/seen.md`, does not fail the run |
| `unbestaetigt` | 3× red, but green on a fresh second VM — or no PASS commit to compare against, or `--no-second-vm`, or a red base on a box built from HEAD's changed `scripts/vm/bootstrap_linux.sh` | Kevin looks; never a REG |
| `extern` | red on the second VM AND on the last PASS commit (same bootstrap); a later candidate whose first retry log has the same Node network code (`UND_ERR_*`, `ERR_SOCKET_*`/`ERR_TLS_*`/`ERR_SSL_*`/`ERR_HTTP_*`/`ERR_HTTP2_*`; not a generic `ERR_*`) takes that verdict without a second VM | environment/dependency, not the change |
| `reg` | red on the second VM, green on the last PASS commit | roadmap row (class REG, `neu`) + `tasks/reg-<datum>-<schritt>.md` |
| `fail` | red all three times, but failing DIFFERENTLY each time | reproducibly broken without the stable signature a regression claim needs — no second VM |
| `fund` | a red `schemathesis` step, at once: no retry, no second VM, no counter-check (a fuzz find does not repeat on demand) | the run is red; a BUG row, or a neutral SEC row for auth, enrollment, tokens or a risk path (`/feature-build` §5); no quarantine, no REG |

The second VM is a **worktree** `.ah-worktrees/w2` with its own lane (`AH_LANE=w2`);
heavy.sh reaps that lane and removes the worktree itself. Kevin's own warm box (lane `main`)
is never touched. `--no-second-vm` skips the check and leaves the
candidate unconfirmed; `--base <sha>` overrides the comparison commit.

### Rhythm

Every night at 01:30 `all`, on Saturdays `weekly` with the capstone (`nightly.sh`, cron). The
first runs are noisy (the desktop chain flakes) — that is what the quarantine is for; `R reruns` in
the run.sh summary stays 0 on purpose so the quarantine calibrates against un-retried suites.

## Fast loop — warm once → iterate → reap (the default; do NOT stop after each run)

A hydrated box is expensive to build (~18 min bootstrap + ~20 min Tauri build) but cheap to
keep. Reuse it: `scripts/vm/rsync-exclude.txt` keeps `target/`/`node_modules/`/`.venv/` out of
the `--delete` sync, so on a REUSED box those build trees survive → cargo/npm rebuild
incrementally (minutes, not ~40). Validated: iter #1 ~12 min (cold) → #2 ~3.5 min (3.4×).

1. **Warm once** (idempotent — reuses `.vm/warm.env` if the VM is still running):
   `bash scripts/vm/warm.sh <desktop|gui|server|pond>`
   - `desktop` = full box (docker+go+node+rust+tauri) — the general workhorse for `run.sh`.
   - `gui`     = a second full box of the same lane, a slot of its own, for the GUI part of
     the weekly run (`heavy.sh all`); your own loop stays on `desktop`.
   - `server`  = server box with the stack UP + admin/monitor creds stashed.
   - `pond`    = server (stack up) + desktop, for the distributed desktop loop.
2. **Iterate** after each change:
   - `bash scripts/vm/iter.sh <lint|unit|quick|integration|e2e|all>` — run.sh on the warm box.
   - `bash scripts/vm/iter.sh --desktop [spec…]` — GUI on the warm desktop box vs the warm server.
   Under the hood: `vm.py run <vmid> --sync --timeout <3000|6000> --out .ah-out --extend 8h
   -- 'AH_ALLOW_REAL=1 AH_CAPTURE=1 bash scripts/tests/run.sh <layer>'`.
   `AH_NO_SYNC=1` re-runs the already-synced tree (flaky retry, no rsync).
3. **Reap** at branch-switch / EOD: `bash scripts/vm/reap.sh` (destroys THIS lane's warm VMs,
   sweeps what expired on it and clears warm.env; other lanes' boxes stay). Warm boxes also
   carry a ttl (`AH_WARM_TTL`, default 8h) that `iter.sh` extends on every run — a forgotten
   one dies at the next `vm.py` call after it runs out.

## Auto-debug on failure (no re-run needed)

`iter.sh` (and `run.sh` with `AH_CAPTURE=1`) leave, on ANY failure:
- `.ah-out/last.out.log` — the box's full output, untruncated (read first).
- `.ah-out/screenshots/*.png` + `.html` — the GUI at failure (wdio `afterTest` hook).
- `.ah-out/logs/*` — docker container logs, agent journal, tool versions (box_debug.sh).
- the box stays up: `python3 scripts/vm/vm.py ssh <vmid>` to reproduce interactively.

## Manual primitives (what the loop wraps)

`vm.py clone --profile <linux-full|linux-server> --role <r> --ttl 8h` → `vm.py wait <vmid>` →
`vm.py run <vmid> --sync -- 'AH_BOOTSTRAP_PROFILE=<full|server|agent> bash scripts/vm/bootstrap_linux.sh'` →
`vm.py run <vmid> -- 'AH_ALLOW_REAL=1 bash scripts/tests/run.sh <layer>'` → `vm.py destroy <vmid>`.
The full verb list, the exit codes and the rules are in the `/vm` skill.
`run.sh [lint|unit|quick|integration|e2e|all] [--strict] [--only <keys…>] [--step <name>] [--part gui|rest] [--exclude <ids…>]`
(the `all` layer includes `upgrade_path_test.sh` — last published release → this checkout —
and the eight `desktop_e2e_*.sh` GUI suites, `desktop_e2e_misc.sh` among them). **Box rule:**
with `AH_REQUIRED` unset, `run.sh` makes every step of a heavy layer required — a self-SKIP
on the box is a strict failure. `iter.sh` forwards a SET `AH_REQUIRED` verbatim, so a
direct `iter.sh all --strict` from a shell that sourced `.devenv.sh` carries the dev
box's heavy-free set to the box; `heavy.sh` unsets it first (`AH_REQUIRED_BOX` names a box
set explicitly) and is the safe entry point for the heavy tier.
prints `N passed, M failed, K skipped, J test-skips, R reruns` and exits non-zero on fail;
under `--strict` a skipped required step is a failure, and so is a run in which nothing ran.
integration/e2e/all need `AH_ALLOW_REAL=1`. Bootstrap profiles:
`server`/`agent` skip Rust/Tauri (~18 min faster); `full` (desktop + single-box) keeps it.

## Multi-host scenarios — `multibox.sh` (composable flags)

`bash scripts/tests/multibox.sh [flags]` clones a server box + role boxes under one scenario
tag, prints one `N ok, M failed, K skipped` summary, and destroys the whole scenario on exit
(`--keep` to inspect). It runs `vm.py doctor` over all planned roles BEFORE the first clone,
so a scenario the hypervisor cannot carry costs nothing:
- `--strict`    a guard that could not run fails the run instead of passing as a note.
                The conditional guards report through `skipped()` (debian:9, agent-repo/CA-flip
                without `REPO_FP`, `--enforce`, the SSH session through the tunnel reload, the
                Docker stage without a provisioned agent box or without its Docker Host check,
                desktop lease or too few enrollment tokens, moncheck lease, monitoring hop), so
                `0 failed, 0 skipped` means "every REQUESTED check ran". A failed lease of the
                rpm, tunnel or visitor box, or of the agent box without `--docker`, still drops
                its follow-up checks without a SKIP — there the accompanying FAIL is the evidence.
- `--agents N`  N agent-boxes: real `.deb` install + provision over the hop (cross-host mTLS).
- `--rpm`       + a cross-distro rpm agent in a `rockylinux:8` container (box_agentbox_rpm.sh).
- `--tunnel`    + frps + an agent frpc STCP server + a visitor: full 3-host FRP tunnel data path.
- `--docker`    + real Docker on the agent box and the Docker Host template on its host: a running
                container → ok, `exit 1` → critical, the stopped daemon → warning. No box of its own.
- `--desktop`   + the real Tauri GUI headless vs the remote server (login/CRUD/monitoring).
                `AH_DESKTOP_VM=<vmid>` reuses a warm desktop box (skips ~30 min re-bootstrap+build).
- `--moncheck`  + a mailhog sink box: pull ping-checks + a closed-loop email alert over the hop.
- `--enforce`   `MTLS_ENFORCE=true`: cert-based admin seed (enroll on :8444) + assert certless :443 → 400.
- `--capstone`  = `--agents 1 --rpm --tunnel --docker --desktop --moncheck --enforce`
                (everything, one run — 7 boxes; `--docker` adds none). `--enforce` is included
                since stage 3: without it the MTLS_ENFORCE guard never ran in a release
                capstone. `--docker` since R-0419: a Docker stage that could not run is a SKIP,
                a missing state a FAIL, so a strict capstone without its Docker result is red.
                `heavy.sh capstone` runs exactly this, with `--strict`. **Partial runs — anything short of the
                capstone flag set — run WITHOUT `--strict`:** a missing `--enforce` reports
                SKIP, and a SKIP fails a strict run, so `--agents 1 --desktop --strict` is
                red before it tests anything. **T7a:** because the enforced gateway demands
                a client cert on :443, the desktop stage enrolls a device identity over the
                certless :8444 plane before EACH spec (one one-time token per spec, minted
                just before the stage). Implemented, but only a real capstone proves it.
Roles: `box_serverbox` / `box_agentbox` / `box_agentbox_rpm` / `box_tunnelbox` /
`box_visitorbox` / `box_desktopbox` / `box_moncheckbox`. serverbox modes
(tunnel/moncheck/enforce) are independent + compose.

## Bake a template (provisions — run deliberately)

`bash scripts/vm/bake.sh <linux-full|linux-server>` clones the base image, bootstraps it, warms
the caches, cleans it and converts it to a Proxmox template, so cold starts skip the ~18 min
bootstrap. Provisions a VM and runs ~45 min → run deliberately; inside the pool nothing
prompts for it (D17), so the restraint is yours.

## Pitfalls (learned the hard way — keep them true)

- **Proxmox template = DHCP + cloud-init + a cloud-init user + qemu-guest-agent** (templates
  are resolved by TAG, see `scripts/vm/profiles.json`). Static IP → clones collide; no
  cloud-init → the key never lands; no guest agent → `vm.py wait` never learns the address.
  `vm.py doctor` checks the templates and the config, not the guest. RHEL-family containers
  need a v8 base (v9 wants x86-64-v2 the default vCPU lacks).
- **Clones are submitted SEQUENTIALLY** — a linked clone takes ~2 s, so the gain from
  parallelism is small and unmeasured on the thin pool. Boxes reach each other over the shared
  bridge; peer addresses come from `vm.py wait`, which asks the hypervisor's guest agent.
- **Bring up ONLY `gateway server ca-issuer monitoring`** — `scheduler` pulls the not-yet-
  published `ghcr.io/admincave/*` tag → `unauthorized`; first-party images build from checkout
  as `adminhelper-test/*`. frps is built locally too (`adminhelper-test/frps` from `apps/frps`,
  `docker-compose.test.yml`) and is brought up by `--tunnel`.
- **`DOMAIN=<server-IP>` before the first `up`** (ca-issuer mints the gateway/frps leaf IP-SAN
  once; changing later needs `down -v`).
- **Desktop GUI blank screen = `LANG=C`** → the webview feeds "C" to `Intl.NumberFormat` →
  `RangeError` → the Svelte app never mounts (empty `#app`). bootstrap `locale-gen en_US.UTF-8`;
  desktopbox exports `LANG=en_US.UTF-8`. (Diagnose the mount error via a `window.__errs` catcher —
  WebKitWebDriver exposes no console/`getLogs`.)
- **rpm cross-distro:** RHEL 9 needs x86-64-v2 (Proxmox kvm64 lacks it → use `rockylinux:8`);
  RPM `Version` forbids `-` (use `0.0.0`, not `0.0.0-test`); the agent must be **static**
  (`CGO_ENABLED=0`, in the Makefile) to run on RHEL 8's older glibc.
- **Monitoring SSRF guard blocks private IPs** for HTTP-checks + alert webhooks only; `ping`/`tcp`
  deliberately allow private targets (v0.44.0 — monitoring internal hosts is the point). The closed
  loop therefore uses ping (ICMP) + SMTP (`smtp_host` in the alert `channel_config`). The sink is
  **mailpit with STARTTLS** and an IP-SAN cert whose PEM is injected into the monitoring container's
  trust store: the alerter mandates STARTTLS on every non-465 port and verifies cert+hostname (3.24),
  so a plaintext catcher (mailhog) can never receive an alert. The monitoring
  internal API (`/checks`, `/alerts`) is reachable only inside the compose net (`docker compose
  exec monitoring`, auth `X-Internal-Key: $MONITOR_API_KEY`); trigger a check with `POST /checks/{id}/run`.
- **enforce: agents bootstrap via the certless :8444 plane** (`/provision/activate` + `/enroll`,
  token-gated); the cert-gated data plane (:443) stays hard. Agent `.deb`/`.rpm` land at the repo
  ROOT (not `dist/`); `build-*.sh` need `frpc` staged at root + `apps/agent/bin/adminhelper-agent`.
- **Release: bump `Cargo.lock` with the version** (else `cargo check/build --locked` in CI goes red).

## Rules

- **Warm boxes persist across iterations — do NOT destroy after each run.** They carry a ttl
  that `iter.sh` extends; sweep with `scripts/vm/reap.sh`. Destroying after one run is only for
  a genuine one-off. A box that fails sync sanity is not a debug target — destroy it + re-warm.
- **After ANY workflow / batch of agents, run `python3 scripts/vm/vm.py list`** — it exits 74
  when this lane holds a VM nothing claims, which is exactly the leak read-only agents have
  produced before. Never leave a VM running. `heavy.sh` reads the same listing BEFORE it starts
  (a foreign box aborts with 74) and prints it into the report afterwards — a leaked VM is a
  finding, not a detail.
- **Never claim green unless it actually passed** — report the `run.sh` / multibox summary line
  verbatim; SKIP = "not verified", not "ok". For a weekly run, quote the report's first line;
  `UNVERIFIED` is never reported as a pass and never as a regression.
- Pre-approved (auto, D17): every `vm.py` verb, every `scripts/vm/*.sh` wrapper, `multibox.sh`
  and `heavy.sh`. Inside the pool, cloning, baking and destroying need no prompt (CLAUDE.md §5,
  2026-09-08) — what prompts is what reaches outside it: push, PR, merge, publish, deleting a
  template. The one exception in `permissions.ask` is `bootstrap_linux.sh`: it is the only
  script here that rebuilds the machine it runs ON (apt, docker, toolchains), made for a fresh box.
- Starting a long run is a question of INITIATIVE, not of permissions: `all`/`capstone`/`weekly`
  begin on Kevin's word only, and no allowlist entry changes that.
