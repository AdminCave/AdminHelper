// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Package execx runs the agent's external tools: one exec path for the collectors, the sensors and
// the discovery, so a timeout, a canceled run and a tool that leaves a child behind end the same way
// everywhere.
package execx

//lint:file-ignore SA4023 needed because on Windows ownSession always refuses (no setuid), so asUser never returns nil there; the ignore covers the whole file in every GOOS, so a real SA4023 on unix is hidden too

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/user"
	"strconv"
	"sync/atomic"
	"time"
)

// WaitDelay bounds how long Run waits for a command's pipes once its context ended or the command
// exited. The kill reaches only the tool: a grandchild that inherited its stdout (a daemon, a pager)
// kept the pipe open, and Output read it past the timeout until the grandchild ended.
const WaitDelay = 2 * time.Second

// OutputLimit bounds the stdout Run, RunEnv and RunAs keep: a tool that writes more is killed and the
// call returns ErrOutputLimit, so a runaway tool never grows the agent's memory without end.
const OutputLimit = 16 << 20

// stderrLimit bounds the stderr Run, RunEnv and RunAs keep in an ExitError: why a tool failed, not a dump.
const stderrLimit = 64 << 10

// Run runs a command under timeout and ctx, whichever ends first. A call either ended returns the
// context's error (context.DeadlineExceeded at the timeout or the deadline of ctx, context.Canceled
// when ctx was canceled): exec itself reports it as the ExitError "signal: killed", which would pass a
// hanging tool off as a failing one. exec.ErrWaitDelay means the command exited 0 and only a child of
// it held the pipe past WaitDelay: the command's output is complete, so it is no error.
//
// A call its own timeout ended counts under CountTimeouts; one that ctx ended does not.
func Run(ctx context.Context, timeout time.Duration, name string, args ...string) ([]byte, error) {
	return RunEnv(ctx, timeout, nil, name, args...)
}

// RunEnv is Run with env added to the agent's environment; a later entry of the same key wins
// (os/exec), so the agent's own LC_ALL is overridden. Past OutputLimit of stdout it returns
// ErrOutputLimit; the head of stderr stays in the ExitError.
func RunEnv(ctx context.Context, timeout time.Duration, env []string, name string, args ...string) ([]byte, error) {
	parent := ctx
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, name, args...)
	if env != nil {
		cmd.Env = append(os.Environ(), env...)
	}
	cmd.WaitDelay = WaitDelay
	return output(parent, ctx, cancel, cmd)
}

// output runs cmd, a command under ctx whose cancel is cancel, keeping at most OutputLimit of its stdout
// and the head of its stderr in the ExitError.
func output(parent, ctx context.Context, cancel context.CancelFunc, cmd *exec.Cmd) ([]byte, error) {
	w := &capWriter{limit: OutputLimit, kill: cancel}
	stderr := &headWriter{limit: stderrLimit}
	cmd.Stdout = w
	cmd.Stderr = stderr
	err := run(cmd)
	if w.over {
		return nil, ErrOutputLimit
	}
	var exitErr *exec.ExitError
	if errors.As(err, &exitErr) {
		exitErr.Stderr = stderr.buf
	}
	return ended(parent, ctx, w.buf, err)
}

// run starts cmd and waits for it, with its process tree under the kill of its context where the
// platform needs a step for that around the start (ownTree).
func run(cmd *exec.Cmd) error {
	t := ownTree(cmd)
	defer t.close()
	if err := cmd.Start(); err != nil {
		return err
	}
	t.started(cmd)
	return cmd.Wait()
}

// ErrOutputLimit is the error of a call whose command wrote more than its limit: OutputLimit for Run,
// RunEnv and RunAs, the limit of the call for RunCapped.
var ErrOutputLimit = errors.New("the output exceeded its limit")

// RunCapped is Run for a command whose output the agent does not trust to stay small (code of a site
// it runs): it keeps at most limit bytes of stdout, and a command that writes more it kills and
// returns ErrOutputLimit, so its output never grows in the agent's memory. stderr is dropped, and
// with it any text of the command in the ExitError. The kill reaches the command's whole process group
// (a tool that runs another leaves no orphan), where the platform has one.
func RunCapped(ctx context.Context, timeout time.Duration, limit int, name string, args ...string) ([]byte, error) {
	return RunCappedEnv(ctx, timeout, limit, nil, name, args...)
}

// RunCappedEnv is RunCapped with env added to the agent's environment, as RunEnv has it.
func RunCappedEnv(ctx context.Context, timeout time.Duration, limit int, env []string, name string,
	args ...string) ([]byte, error) {
	return runCappedAs(ctx, timeout, limit, env, "", name, args...)
}

// RunCappedAs is RunCapped with the command run as the user as (asUser).
func RunCappedAs(ctx context.Context, timeout time.Duration, limit int, as string, name string,
	args ...string) ([]byte, error) {
	return runCappedAs(ctx, timeout, limit, nil, as, name, args...)
}

// RunAs is Run with the command run as the user as (asUser); stderr stays in the ExitError, as there.
func RunAs(ctx context.Context, timeout time.Duration, as string, name string, args ...string) ([]byte, error) {
	parent := ctx
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	cmd, err := commandAs(ctx, nil, as, name, args...)
	if err != nil {
		return nil, err
	}
	return output(parent, ctx, cancel, cmd)
}

// ErrUnknownUser is the error of a call as a user the host does not know.
var ErrUnknownUser = errors.New("no such user")

// commandAs is the command of RunAs and RunCappedAs: env added to the agent's, then, with as empty, a
// process group of its own (ownGroup), else a session of its own as the user as (asUser). Both calls
// build it here, so none of them starts a tool as the agent's user by the order of two steps.
func commandAs(ctx context.Context, env []string, as string, name string, args ...string) (*exec.Cmd, error) {
	cmd := exec.CommandContext(ctx, name, args...)
	if env != nil {
		cmd.Env = append(os.Environ(), env...)
	}
	cmd.WaitDelay = WaitDelay
	if as == "" {
		ownGroup(cmd)
		return cmd, nil
	}
	if err := asUser(cmd, as); err != nil {
		return nil, err
	}
	return cmd, nil
}

// asUser makes cmd run with the uid, gid and supplementary groups of the user name, with HOME, USER
// and LOGNAME set to that user's, in a session of its own (ownSession). The kernel switches the user at
// exec: no PAM session, so no auth log lines per call and no pam_limits, unlike runuser (R-2035); the
// timeout reaches the tool itself. A user of uid 0 is refused, whatever its name.
func asUser(cmd *exec.Cmd, name string) error {
	u, err := user.Lookup(name)
	var unknown user.UnknownUserError
	switch {
	case errors.As(err, &unknown):
		return fmt.Errorf("%s: %w", name, ErrUnknownUser)
	case err != nil:
		return err
	}
	uid, err := strconv.ParseUint(u.Uid, 10, 32)
	if err != nil {
		return fmt.Errorf("user %s: uid %q: %w", name, u.Uid, err)
	}
	if uid == 0 {
		return fmt.Errorf("user %s: uid 0, the agent's own: refused", name)
	}
	gid, err := strconv.ParseUint(u.Gid, 10, 32)
	if err != nil {
		return fmt.Errorf("user %s: gid %q: %w", name, u.Gid, err)
	}
	ids, err := u.GroupIds()
	if err != nil {
		return fmt.Errorf("user %s: groups: %w", name, err)
	}
	groups := make([]uint32, 0, len(ids))
	for _, id := range ids {
		g, err := strconv.ParseUint(id, 10, 32)
		if err != nil {
			return fmt.Errorf("user %s: group %q: %w", name, id, err)
		}
		groups = append(groups, uint32(g))
	}
	// A later entry of the same key wins (os/exec), so the agent's own HOME and USER give way.
	cmd.Env = append(cmd.Environ(), "HOME="+u.HomeDir, "USER="+u.Username, "LOGNAME="+u.Username)
	return ownSession(cmd, uint32(uid), uint32(gid), groups)
}

// runCappedAs is the call of RunCapped with env added and, unless as is empty, run as the user as.
func runCappedAs(ctx context.Context, timeout time.Duration, limit int, env []string, as string, name string,
	args ...string) ([]byte, error) {
	parent := ctx
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	cmd, err := commandAs(ctx, env, as, name, args...)
	if err != nil {
		return nil, err
	}
	w := &capWriter{limit: limit, kill: cancel}
	cmd.Stdout = w
	err = run(cmd)
	if w.over {
		return nil, ErrOutputLimit
	}
	return ended(parent, ctx, w.buf, err)
}

// RunReader is Run for a command whose stdout the agent reads as it comes and never keeps whole (an
// archive that may hold more than the agent wants): read gets the stream, an error of read kills the
// command's process group and is returned, and what read leaves unread is discarded. stderr is dropped,
// and with it any text of the command in the ExitError.
func RunReader(ctx context.Context, timeout time.Duration, read func(io.Reader) error, name string, args ...string) error {
	return runReader(ctx, timeout, read, 0, name, args...)
}

// RunReaderStderr is RunReader for a command whose stdout may be large and whose stderr says why it
// failed: the first stderrLimit bytes of stderr are the ExitError's Stderr, the rest is dropped.
func RunReaderStderr(ctx context.Context, timeout time.Duration, read func(io.Reader) error, stderrLimit int,
	name string, args ...string) error {
	return runReader(ctx, timeout, read, stderrLimit, name, args...)
}

func runReader(ctx context.Context, timeout time.Duration, read func(io.Reader) error, stderrLimit int,
	name string, args ...string) error {
	parent := ctx
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, name, args...)
	out, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	stderr := &headWriter{limit: stderrLimit}
	if stderrLimit > 0 {
		cmd.Stderr = stderr
	}
	cmd.WaitDelay = WaitDelay
	ownGroup(cmd)
	t := ownTree(cmd)
	defer t.close()
	if err := cmd.Start(); err != nil {
		return err
	}
	t.started(cmd)
	// WaitDelay ends only Wait, not a read of the pipe: a grandchild outside the process group (setsid)
	// that keeps stdout would else hold read, or the drain below, past the timeout. Closing the read end
	// at the end of ctx ends both.
	stopClose := context.AfterFunc(ctx, func() { _ = out.Close() })
	defer stopClose()
	rerr := read(out)
	expired := ctx.Err() // before the cancel below: a read the timeout cut short is a timeout
	if rerr != nil {
		cancel()
	} else {
		_, _ = io.Copy(io.Discard, out)
	}
	werr := cmd.Wait()
	var exitErr *exec.ExitError
	if errors.As(werr, &exitErr) && stderrLimit > 0 {
		exitErr.Stderr = stderr.buf
	}
	switch {
	case expired != nil:
		_, err = ended(parent, ctx, nil, expired)
		return err
	case rerr != nil:
		return rerr
	}
	_, err = ended(parent, ctx, nil, werr)
	return err
}

// capWriter keeps what is written to it up to limit bytes; the first write past it calls kill.
type capWriter struct {
	limit int
	buf   []byte
	over  bool
	kill  func()
}

func (w *capWriter) Write(p []byte) (int, error) {
	if len(w.buf)+len(p) > w.limit {
		w.over = true
		w.kill()
		return 0, ErrOutputLimit
	}
	w.buf = append(w.buf, p...)
	return len(p), nil
}

// headWriter keeps the first limit bytes written to it and drops the rest; it never fails, so the
// command's stderr never blocks on it.
type headWriter struct {
	limit int
	buf   []byte
}

func (w *headWriter) Write(p []byte) (int, error) {
	if room := w.limit - len(w.buf); room > 0 {
		w.buf = append(w.buf, p[:min(room, len(p))]...)
	}
	return len(p), nil
}

// ended is the result of a command run under ctx, a child of parent with the command's own timeout.
func ended(parent, ctx context.Context, out []byte, err error) ([]byte, error) {
	if errors.Is(err, exec.ErrWaitDelay) {
		return out, nil
	}
	if err != nil && ctx.Err() != nil {
		if parent.Err() == nil {
			if n, ok := parent.Value(timeoutsKey{}).(*atomic.Int64); ok {
				n.Add(1)
			}
		}
		return out, ctx.Err()
	}
	return out, err
}

type timeoutsKey struct{}

// CountTimeouts returns ctx with a counter of the calls of Run under it that their own timeout ended:
// the measure of a collector that hits its time limit (monitor's self-throttle).
func CountTimeouts(ctx context.Context) (context.Context, *atomic.Int64) {
	n := new(atomic.Int64)
	return context.WithValue(ctx, timeoutsKey{}, n), n
}
