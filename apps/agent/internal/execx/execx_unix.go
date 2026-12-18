// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux || freebsd

package execx

import (
	"os"
	"os/exec"
	"syscall"
)

// ownSession makes cmd start as uid and gid with groups, in a session of its own: a tool of another
// user keeps no controlling terminal of the agent's (an agent run by hand from a shell), and the
// session is a process group too, which the kill of its context reaches. Not with Setpgid: Go calls
// setpgid after setsid, which a session leader may not.
func ownSession(cmd *exec.Cmd, uid, gid uint32, groups []uint32) error {
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true,
		Credential: &syscall.Credential{Uid: uid, Gid: gid, Groups: groups}}
	cmd.Cancel = killGroup(cmd)
	return nil
}

// ownGroup puts the command in a process group of its own and makes the kill of its context reach the
// whole group: a tool that runs another (pm2, a node script) would else leave the one below running when
// only the first is killed.
func ownGroup(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Cancel = killGroup(cmd)
}

// killGroup is the kill of the process group whose leader is cmd.
func killGroup(cmd *exec.Cmd) func() error {
	return func() error {
		if err := syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL); err != nil {
			if err == syscall.ESRCH {
				return os.ErrProcessDone
			}
			return err
		}
		return nil
	}
}
