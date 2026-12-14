// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build !windows

package monitor

// hardwareNetTotals finds no hardware adapter: only Windows reads its counters this way, the other
// systems pick the interfaces from gopsutil's (collectNetwork).
func hardwareNetTotals() (rx, tx uint64, n int, err error) { return 0, 0, 0, nil }
