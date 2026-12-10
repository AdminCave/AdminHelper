// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"context"
	"errors"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/spf13/cobra"

	"adminhelper-agent/internal/config"
	"adminhelper-agent/internal/enroll"
	"adminhelper-agent/internal/frpc"
	"adminhelper-agent/internal/httpclient"
	"adminhelper-agent/internal/logging"
	"adminhelper-agent/internal/monitor/push"
)

const defaultInterval = 5 * time.Minute

// stopWait bounds how long a stop waits for the cycle in flight once its ctx has
// ended: every blocking call of a cycle ends with the ctx, and a cycle that still
// does not come back must not hold the stop any longer.
var stopWait = 10 * time.Second

// cycle is the work of one tick of runLoop and the Windows service; a seam for
// the tests. It reports every failed phase, transient ones too: that is what the Windows
// health gate judges (healthyAfterFirstCycle); serve itself only logs and carries on.
var cycle = func(ctx context.Context) error {
	failed, _ := runCycle(ctx)
	return failed
}

var logger = logging.For("agent")

// The budget of one run. The sum of the phases' own caps (renewal, every systemctl
// call of the sync, every tool of the report) exceeds 500 s, while systemd ends a
// oneshot run after TimeoutStartSec=270 (systemd/adminhelper-agent.service): without a
// budget a hanging renewal or sync costs the report. 240 s keeps 30 s below the unit;
// renewal and sync get at most 60 s each, the push keeps its reserve (push.Push).
var (
	runBudget   = 240 * time.Second
	renewBudget = 60 * time.Second
	syncBudget  = 60 * time.Second
)

// signalContext ends on SIGINT or SIGTERM; a seam for the tests, which cannot send
// a signal on every platform.
var signalContext = func() (context.Context, context.CancelFunc) {
	return signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
}

// The phases of runOnce; seams for the tests.
var (
	renewPhase = maybeRenewIdentity
	syncPhase  = frpc.Sync
	pushPhase  = push.Push
)

func runCmd() *cobra.Command {
	var once bool

	cmd := &cobra.Command{
		Use:   "run",
		Short: "Run the FRPC sync and the monitor push",
		Long:  "Without --once: runs continuously (every 5 minutes). With --once: a single run (for systemd timers).",
		RunE: func(cmd *cobra.Command, args []string) error {
			if once {
				ctx, stop := signalContext()
				defer stop()
				// As in runLoop: a second signal ends the process, even in a phase
				// that ignores its ctx.
				context.AfterFunc(ctx, stop)
				return runOnce(ctx)
			}
			// On Windows, run under the SCM when started as a service (reports
			// SERVICE_RUNNING; otherwise sc start times out with error 1053).
			// Interactive runs and all other platforms fall through to runLoop.
			if handled, err := runService(); handled {
				return err
			}
			return runLoop()
		},
	}
	cmd.Flags().BoolVar(&once, "once", false, "a single run (for systemd timers / Task Scheduler)")
	return cmd
}

func runLoop() error {
	logger.Infof("Starting continuous operation (interval: %s)", defaultInterval)

	// SIGINT/SIGTERM end ctx at once, and with it the cycle in flight.
	ctx, stop := signalContext()
	defer stop()
	// stop() at once restores the default handling, so a second Ctrl-C ends the
	// process instead of waiting for the cycle. wait is read here: the callback
	// runs on a goroutine nobody joins.
	wait := stopWait
	context.AfterFunc(ctx, func() {
		stop()
		logger.Infof("%v, stopping (waiting at most %s for a running cycle)", context.Cause(ctx), wait)
	})

	serve(ctx, defaultInterval, func(ctx context.Context) { _ = cycle(ctx) })
	return nil
}

// serve runs cycle at once and then on every tick of interval, each run on its
// own goroutine so serve sees the end of ctx while a cycle runs. A tick that
// comes while a cycle still runs is dropped: cycles never overlap. Once ctx has
// ended, serve waits for the running cycle at most stopWait and returns.
func serve(ctx context.Context, interval time.Duration, cycle func(context.Context)) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()

	busy := false
	// Buffered: a cycle that outlives stopWait can still finish after serve is gone.
	done := make(chan struct{}, 1)
	start := func() {
		if busy || ctx.Err() != nil {
			return
		}
		busy = true
		go func() {
			cycle(ctx)
			done <- struct{}{}
		}()
	}

	start()
	for {
		select {
		case <-done:
			busy = false
		case <-ticker.C:
			start()
		case <-ctx.Done():
			if busy {
				select {
				case <-done:
				case <-time.After(stopWait):
				}
			}
			return
		}
	}
}

// runOnce performs one sync+push cycle. It always attempts both (a broken sync must
// not skip the monitor push) and logs every error, but RETURNS an error only for a
// permanent failure (rotated/revoked key, deleted server) so a oneshot run exits
// non-zero and systemd's OnFailure fires. Transient failures (5xx, network) are
// logged and swallowed — the next run retries (4.80/4.81). The long-running loop
// discards the return and keeps ticking.
// runOnce is one run of `run --once`. Its error, and with it the exit code the timer sees, is
// only a permanent failure: a transient one is logged and the next run tries again.
func runOnce(parent context.Context) error {
	_, permanent := runCycle(parent)
	return permanent
}

// runCycle runs renewal, sync and push. failed joins the errors of sync and push, permanent is
// the first of them that no retry can fix (httpclient.ErrPermanent).
func runCycle(parent context.Context) (failed, permanent error) {
	ctx, cancel := context.WithTimeout(parent, runBudget)
	defer cancel()

	// The agent runs as a oneshot (systemd timer / scheduled task), so renewal
	// is a check-at-each-run rather than a background timer: if the enrolled cert
	// is past ~50 % of its lifetime, renew it before the pushes.
	renewCtx, endRenew := context.WithTimeout(ctx, renewBudget)
	renewPhase(renewCtx)
	logPhaseBudget(renewCtx, ctx, "renewal", renewBudget)
	endRenew()

	syncCtx, endSync := context.WithTimeout(ctx, syncBudget)
	syncErr := syncPhase(syncCtx)
	logPhaseBudget(syncCtx, ctx, "FRP sync", syncBudget)
	endSync()
	if syncErr != nil {
		logger.Errorf("FRPC-Sync Fehler: %v", syncErr)
		if errors.Is(syncErr, httpclient.ErrPermanent) {
			permanent = syncErr
		}
	}
	pushErr := pushPhase(ctx)
	if pushErr != nil {
		logger.Errorf("Monitor-Push Fehler: %v", pushErr)
		if permanent == nil && errors.Is(pushErr, httpclient.ErrPermanent) {
			permanent = pushErr
		}
	}
	return errors.Join(syncErr, pushErr), permanent
}

// logPhaseBudget names a phase that ran into its own budget; an end of the run itself
// (signal, service stop, run budget) is no phase's doing.
func logPhaseBudget(phase, run context.Context, name string, budget time.Duration) {
	if run.Err() == nil && errors.Is(phase.Err(), context.DeadlineExceeded) {
		logger.Warnf("%s ended at its budget of %s", name, budget)
	}
}

// maybeRenewIdentity renews the enrolled mTLS cert when due. Best-effort: a
// transient issuer outage must not abort the cycle — the current cert is still
// valid for the remaining lifetime.
func maybeRenewIdentity(ctx context.Context) {
	dir := config.AgentPkiDir()
	if !enroll.Provisioned(dir) {
		return
	}
	base, err := config.ServerBaseURL()
	if err != nil {
		return // no server URL configured yet; nothing to renew against
	}
	renewal, err := maybeRenew(ctx, dir, base, 30*time.Second)
	if err != nil {
		logger.Warnf("Cert-Renew Fehler: %v", err)
		return
	}
	if renewal != enroll.NoRenewal {
		logger.Infof("mTLS client certificate renewed: %s", renewal)
	}
}

// maybeRenew is the renewal maybeRenewIdentity runs; a seam for the tests.
var maybeRenew = enroll.MaybeRenew
