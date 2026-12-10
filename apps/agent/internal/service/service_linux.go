// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux

package service

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"adminhelper-agent/internal/execx"
	"adminhelper-agent/internal/systemd"
)

const serviceName = "adminhelper-agent"

// systemctlTimeout caps every systemctl call of the setup: a hung systemd or D-Bus would otherwise
// hold the setup command for good. A var only so tests can shorten it.
var systemctlTimeout = 30 * time.Second

// systemctl runs one systemctl call of the setup under systemctlTimeout (systemd.Run): a call the
// cap ended returns context.DeadlineExceeded, not the "signal: killed" of the kill, and a failed one
// carries the message of systemctl.
func systemctl(args ...string) error {
	return systemd.Run(context.Background(), systemctlTimeout, args...)
}

// EnableTimer enables and starts adminhelper-agent.timer. Only the setup calls it (provision,
// monitor init), never a run: beside a `run` without --once an enabled timer
// would run each cycle twice (R-0641).
func EnableTimer() error {
	if err := systemctl("enable", "--now", serviceName+".timer"); err != nil {
		return fmt.Errorf("systemctl enable --now %s.timer: %w", serviceName, err)
	}
	return nil
}

// Install refuses on Linux: the deb/rpm packages and scripts/agent-install.sh install the binary and
// the systemd units of apps/agent/systemd/ (the agent timer and frpc.service), and provision enables
// the timer. A second way that writes its own units would drift from them (R-0707).
func Install() error {
	return errors.New("service install is not available on Linux: install the agent with the deb/rpm package or scripts/agent-install.sh, then run provision")
}

// uninstallUnits are the units service uninstall switches off: the agent's timer and service, and
// the tunnel, which would otherwise keep the host reachable through a deregistered agent (R-2023).
var uninstallUnits = []string{serviceName + ".timer", serviceName + ".service", "frpc.service"}

// Uninstall stops and disables the agent's units and the tunnel. The unit files stay: they belong
// to the package, which removes them with itself. A unit that is not installed is not a failure;
// every other failed step is, so no success line covers a timer that keeps firing.
func Uninstall() error {
	var errs []error
	for _, unit := range uninstallUnits {
		if err := disableUnit(unit); err != nil {
			errs = append(errs, err)
		}
	}
	if err := systemctl("daemon-reload"); err != nil {
		errs = append(errs, fmt.Errorf("systemctl daemon-reload: %w", err))
	}
	if err := errors.Join(errs...); err != nil {
		return fmt.Errorf("service uninstall: %w", err)
	}
	fmt.Println("Service uninstalled.")
	return nil
}

// disableUnit stops and disables unit, unless systemd does not know it. --value with
// --property, not -P: -P needs systemd 246.
func disableUnit(unit string) error {
	out, err := execx.Run(context.Background(), systemctlTimeout, "systemctl", "show", "--property=LoadState", "--value", "--", unit)
	if err != nil {
		return fmt.Errorf("systemctl show %s: %w", unit, err)
	}
	if strings.TrimSpace(string(out)) == "not-found" {
		return nil
	}
	if err := systemctl("disable", "--now", unit); err != nil {
		return fmt.Errorf("systemctl disable --now %s: %w", unit, err)
	}
	return nil
}
