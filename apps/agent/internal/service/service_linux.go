// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux

package service

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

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

// Uninstall deregisters the AdminHelper agent service.
func Uninstall() error {
	// Best-effort teardown: a missing/already-stopped unit is fine, but a real
	// failure (e.g. no root -> disable fails, timer keeps firing) must be visible
	// rather than masked by the success line below.
	for _, args := range [][]string{
		{"stop", serviceName + ".timer"},
		{"disable", serviceName + ".timer"},
		{"stop", serviceName + ".service"},
		{"disable", serviceName + ".service"},
	} {
		if err := systemctl(args...); err != nil {
			fmt.Printf("WARNUNG: systemctl %s: %v\n", strings.Join(args, " "), err)
		}
	}

	unitDir := "/etc/systemd/system"
	for _, unit := range []string{serviceName + ".service", serviceName + ".timer"} {
		if err := os.Remove(filepath.Join(unitDir, unit)); err != nil && !os.IsNotExist(err) {
			fmt.Printf("WARNUNG: %s entfernen: %v\n", unit, err)
		}
	}

	if err := systemctl("daemon-reload"); err != nil {
		fmt.Printf("WARNUNG: systemctl daemon-reload: %v\n", err)
	}
	fmt.Println("Service deinstalliert.")
	return nil
}
