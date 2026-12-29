// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows

package probe

import (
	"context"
	"errors"
	"testing"
	"time"
)

// A panic in the WMI library stays in its query: run returns an error, leaves dst alone and
// frees the slot for the next query.
func TestWMIQueryPanicBecomesAnError(t *testing.T) {
	orig := queryNamespace
	queryNamespace = func(string, any, string) error { panic("unexpected variant") }
	t.Cleanup(func() { queryNamespace = orig })

	q := wmiQuery{namespace: `root\cimv2`, class: "Win32_OperatingSystem"}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	for range 2 {
		rows := []struct{ Caption string }{{Caption: "kept"}}
		if err := q.run(ctx, &rows); !errors.Is(err, errSensorFailed) {
			t.Fatalf("run = %v, want the failed sensor", err)
		}
		if len(rows) != 1 || rows[0].Caption != "kept" {
			t.Errorf("rows = %v after the failed query, want them unchanged", rows)
		}
	}
}
