// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux

package service

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// uninstallHost fakes systemctl for Uninstall: show answers the LoadState of loaded, or
// not-found; disable fails for the unit named failing. It returns the file of the calls.
func uninstallHost(t *testing.T, loaded []string, failing string) string {
	t.Helper()
	calls := filepath.Join(t.TempDir(), "calls")
	fakeSystemctl(t, `printf '%s\n' "$*" >> '`+calls+`'
case "$1" in
show) for u in `+strings.Join(loaded, " ")+`; do [ "$u" = "$5" ] && { echo loaded; exit 0; }; done; echo not-found ;;
disable) [ "$3" = "`+failing+`" ] && { echo "Failed to disable unit" >&2; exit 1; } ;;
esac
exit 0`)
	return calls
}

func readCalls(t *testing.T, calls string) []string {
	t.Helper()
	data, err := os.ReadFile(calls)
	if err != nil {
		t.Fatal(err)
	}
	var disables []string
	for _, l := range strings.Split(strings.TrimSpace(string(data)), "\n") {
		if !strings.HasPrefix(l, "show ") {
			disables = append(disables, l)
		}
	}
	return disables
}

// R-2023: uninstall stops and disables the timer, the agent service and the tunnel, and
// leaves the unit files to the package.
func TestUninstallSwitchesOffTheAgentAndTheTunnel(t *testing.T) {
	calls := uninstallHost(t, uninstallUnits, "")
	if err := Uninstall(); err != nil {
		t.Fatalf("Uninstall: %v", err)
	}
	want := "disable --now adminhelper-agent.timer|disable --now adminhelper-agent.service|disable --now frpc.service|daemon-reload"
	if got := strings.Join(readCalls(t, calls), "|"); got != want {
		t.Errorf("systemctl calls = %q, want %q", got, want)
	}
}

// A unit systemd does not know (no tunnel provisioned) is skipped, not a failure.
func TestUninstallSkipsAUnitThatIsNotInstalled(t *testing.T) {
	calls := uninstallHost(t, []string{"adminhelper-agent.timer", "adminhelper-agent.service"}, "")
	if err := Uninstall(); err != nil {
		t.Fatalf("Uninstall: %v", err)
	}
	for _, c := range readCalls(t, calls) {
		if strings.Contains(c, "frpc.service") {
			t.Errorf("Uninstall touched the missing frpc.service: %q", c)
		}
	}
}

// A failed step is an error, and the steps after it still run: the tunnel goes down even
// when the timer cannot be disabled.
func TestUninstallReportsAFailedStep(t *testing.T) {
	calls := uninstallHost(t, uninstallUnits, "adminhelper-agent.timer")
	err := Uninstall()
	if err == nil || !strings.Contains(err.Error(), "adminhelper-agent.timer") || !strings.Contains(err.Error(), "Failed to disable unit") {
		t.Fatalf("Uninstall = %v, want the failed disable of the timer", err)
	}
	if got := strings.Join(readCalls(t, calls), "|"); !strings.Contains(got, "disable --now frpc.service") {
		t.Errorf("the tunnel was not switched off after the failed step: %q", got)
	}
}
