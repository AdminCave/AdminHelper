// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux || freebsd

package execx

import (
	"context"
	"errors"
	"io"
	"os"
	"os/exec"
	"os/user"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

func TestRunCappedEndsTheGrandchildOfACommandItKills(t *testing.T) {
	for name, limit := range map[string]int{"its time limit": 1 << 10, "its output limit": 4} {
		t.Run(name, func(t *testing.T) {
			pidFile := filepath.Join(t.TempDir(), "pid")
			// The shell stands for runuser: the sleep below it is what the kill must reach too.
			script := `sleep 60 & echo $! > "$1"; echo 0123456789; wait`
			timeout := 2 * time.Second
			if limit == 4 {
				timeout = time.Minute
			}
			_, err := RunCapped(context.Background(), timeout, limit, "sh", "-c", script, "sh", pidFile)
			if !errors.Is(err, context.DeadlineExceeded) && !errors.Is(err, ErrOutputLimit) {
				t.Fatalf("err = %v, want the end of the command by a limit", err)
			}
			text, rerr := os.ReadFile(pidFile)
			if rerr != nil {
				t.Fatal(rerr)
			}
			pid, perr := strconv.Atoi(strings.TrimSpace(string(text)))
			if perr != nil {
				t.Fatal(perr)
			}
			t.Cleanup(func() { _ = syscall.Kill(pid, syscall.SIGKILL) })
			deadline := time.Now().Add(30 * time.Second)
			for syscall.Kill(pid, 0) == nil {
				if time.Now().After(deadline) {
					t.Fatalf("the grandchild %d still runs after RunCapped ended its command", pid)
				}
				time.Sleep(50 * time.Millisecond)
			}
		})
	}
}

func TestRunReaderStreamsAndEndsTheCommandWhenReadFails(t *testing.T) {
	ctx := context.Background()
	var got string
	err := RunReader(ctx, time.Minute, func(r io.Reader) error {
		b, err := io.ReadAll(r)
		got = string(b)
		return err
	}, "sh", "-c", "printf abc")
	if err != nil || got != "abc" {
		t.Fatalf("RunReader = %q, %v", got, err)
	}

	// A read that stops early ends a command that would write on: its error is the result, and the
	// command does not run on to its own end.
	stop := errors.New("enough")
	start := time.Now()
	err = RunReader(ctx, time.Minute, func(r io.Reader) error {
		_, _ = r.Read(make([]byte, 1))
		return stop
	}, "sh", "-c", "yes; sleep 60")
	if !errors.Is(err, stop) || time.Since(start) > 20*time.Second {
		t.Fatalf("err = %v after %v, want %v at once", err, time.Since(start), stop)
	}

	// A read that leaves the rest still sees the exit of the command.
	err = RunReader(ctx, time.Minute, func(io.Reader) error { return nil }, "sh", "-c", "echo x; exit 3")
	if exitErr := (*exec.ExitError)(nil); !errors.As(err, &exitErr) || exitErr.ExitCode() != 3 {
		t.Fatalf("err = %v, want exit 3", err)
	}

	// The deadline itself is under test, so it is short on purpose.
	err = RunReader(ctx, 200*time.Millisecond, func(r io.Reader) error {
		_, err := io.ReadAll(r)
		return err
	}, "sh", "-c", "sleep 60")
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("err = %v, want the timeout", err)
	}
}

func TestRunReaderEndsAtItsTimeoutWhileADetachedGrandchildHoldsStdout(t *testing.T) {
	// The grandchild leaves the process group (setsid), so the kill of the group misses it, and it
	// keeps the write end of stdout: only the timeout ends the read.
	if _, err := exec.LookPath("setsid"); err != nil {
		t.Skip("setsid is not installed")
	}
	pidFile := filepath.Join(t.TempDir(), "pid")
	start := time.Now()
	err := RunReader(context.Background(), 500*time.Millisecond, func(r io.Reader) error {
		_, err := io.ReadAll(r)
		return err
	}, "sh", "-c", `setsid sleep 60 & echo $! > "$1"; sleep 60`, "sh", pidFile)
	elapsed := time.Since(start)
	if text, rerr := os.ReadFile(pidFile); rerr == nil {
		if pid, perr := strconv.Atoi(strings.TrimSpace(string(text))); perr == nil {
			t.Cleanup(func() { _ = syscall.Kill(pid, syscall.SIGKILL) })
		}
	}
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Errorf("err = %v, want the timeout", err)
	}
	if elapsed > WaitDelay+10*time.Second {
		t.Errorf("RunReader returned after %s, the grandchild held the read past the timeout", elapsed)
	}
}

// RunReaderStderr keeps the head of stderr in the ExitError, a stderr past its limit cut, and none on
// success; RunReader keeps none.
func TestRunReaderStderrKeepsTheHeadOfStderr(t *testing.T) {
	ctx := context.Background()
	drain := func(r io.Reader) error { _, err := io.Copy(io.Discard, r); return err }
	err := RunReaderStderr(ctx, time.Minute, drain, 8, "sh", "-c", "echo out; printf 'Failed to seek to cursor' >&2; exit 1")
	var exitErr *exec.ExitError
	if !errors.As(err, &exitErr) || string(exitErr.Stderr) != "Failed t" {
		t.Fatalf("err = %v, stderr %q; want exit 1 with the first 8 bytes", err, exitErr)
	}

	err = RunReaderStderr(ctx, time.Minute, drain, 8, "sh", "-c", "head -c 1000000 /dev/zero >&2; exit 2")
	if !errors.As(err, &exitErr) || exitErr.ExitCode() != 2 || len(exitErr.Stderr) != 8 {
		t.Fatalf("err = %v, want exit 2 with 8 bytes of a large stderr", err)
	}

	if err := RunReaderStderr(ctx, time.Minute, drain, 8, "sh", "-c", "echo oops >&2"); err != nil {
		t.Fatalf("err = %v, want none", err)
	}

	err = RunReader(ctx, time.Minute, drain, "sh", "-c", "echo oops >&2; exit 1")
	if !errors.As(err, &exitErr) || len(exitErr.Stderr) != 0 {
		t.Fatalf("RunReader err = %v, want an exit without stderr", err)
	}
}

// RunCappedEnv hands its env to the command, as RunEnv does, and keeps its limit.
func TestRunCappedEnvAddsItsEnvironment(t *testing.T) {
	out, err := RunCappedEnv(context.Background(), time.Minute, 64, []string{"AH_CAPPED_PROBE=yes"}, "sh", "-c",
		`printf "%s" "$AH_CAPPED_PROBE"`)
	if err != nil || string(out) != "yes" {
		t.Fatalf("RunCappedEnv = %q, %v; want yes", out, err)
	}
	_, err = RunCappedEnv(context.Background(), time.Minute, 4, []string{"AH_CAPPED_PROBE=yes"}, "sh", "-c",
		`printf "%s%s" "$AH_CAPPED_PROBE" "$AH_CAPPED_PROBE"`)
	if !errors.Is(err, ErrOutputLimit) {
		t.Fatalf("err = %v, want ErrOutputLimit", err)
	}
}

// The command of RunAs and RunCappedAs (commandAs) gets the user's uid, gid and groups and its HOME,
// USER and LOGNAME over the agent's, in a session of its own without the agent's terminal, which the
// kill of its context reaches; the switch itself needs root, so the test reads what the kernel would
// get. Without a user, the command keeps the agent's user in a process group of its own.
func TestCommandAsStartsTheToolAsTheUserInASessionOfItsOwn(t *testing.T) {
	me, err := user.Current()
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("HOME", "/agent-home")
	t.Setenv("USER", "agent")
	cmd, err := commandAs(context.Background(), []string{"AH_PROBE=yes"}, me.Username, "true")
	if err != nil {
		t.Fatalf("commandAs = %v", err)
	}
	c := cmd.SysProcAttr.Credential
	if c == nil || strconv.FormatUint(uint64(c.Uid), 10) != me.Uid || strconv.FormatUint(uint64(c.Gid), 10) != me.Gid {
		t.Fatalf("credential = %+v, want uid %s gid %s", c, me.Uid, me.Gid)
	}
	if !cmd.SysProcAttr.Setsid || cmd.SysProcAttr.Setpgid || cmd.SysProcAttr.Setctty {
		t.Errorf("SysProcAttr = %+v, want a session of its own (Setsid alone)", cmd.SysProcAttr)
	}
	if cmd.Cancel == nil || cmd.WaitDelay != WaitDelay {
		t.Error("the kill of the context does not reach the session")
	}
	if !slices.Contains(cmd.Environ(), "AH_PROBE=yes") {
		t.Error("the added environment did not reach the command")
	}
	ids, _ := me.GroupIds()
	for _, id := range ids {
		g, _ := strconv.ParseUint(id, 10, 32)
		if !slices.Contains(c.Groups, uint32(g)) {
			t.Errorf("groups %v lack %s", c.Groups, id)
		}
	}
	env := map[string]string{}
	for _, kv := range cmd.Environ() {
		k, v, _ := strings.Cut(kv, "=")
		env[k] = v
	}
	if env["HOME"] != me.HomeDir || env["USER"] != me.Username || env["LOGNAME"] != me.Username {
		t.Errorf("HOME %q USER %q LOGNAME %q, want %q and %q", env["HOME"], env["USER"], env["LOGNAME"],
			me.HomeDir, me.Username)
	}
	if env["PATH"] != os.Getenv("PATH") {
		t.Error("the agent's PATH did not reach the command")
	}
}

// A user the host does not know starts nothing: ErrUnknownUser, from either call.
func TestRunAsAnUnknownUserStartsNothing(t *testing.T) {
	marker := filepath.Join(t.TempDir(), "started")
	if _, err := RunAs(context.Background(), time.Minute, "ah-no-such-user", "touch", marker); !errors.Is(err, ErrUnknownUser) {
		t.Errorf("RunAs = %v, want ErrUnknownUser", err)
	}
	if _, err := RunCappedAs(context.Background(), time.Minute, 64, "ah-no-such-user", "touch", marker); !errors.Is(err, ErrUnknownUser) {
		t.Errorf("RunCappedAs = %v, want ErrUnknownUser", err)
	}
	if _, err := os.Stat(marker); !errors.Is(err, os.ErrNotExist) {
		t.Errorf("a call as an unknown user started: %v", err)
	}
}

// Without a user the command stays the agent's, in a process group of its own; a user of uid 0 is
// refused by its uid, whatever its name, and leaves no command.
func TestCommandAsKeepsTheAgentsUserOnlyWithoutOne(t *testing.T) {
	cmd, err := commandAs(context.Background(), nil, "", "true")
	if err != nil || !cmd.SysProcAttr.Setpgid || cmd.SysProcAttr.Credential != nil || cmd.Cancel == nil {
		t.Errorf("commandAs without a user = %+v, %v; want a process group of its own", cmd.SysProcAttr, err)
	}
	root, err := user.LookupId("0")
	if err != nil {
		t.Fatal(err)
	}
	if cmd, err := commandAs(context.Background(), nil, root.Username, "true"); err == nil || cmd != nil {
		t.Errorf("commandAs as %s = %v, %v; want a refusal", root.Username, cmd, err)
	}
}
