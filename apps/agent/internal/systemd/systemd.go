// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux

// Package systemd runs the agent's systemctl calls that change a unit (the FRP sync and the service
// setup): one path, so every call has a timeout and a failed one says what systemctl said.
package systemd

import (
	"context"
	"errors"
	"fmt"
	"os/exec"
	"strings"
	"time"

	"adminhelper-agent/internal/execx"
)

// maxMessage caps the systemctl text kept in an error: one line of a log, not a dump.
const maxMessage = 300

// Run runs `systemctl args...` under timeout and ctx. A call that one of them ended returns the
// context's error, as execx.Run. A failed call returns the *exec.ExitError (errors.As finds it, for
// the exit status of is-active) with what systemctl wrote to stderr after it: without it a masked or
// missing unit was only "exit status 1".
func Run(ctx context.Context, timeout time.Duration, args ...string) error {
	_, err := execx.Run(ctx, timeout, "systemctl", args...)
	var exitErr *exec.ExitError
	if !errors.As(err, &exitErr) {
		return err
	}
	msg := strings.Join(strings.Fields(string(exitErr.Stderr)), " ")
	if msg == "" {
		return err
	}
	if r := []rune(msg); len(r) > maxMessage {
		msg = string(r[:maxMessage]) + "…"
	}
	return fmt.Errorf("%w: %s", err, msg)
}
