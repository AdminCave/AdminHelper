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
	// Get-NetAdapter reads the same rows and flags without the filter modules: a hardware adapter
	// counts unless its InterfaceOperationalStatus is 6 (NotPresent: removed or disabled, R-2493), and
	// adapters of one PermanentAddress are one card (the synthetic NIC and the virtual function of the
	// GitHub runner, R-2492).
	out, err := exec.Command("powershell", "-NoProfile", "-NonInteractive", "-Command",
		`@(Get-NetAdapter -IncludeHidden | Where-Object { $_.HardwareInterface -and $_.InterfaceOperationalStatus -ne 6 } |
			ForEach-Object { if ($_.PermanentAddress -match '[1-9A-F]') { $_.PermanentAddress } else { $_.InterfaceGuid } } |
			Sort-Object -Unique).Count`).Output()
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
		t.Errorf("hardwareNetTotals counted %d net cards, Get-NetAdapter %d", n, want)
	}
	// The runner fetched this repository over its NIC.
	if n > 0 && rx == 0 {
		t.Errorf("hardwareNetTotals = %d received, %d sent over %d adapters, want traffic", rx, tx, n)
	}
	t.Logf("%d net card(s), %d bytes received, %d sent", n, rx, tx)
}
