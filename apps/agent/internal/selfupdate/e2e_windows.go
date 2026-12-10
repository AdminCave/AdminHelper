// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows && e2e

package selfupdate

import "time"

// Only in the binaries chain_windows_test.go builds: a rollback there must not wait the
// quarter of an hour a real host gives a new release.
func init() {
	healthTimeout = 90 * time.Second
	healthPoll = time.Second
}
