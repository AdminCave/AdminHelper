// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build e2e

package main

import (
	"context"
	"errors"
)

// e2eBrokenCycle, set by -ldflags "-X main.e2eBrokenCycle=yes", builds a release whose every
// cycle fails, for the rollback of the self-update chain test
// (internal/selfupdate/chain_windows_test.go). Only builds with the tag e2e have it.
var e2eBrokenCycle string

func init() {
	if e2eBrokenCycle != "" {
		cycle = func(context.Context) error { return errors.New("e2e: this build fails every cycle") }
	}
}
