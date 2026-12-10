// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build !linux && !freebsd

package execx

import (
	"errors"
	"os/exec"
)

// ownSession refuses: the agent switches users only on Linux and FreeBSD.
func ownSession(*exec.Cmd, uint32, uint32, []uint32) error {
	return errors.New("running a command as another user is not supported on this platform")
}

// ownGroup is a no-op where the agent has no process groups to signal: the kill reaches the command only.
func ownGroup(*exec.Cmd) {}
