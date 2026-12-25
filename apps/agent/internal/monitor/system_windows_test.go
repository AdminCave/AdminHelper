// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows

package monitor

import (
	"context"
	"errors"
	"reflect"
	"testing"
)

func stubW32tm(t *testing.T, out string, err error) {
	t.Helper()
	orig := w32tmStatus
	w32tmStatus = func(context.Context) ([]byte, error) { return []byte(out), err }
	t.Cleanup(func() { w32tmStatus = orig })
}

// Fixture: written by hand, no capture, not compared with real output; the w32tm
// answers of the stubbed tests in this file follow `w32tm /query /status` (Microsoft Learn, Windows
// Time service tools and settings).
func TestCollectSystemStateTimeSynchronized(t *testing.T) {
	st := reportState{}
	stubW32tm(t, "Leap Indicator: 3(not synchronized)\r\nSource: Local CMOS Clock\r\n", nil)
	block, _ := collectSystemState(context.Background(), st)
	if !reflect.DeepEqual(wireValue(t, block), wireValue(t, map[string]any{"time_synchronized": false})) {
		t.Errorf("block = %v, want time_synchronized false", block)
	}

	stubW32tm(t, "Leap Indicator: 0(no warning)\r\nSource: time.windows.com,0x9\r\n", nil)
	block, _ = collectSystemState(context.Background(), st)
	if !reflect.DeepEqual(wireValue(t, block), wireValue(t, map[string]any{"time_synchronized": true})) {
		t.Errorf("block = %v, want time_synchronized true", block)
	}
}

func TestCollectSystemStateLeavesTimeOutWhenUnreadable(t *testing.T) {
	for name, stub := range map[string]struct {
		out string
		err error
	}{
		"w32tm failed": {"", errors.New("exit status 1")},
		"unreadable":   {"something else\r\n", nil},
	} {
		t.Run(name, func(t *testing.T) {
			stubW32tm(t, stub.out, stub.err)
			block, _ := collectSystemState(context.Background(), reportState{})
			if !block.empty() {
				t.Errorf("block = %v, want no field", block)
			}
		})
	}
}

// TestCollectSystemStateOnThisHost runs the real w32tm on the runner. Until R-2568 puts w32tm on the
// command allowlist, runTimed refuses the call before it starts: the test then proves nothing and
// says so in the log. Once the call runs, a runner whose Windows Time service answers must give the
// parser a leap indicator, so the block names the time state.
func TestCollectSystemStateOnThisHost(t *testing.T) {
	out, err := w32tmStatus(context.Background())
	if errors.Is(err, errCommandNotAllowed) {
		t.Logf("w32tm is refused by the command allowlist (R-2568): nothing of the real call is proven")
		return
	}
	if err != nil {
		t.Logf("w32tm /query /status failed (%s): only that the call starts is proven, not the parser",
			commandFailure("w32tm", pluginTimeout, err))
		return
	}
	t.Logf("w32tm /query /status returned %d bytes", len(out))
	stubW32tm(t, string(out), nil)
	block, _ := collectSystemState(context.Background(), reportState{})
	if block.TimeSynchronized == nil {
		t.Errorf("w32tm answered %q: the parser found no leap indicator, block = %v", out[:min(len(out), 200)], block)
	}
}
