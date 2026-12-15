// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows

package monitor

import (
	"os/exec"
	"strconv"
	"strings"
	"testing"
)

func TestHardwareNetTotalsWindows(t *testing.T) {
	// Get-NetAdapter reads the same flag (MSFT_NetAdapter.HardwareInterface) and lists no filter
	// module rows: both count the same present hardware adapters, hidden ones included. The GitHub
	// runner carries two NotPresent NIC rows that Get-NetAdapter leaves out.
	out, err := exec.Command("powershell", "-NoProfile", "-NonInteractive", "-Command",
		`@(Get-NetAdapter -IncludeHidden | Where-Object { $_.HardwareInterface -and $_.Status -ne 'Not Present' }).Count`).Output()
	if err != nil {
		t.Fatalf("Get-NetAdapter: %v", err)
	}
	want, err := strconv.Atoi(strings.TrimSpace(string(out)))
	if err != nil {
		t.Fatalf("Get-NetAdapter count %q: %v", out, err)
	}
	rx, tx, n, err := hardwareNetTotals()
	if err != nil {
		t.Fatalf("hardwareNetTotals: %v", err)
	}
	if n != want {
		t.Errorf("hardwareNetTotals counted %d hardware adapters, Get-NetAdapter %d", n, want)
	}
	// The runner fetched this repository over its NIC.
	if n > 0 && rx == 0 {
		t.Errorf("hardwareNetTotals = %d received, %d sent over %d adapters, want traffic", rx, tx, n)
	}
	t.Logf("%d hardware adapter(s), %d bytes received, %d sent", n, rx, tx)
}
