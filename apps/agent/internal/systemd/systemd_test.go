// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux

package systemd

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// fakeSystemctl puts a systemctl that runs script on the PATH, and nothing else there: no test
// reaches the host's systemd. script calls other programs by absolute path.
func fakeSystemctl(t *testing.T, script string) {
	t.Helper()
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "systemctl"), []byte("#!/bin/sh\n"+script+"\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir)
}

// R-0705: a failed call says what systemctl said (here the masked unit of the documented frpc
// stop), and its exit status stays readable for is-active.
func TestRunCarriesTheSystemctlMessage(t *testing.T) {
	fakeSystemctl(t, `echo "Failed to restart frpc.service: Unit frpc.service is masked." >&2; exit 1`)

	err := Run(context.Background(), 30*time.Second, "restart", "frpc.service")
	if err == nil || !strings.Contains(err.Error(), "Unit frpc.service is masked.") {
		t.Fatalf("Run = %v, want the message of systemctl in the error", err)
	}
	var exitErr *exec.ExitError
	if !errors.As(err, &exitErr) || exitErr.ExitCode() != 1 {
		t.Errorf("Run = %v, want an *exec.ExitError with exit status 1", err)
	}
}

// A systemctl that failed without a word stays the bare exit status; a long message is cut to one
// log line.
func TestRunMessageShape(t *testing.T) {
	fakeSystemctl(t, "exit 3")
	if err := Run(context.Background(), 30*time.Second, "is-active", "--quiet", "frpc.service"); err == nil || err.Error() != "exit status 3" {
		t.Errorf("Run without stderr = %v, want exit status 3", err)
	}

	fakeSystemctl(t, `i=0; while [ $i -lt 100 ]; do printf 'line %s\n' $i >&2; i=$((i+1)); done; exit 1`)
	err := Run(context.Background(), 30*time.Second, "daemon-reload")
	if err == nil || strings.Contains(err.Error(), "\n") || len([]rune(err.Error())) > maxMessage+len("exit status 1: …") {
		t.Errorf("Run with a long stderr = %q, want one line of at most %d runes of systemctl text", err, maxMessage)
	}
}

// A call that succeeds is nil, also when systemctl wrote to stderr (a warning).
func TestRunSucceeds(t *testing.T) {
	fakeSystemctl(t, `echo "Created symlink." >&2; exit 0`)
	if err := Run(context.Background(), 30*time.Second, "enable", "--now", "frpc.service"); err != nil {
		t.Errorf("Run = %v, want nil", err)
	}
}

// A systemctl that does not answer costs the cap and ends with context.DeadlineExceeded, not with
// the "signal: killed" of the kill.
func TestRunTimesOut(t *testing.T) {
	fakeSystemctl(t, "exec /bin/sleep 30")
	start := time.Now()
	err := Run(context.Background(), 200*time.Millisecond, "daemon-reload")
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Errorf("Run = %v, want context.DeadlineExceeded", err)
	}
	if d := time.Since(start); d > 3*time.Second {
		t.Errorf("Run took %s, want about the timeout", d)
	}
}
