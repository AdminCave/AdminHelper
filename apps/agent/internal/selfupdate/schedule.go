// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package selfupdate

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// A host checks once a day; the jitter spreads a fleet that starts together over two hours, so
// that it does not fetch from the server at the same minute.
const (
	CheckInterval = 24 * time.Hour
	CheckJitter   = 2 * time.Hour
)

// A version that failed is offered again after retryFirst; the wait doubles with every failure of
// that version up to retryMax, so that a passing cause (the server was down) does not keep the host
// from the release for good, and a lasting one does not restart the service every day (R-2470).
const (
	retryFirst = 24 * time.Hour
	retryMax   = 30 * 24 * time.Hour
)

// Files in the update folder about the release that failed last.
const (
	// failedFile holds the version alone; its modification time is the time of the failure. The
	// failed release writes it, the earlier agent reads it after the rollback: agents before R-2470
	// take the whole content for the version, so nothing else may go in.
	failedFile = "failed"
	// failedCountFile holds "<version> <failures>". Without it, one failure.
	failedCountFile = "failed-count"
)

// markFailed remembers in dir that version failed now, and how often it has by now.
func markFailed(dir, version string) error {
	n := failures(dir, version)
	if n < 1000 { // far beyond retryMax
		n++
	}
	if err := os.WriteFile(filepath.Join(dir, failedFile), []byte(version+"\n"), 0o600); err != nil {
		return err
	}
	return os.WriteFile(filepath.Join(dir, failedCountFile), fmt.Appendf(nil, "%s %d\n", version, n), 0o600)
}

// failures is how often version has failed according to failedCountFile.
func failures(dir, version string) int {
	b, err := os.ReadFile(filepath.Join(dir, failedCountFile))
	if err != nil {
		return 0
	}
	v, count, _ := strings.Cut(strings.TrimSpace(string(b)), " ")
	n, err := strconv.Atoi(count)
	if err != nil || n < 0 || !sameVersion(v, version) {
		return 0
	}
	return n
}

// skipVersion is the version in dir that failed too recently to be offered again at now, or "".
func skipVersion(dir string, now time.Time) string {
	path := filepath.Join(dir, failedFile)
	b, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	fi, err := os.Stat(path)
	if err != nil {
		return ""
	}
	version := strings.TrimSpace(string(b))
	wait := retryFirst
	for n := failures(dir, version); n > 1 && wait < retryMax; n-- {
		wait *= 2
	}
	// A failure in the future means that the clock went back: no wait can be told from it.
	if since := now.Sub(fi.ModTime()); since < 0 || since >= min(wait, retryMax) {
		return ""
	}
	return version
}

// State is what the service keeps between restarts: the time of the next check.
type State struct {
	Next time.Time `json:"next"`
}

// LoadState reads the state file; a missing file is the zero state of a first start.
func LoadState(path string) (State, error) {
	var st State
	b, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return st, nil
	}
	if err != nil {
		return st, err
	}
	if err := json.Unmarshal(b, &st); err != nil {
		return State{}, err
	}
	return st, nil
}

// SaveState writes the state file through a temporary file, so that a crash leaves the old one.
func SaveState(path string, st State) error {
	b, err := json.Marshal(st)
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, b, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}

// Tick reports whether a check is due at now and returns the state with the check after it.
// jitter returns a duration in [0, CheckJitter).
func Tick(now time.Time, st State, jitter func() time.Duration) (State, bool) {
	// A first start, or a clock that went back by more than a day: the first check comes within
	// the jitter rather than days later.
	if st.Next.IsZero() || st.Next.After(now.Add(CheckInterval+CheckJitter)) {
		st.Next = now.Add(jitter())
		return st, false
	}
	if now.Before(st.Next) {
		return st, false
	}
	st.Next = now.Add(CheckInterval + jitter())
	return st, true
}

// Enabled reports whether the agent configuration allows the self-update: on unless AUTO_UPDATE
// says otherwise.
func Enabled(conf map[string]string) bool {
	switch strings.ToLower(strings.TrimSpace(conf["AUTO_UPDATE"])) {
	case "0", "false", "no", "off":
		return false
	}
	return true
}
