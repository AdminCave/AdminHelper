// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestHealthyAfterFirstCycle(t *testing.T) {
	marks := 0
	wrapped := healthyAfterFirstCycle(func(context.Context) error { return nil }, func() { marks++ })

	stopped, cancel := context.WithCancel(context.Background())
	cancel()
	wrapped(stopped)
	if marks != 0 {
		t.Fatalf("a cycle cut short by Stop marked the version healthy")
	}
	wrapped(context.Background())
	wrapped(context.Background())
	if marks != 1 {
		t.Fatalf("marks = %d after two finished cycles, want 1", marks)
	}
}

// R-2022: a cycle that failed does not mark the version healthy; the first one that succeeds
// after it does, once.
func TestHealthyAfterFirstCycleIgnoresAFailedCycle(t *testing.T) {
	marks := 0
	fail := true
	wrapped := healthyAfterFirstCycle(func(context.Context) error {
		if fail {
			return errors.New("cycle failed")
		}
		return nil
	}, func() { marks++ })

	wrapped(context.Background())
	wrapped(context.Background())
	if marks != 0 {
		t.Fatalf("failed cycles marked the version healthy %d times", marks)
	}
	fail = false
	wrapped(context.Background())
	wrapped(context.Background())
	if marks != 1 {
		t.Fatalf("marks = %d after two good cycles, want 1", marks)
	}
}

// R-2022: the cycle the service runs reports a transient failure of sync or push too, which
// runOnce (the exit code of run --once) leaves out; so a release that cannot reach the server
// does not become healthy.
func TestServiceCycleFailsOnATransientPhaseError(t *testing.T) {
	transient := errors.New("dial tcp: connection refused")
	for name, c := range map[string]struct{ sync, push error }{
		"sync fails": {transient, nil},
		"push fails": {nil, transient},
	} {
		t.Run(name, func(t *testing.T) {
			setRunPhases(t, time.Minute, time.Minute, time.Minute,
				func(context.Context) {},
				func(context.Context) error { return c.sync },
				func(context.Context) error { return c.push })
			if err := runOnce(context.Background()); err != nil {
				t.Fatalf("runOnce = %v, want nil: a transient failure keeps the exit code 0", err)
			}
			marks := 0
			healthyAfterFirstCycle(cycle, func() { marks++ })(context.Background())
			if marks != 0 {
				t.Fatal("a cycle with a failed phase marked the version healthy")
			}
		})
	}
	setRunPhases(t, time.Minute, time.Minute, time.Minute,
		func(context.Context) {},
		func(context.Context) error { return nil },
		func(context.Context) error { return nil })
	marks := 0
	healthyAfterFirstCycle(cycle, func() { marks++ })(context.Background())
	if marks != 1 {
		t.Fatalf("a good cycle marked %d times, want 1", marks)
	}
}
