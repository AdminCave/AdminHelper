// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"bytes"
	"errors"
	"log"
	"log/slog"
	"strings"
	"testing"

	"github.com/spf13/cobra"
)

// execRoot runs the CLI with args, a subcommand "fail" whose work fails added, and returns the
// output of cobra itself and the error.
func execRoot(t *testing.T, args ...string) (string, error) {
	t.Helper()
	t.Setenv("ADMINHELPER_LOG_DIR", t.TempDir())
	// The pre-run hook points slog at a log file in that directory; registered after TempDir,
	// this cleanup runs before the directory goes, and later tests log where they did before.
	// slog.SetDefault redirects the log package as well, which restoring slog does not undo.
	prev, prevOut, prevFlags := slog.Default(), log.Writer(), log.Flags()
	t.Cleanup(func() { slog.SetDefault(prev); log.SetOutput(prevOut); log.SetFlags(prevFlags) })
	root := newRootCmd()
	root.AddCommand(&cobra.Command{
		Use:  "fail",
		Args: cobra.NoArgs,
		RunE: func(*cobra.Command, []string) error { return errors.New("the work failed") },
	})
	var out bytes.Buffer
	root.SetOut(&out)
	root.SetErr(&out)
	root.SetArgs(args)
	err := root.Execute()
	return out.String(), err
}

// R-2151: a failure of the work is one line from main, without the usage and without cobra's own
// "Error:" line.
func TestAFailedRunPrintsNoUsage(t *testing.T) {
	out, err := execRoot(t, "fail")
	if err == nil || err.Error() != "the work failed" {
		t.Fatalf("err = %v, want the work failed", err)
	}
	if out != "" {
		t.Fatalf("cobra wrote %q, want nothing: main prints the error once", out)
	}
}

// A wrong flag or argument still shows the usage, so the user sees how to call it.
func TestAWrongCallShowsTheUsage(t *testing.T) {
	// cobra checks required flags and flag groups only after the pre-run hook.
	ids := []string{"--server-id", "s", "--url", "https://192.0.2.1"}
	for _, args := range [][]string{
		{"fail", "--no-such-flag"},
		{"fail", "extra"},
		{"provision"},
		append([]string{"provision"}, ids...),
		append(append([]string{"provision"}, ids...), "--token", "t", "--token-stdin"),
	} {
		out, err := execRoot(t, args...)
		if err == nil {
			t.Fatalf("%v: no error", args)
		}
		if !strings.Contains(out, "Usage:") {
			t.Fatalf("%v: output %q, want the usage", args, out)
		}
		if strings.Contains(out, "Error:") {
			t.Fatalf("%v: output %q, want no Error line: main prints the error once", args, out)
		}
	}
}
