// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package execx

import (
	"context"
	"errors"
	"os"
	"strconv"
	"strings"
	"testing"
	"time"

	"golang.org/x/sys/windows"
)

func TestRunTimeoutEndsTheChildOfTheCommand(t *testing.T) {
	// The kill of the timeout reaches the whole tree through the job object, not the command only.
	t.Setenv(helperEnv, "spawn-hang")
	out, err := Run(context.Background(), 10*time.Second, os.Args[0], "-test.run=^TestHelperProcess$")
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("err = %v, want context.DeadlineExceeded", err)
	}
	pid, perr := strconv.Atoi(strings.TrimSpace(string(out)))
	if perr != nil {
		t.Fatalf("output %q holds no pid: %v", out, perr)
	}
	h, oerr := windows.OpenProcess(windows.SYNCHRONIZE|windows.PROCESS_TERMINATE, false, uint32(pid))
	if oerr != nil {
		return // the child is gone already
	}
	defer windows.CloseHandle(h)
	ev, werr := windows.WaitForSingleObject(h, 30000)
	if werr != nil || ev != windows.WAIT_OBJECT_0 {
		_ = windows.TerminateProcess(h, 1)
		t.Fatalf("the child %d still runs after the timeout ended its command (wait %d, %v)", pid, ev, werr)
	}
}
