// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package selfupdate

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestTick(t *testing.T) {
	now := time.Date(2026, 11, 20, 12, 0, 0, 0, time.UTC)
	jitter := func() time.Duration { return 30 * time.Minute }
	for _, c := range []struct {
		name     string
		next     time.Time
		wantNext time.Time
		due      bool
	}{
		{"first start", time.Time{}, now.Add(30 * time.Minute), false},
		{"not yet", now.Add(time.Hour), now.Add(time.Hour), false},
		{"due", now.Add(-time.Minute), now.Add(24*time.Hour + 30*time.Minute), true},
		{"due exactly", now, now.Add(24*time.Hour + 30*time.Minute), true},
		{"clock went back", now.Add(3 * 24 * time.Hour), now.Add(30 * time.Minute), false},
		{"latest regular", now.Add(CheckInterval + CheckJitter), now.Add(CheckInterval + CheckJitter), false},
	} {
		t.Run(c.name, func(t *testing.T) {
			st, due := Tick(now, State{Next: c.next}, jitter)
			if due != c.due || !st.Next.Equal(c.wantNext) {
				t.Fatalf("Tick = (%v, %v), want (%v, %v)", st.Next, due, c.wantNext, c.due)
			}
		})
	}
}

func TestStateRoundTrip(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")
	st, err := LoadState(path)
	if err != nil || !st.Next.IsZero() {
		t.Fatalf("missing file: %v, %v", st, err)
	}
	want := State{Next: time.Date(2026, 11, 21, 3, 4, 5, 0, time.UTC)}
	if err := SaveState(path, want); err != nil {
		t.Fatal(err)
	}
	got, err := LoadState(path)
	if err != nil || !got.Next.Equal(want.Next) {
		t.Fatalf("LoadState = %v, %v; want %v", got, err, want)
	}
	if err := os.WriteFile(path, []byte("{"), 0o600); err != nil {
		t.Fatal(err)
	}
	if got, err := LoadState(path); err == nil || !got.Next.IsZero() {
		t.Fatalf("corrupt file: %v, %v; want an error and the zero state", got, err)
	}
}

func TestEnabled(t *testing.T) {
	for v, want := range map[string]bool{
		"": true, "1": true, "yes": true, "0": false, "false": false, "No": false, " off ": false,
	} {
		if got := Enabled(map[string]string{"AUTO_UPDATE": v}); got != want {
			t.Errorf("Enabled(AUTO_UPDATE=%q) = %v, want %v", v, got, want)
		}
	}
	if !Enabled(map[string]string{}) {
		t.Error("Enabled without the key = false, want true")
	}
}

// failAt marks version as failed in dir with the failure at the time at.
func failAt(t *testing.T, dir, version string, at time.Time) {
	t.Helper()
	if err := markFailed(dir, version); err != nil {
		t.Fatal(err)
	}
	if err := os.Chtimes(filepath.Join(dir, failedFile), at, at); err != nil {
		t.Fatal(err)
	}
}

// A version that failed comes back after a day, then after twice the last wait, at most 30 days.
func TestAFailedVersionIsOfferedAgainAfterAGrowingWait(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 25, 12, 0, 0, 0, time.UTC)
	if got := skipVersion(dir, now); got != "" {
		t.Fatalf("skipVersion without a failure = %q", got)
	}
	day := 24 * time.Hour
	for i, wait := range []time.Duration{day, 2 * day, 4 * day, 8 * day, 16 * day, 30 * day, 30 * day} {
		failAt(t, dir, "1.2.3", now)
		if got := skipVersion(dir, now.Add(wait-time.Second)); got != "1.2.3" {
			t.Errorf("failure %d: skipVersion just before %v = %q, want 1.2.3", i+1, wait, got)
		}
		if got := skipVersion(dir, now.Add(wait)); got != "" {
			t.Errorf("failure %d: skipVersion after %v = %q, want none", i+1, wait, got)
		}
	}
	// Another version starts over.
	failAt(t, dir, "1.2.4", now)
	if got := skipVersion(dir, now.Add(day)); got != "" {
		t.Errorf("first failure of another version: skipVersion after a day = %q, want none", got)
	}
	if got := skipVersion(dir, now.Add(-time.Hour)); got != "" {
		t.Errorf("clock went back: skipVersion = %q, want none", got)
	}
}

// The earlier agent reads what the failed release wrote and the other way round: agents before
// R-2470 write and expect the version alone.
func TestTheFailedMarkerStaysReadableForEarlierAgents(t *testing.T) {
	dir := t.TempDir()
	now := time.Now()
	failAt(t, dir, "1.2.3", now)
	b, err := os.ReadFile(filepath.Join(dir, failedFile))
	if err != nil || strings.TrimSpace(string(b)) != "1.2.3" {
		t.Fatalf("failed marker = %q (%v), want the version alone", b, err)
	}
	for _, count := range []string{"", "x", "1.2.3", "1.2.3 x", "1.2.3 -4", "1.2.2 9"} {
		if err := os.WriteFile(filepath.Join(dir, failedCountFile), []byte(count), 0o600); err != nil {
			t.Fatal(err)
		}
		if a, b := skipVersion(dir, now.Add(time.Hour)), skipVersion(dir, now.Add(25*time.Hour)); a != "1.2.3" || b != "" {
			t.Errorf("count file %q: skipVersion = %q after an hour, %q after 25 hours", count, a, b)
		}
	}
}

// Fetch offers the version again once the wait is over.
func TestFetchTakesTheFailedVersionAfterTheWait(t *testing.T) {
	dir := t.TempDir()
	now := time.Now()
	failAt(t, dir, "1.2.3", now)
	for wait, want := range map[time.Duration]error{time.Hour: ErrUpToDate, 25 * time.Hour: nil} {
		t.Run(fmt.Sprint(wait), func(t *testing.T) {
			o := repo(t, nil)
			o.Skip = skipVersion(dir, now.Add(wait))
			if _, err := Fetch(t.Context(), o); err != want {
				t.Fatalf("Fetch = %v, want %v", err, want)
			}
		})
	}
}
