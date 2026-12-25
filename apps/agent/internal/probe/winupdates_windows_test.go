// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows

package probe

import (
	"context"
	"errors"
	"reflect"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// stubWUA puts read in the place of the Windows Update Agent, with no result kept from before.
func stubWUA(t *testing.T, read func() (wuaState, error)) {
	t.Helper()
	old := wuaReader
	wuaReader = read
	wuaSearch = lateResult[wuaState]{maxAge: wuaKeep}
	t.Cleanup(func() {
		wuaReader = old
		wuaSearch = lateResult[wuaState]{maxAge: wuaKeep}
	})
}

// wuaIdle waits until no search runs.
func wuaIdle(t *testing.T) {
	t.Helper()
	for deadline := time.Now().Add(30 * time.Second); ; time.Sleep(time.Millisecond) {
		wuaSearch.mu.Lock()
		running := wuaSearch.running != nil
		wuaSearch.mu.Unlock()
		if !running {
			return
		}
		if time.Now().After(deadline) {
			t.Fatal("the search did not end")
		}
	}
}

func TestWinUpdatesReportsWhatTheAgentSays(t *testing.T) {
	stubWUA(t, func() (wuaState, error) {
		return wuaState{open: 3, security: 2, reboot: true, lastSearch: time.Now().Add(-time.Hour)}, nil
	})
	got, err := winUpdates(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	if age, ok := got["search_age_s"].(int64); !ok || age < 3600 {
		t.Errorf("search_age_s = %v, want at least 3600", got["search_age_s"])
	}
	delete(got, "search_age_s")
	want := map[string]any{"updates_open": 3, "updates_security": 2, "reboot_required": true}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("values = %v, want %v", got, want)
	}
}

func TestWinUpdatesWrapsAFailedSearch(t *testing.T) {
	broken := errors.New("com")
	stubWUA(t, func() (wuaState, error) { return wuaState{}, broken })
	_, err := winUpdates(t.Context())
	if !errors.Is(err, broken) || !strings.HasPrefix(err.Error(), "windows update: ") {
		t.Fatalf("err = %v, want the search's error behind \"windows update: \"", err)
	}
}

func TestWinUpdatesCatchesAPanic(t *testing.T) {
	stubWUA(t, func() (wuaState, error) { panic("ole") })
	if _, err := winUpdates(t.Context()); !errors.Is(err, errSensorFailed) {
		t.Fatalf("err = %v, want errSensorFailed", err)
	}
}

func TestWinUpdatesLeavesAHangingSearchRunning(t *testing.T) {
	var starts atomic.Int32
	release := make(chan struct{})
	var open atomic.Int32
	stubWUA(t, func() (wuaState, error) {
		starts.Add(1)
		<-release
		return wuaState{open: int(open.Load())}, nil
	})
	// The 20 ms are the probe's deadline under test: it always passes, as the search blocks until
	// release.
	short := func() context.Context {
		ctx, cancel := context.WithTimeout(t.Context(), 20*time.Millisecond)
		t.Cleanup(cancel)
		return ctx
	}

	open.Store(3)
	for probe := 1; probe <= 2; probe++ {
		if _, err := winUpdates(short()); !errors.Is(err, context.DeadlineExceeded) {
			t.Fatalf("probe %d = %v, want its deadline without a kept result", probe, err)
		}
	}
	release <- struct{}{}
	wuaIdle(t)
	if got := starts.Load(); got != 1 {
		t.Fatalf("%d searches, want one", got)
	}

	got, err := winUpdates(short())
	if err != nil || got["updates_open"] != 3 {
		t.Fatalf("probe after the late result = %v, %v; want the first search's 3 open", got, err)
	}
	close(release)
	wuaIdle(t)
}
