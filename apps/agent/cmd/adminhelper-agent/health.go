// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"context"
	"sync"
)

// healthyAfterFirstCycle wraps cycle for serve so that the first cycle that succeeds marks this
// version healthy for a pending self-update (selfupdate.MarkHealthy, Windows). A cycle that
// failed (no sync, no push) proves nothing, so a release that cannot reach the server is rolled
// back and the old version, which could, keeps running (R-2022).
func healthyAfterFirstCycle(cycle func(context.Context) error, mark func()) func(context.Context) {
	var once sync.Once
	return func(ctx context.Context) {
		err := cycle(ctx)
		// A cycle cut short by Stop proves nothing either.
		if err == nil && ctx.Err() == nil {
			once.Do(mark)
		}
	}
}
