// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package execx

import (
	"os/exec"
	"sync/atomic"
	"unsafe"

	"golang.org/x/sys/windows"
)

// tree is the job object a command runs in: Windows has no process group the kill of a context could
// reach, so without it the timeout ended the command only and a child it started (powershell running
// a tool) ran on. The job kills what is left in it when its handle closes (KILL_ON_JOB_CLOSE).
type tree struct {
	job      windows.Handle
	assigned atomic.Bool
}

// ownTree prepares the job object of cmd, before cmd starts: the kill of its context ends the job, once
// started put the command in it. Without a job (its creation failed) the kill reaches the command only.
func ownTree(cmd *exec.Cmd) *tree {
	t := &tree{}
	job, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return t
	}
	info := windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION{
		BasicLimitInformation: windows.JOBOBJECT_BASIC_LIMIT_INFORMATION{
			LimitFlags: windows.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
		},
	}
	if _, err := windows.SetInformationJobObject(job, windows.JobObjectExtendedLimitInformation,
		uintptr(unsafe.Pointer(&info)), uint32(unsafe.Sizeof(info))); err != nil {
		_ = windows.CloseHandle(job)
		return t
	}
	t.job = job
	cmd.Cancel = func() error {
		if t.assigned.Load() {
			return windows.TerminateJobObject(t.job, 1)
		}
		return cmd.Process.Kill()
	}
	return t
}

// started puts the started command in the job. A child the command started before this call stays
// outside it: os/exec gives no way to start the command suspended and resume it after.
func (t *tree) started(cmd *exec.Cmd) {
	if t.job == 0 {
		return
	}
	h, err := windows.OpenProcess(windows.PROCESS_SET_QUOTA|windows.PROCESS_TERMINATE, false, uint32(cmd.Process.Pid))
	if err != nil {
		return
	}
	defer windows.CloseHandle(h)
	if windows.AssignProcessToJobObject(t.job, h) == nil {
		t.assigned.Store(true)
	}
}

// close closes the job: what of the command's tree still runs ends with it.
func (t *tree) close() {
	if t.job != 0 {
		_ = windows.CloseHandle(t.job)
	}
}
