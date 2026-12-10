// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux

package service

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

// fakeSystemctl puts a systemctl that runs script on the PATH, and nothing else there: no test
// reaches the host's systemd. script calls other programs by absolute path.
func fakeSystemctl(t *testing.T, script string) {
	t.Helper()
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "systemctl"), []byte("#!/bin/sh\n"+script+"\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir)
}

// R-0641: EnableTimer, the one place of the setup that enables the agent timer, enables and
// starts exactly adminhelper-agent.timer.
func TestEnableTimerEnablesTheAgentTimer(t *testing.T) {
	calls := filepath.Join(t.TempDir(), "calls")
	fakeSystemctl(t, `printf '%s\n' "$*" >> '`+calls+`'`)

	if err := EnableTimer(); err != nil {
		t.Fatalf("EnableTimer: %v", err)
	}
	got, err := os.ReadFile(calls)
	if err != nil {
		t.Fatal(err)
	}
	if want := "enable --now adminhelper-agent.timer\n"; string(got) != want {
		t.Errorf("systemctl calls = %q, want %q", got, want)
	}
}

// A systemctl that does not answer (hung systemd or D-Bus) costs the setup the cap, and the call
// ends with context.DeadlineExceeded, not with the "signal: killed" of the kill.
func TestEnableTimerTimesOut(t *testing.T) {
	fakeSystemctl(t, "exec /bin/sleep 30")
	old := systemctlTimeout
	systemctlTimeout = 200 * time.Millisecond
	t.Cleanup(func() { systemctlTimeout = old })

	res := make(chan error, 1)
	go func() { res <- EnableTimer() }()
	select {
	case err := <-res:
		if !errors.Is(err, context.DeadlineExceeded) {
			t.Errorf("EnableTimer = %v, want an error that wraps context.DeadlineExceeded", err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("EnableTimer did not return within 3s")
	}
}

// R-0705: a setup whose timer systemd refuses says why, not only "exit status 1".
func TestEnableTimerCarriesTheSystemctlMessage(t *testing.T) {
	fakeSystemctl(t, `echo "Failed to enable unit: Unit file adminhelper-agent.timer is masked." >&2; exit 1`)

	err := EnableTimer()
	if err == nil || !strings.Contains(err.Error(), "adminhelper-agent.timer is masked.") {
		t.Errorf("EnableTimer = %v, want the message of systemctl in the error", err)
	}
}

// serviceSection returns the directive lines of the [Service] section of unit, without comments and
// without ExecStart, the one line the twins may differ in.
func serviceSection(t *testing.T, unit string) []string {
	t.Helper()
	var lines []string
	in := false
	for _, line := range strings.Split(unit, "\n") {
		line = strings.TrimSpace(line)
		switch {
		case strings.HasPrefix(line, "["):
			in = line == "[Service]"
		case !in || line == "" || strings.HasPrefix(line, "#") || strings.HasPrefix(line, "ExecStart="):
		default:
			lines = append(lines, line)
		}
	}
	return lines
}

// R-1221: the unit deb/rpm ship keeps the agent out of the host's way with the resource caps.
func TestPackagedUnitKeepsTheResourceCaps(t *testing.T) {
	packaged, err := os.ReadFile(filepath.Join("..", "..", "systemd", "adminhelper-agent.service"))
	if err != nil {
		t.Fatal(err)
	}
	for _, caps := range []string{"Nice=19", "IOSchedulingClass=idle", "CPUQuota=50%", "MemoryMax=256M", "OOMPolicy=continue"} {
		if !slices.Contains(serviceSection(t, string(packaged)), caps) {
			t.Errorf("packaged unit lacks %s", caps)
		}
	}
}

// R-2025: the agent runs as root and starts host tools, so its unit takes away what none of them needs
// (module loading, kernel tunables, new namespaces, set-id files). ProtectClock stays out: it implies
// DeviceAllow=char-rtc r, and an explicit DeviceAllow closes every other device to smartctl and
// ipmitool under DevicePolicy=auto.
func TestPackagedUnitKeepsTheSandbox(t *testing.T) {
	packaged, err := os.ReadFile(filepath.Join("..", "..", "systemd", "adminhelper-agent.service"))
	if err != nil {
		t.Fatal(err)
	}
	section := serviceSection(t, string(packaged))
	for _, d := range []string{"ProtectKernelModules=true", "ProtectKernelTunables=true", "RestrictSUIDSGID=true",
		"LockPersonality=true", "RestrictNamespaces=true"} {
		if !slices.Contains(section, d) {
			t.Errorf("packaged unit lacks %s", d)
		}
	}
	for _, line := range section {
		for _, key := range []string{"ProtectClock=", "DeviceAllow=", "DevicePolicy=", "PrivateDevices="} {
			if strings.HasPrefix(line, key) {
				t.Errorf("packaged unit has %s: it would close the devices smartctl and ipmitool read", line)
			}
		}
	}
}

// R-2025: frpc runs a server-driven config, so the unit drops every capability and holds frpc to the
// syscalls of a common service; the mount-based protections stay put only without CAP_SYS_ADMIN.
func TestPackagedFrpcUnitKeepsTheSandbox(t *testing.T) {
	packaged, err := os.ReadFile(filepath.Join("..", "..", "systemd", "frpc.service"))
	if err != nil {
		t.Fatal(err)
	}
	for _, d := range []string{"NoNewPrivileges=true", "ProtectSystem=strict", "ProtectHome=true",
		"CapabilityBoundingSet=", "AmbientCapabilities=", "PrivateDevices=true", "ProtectKernelLogs=true",
		"ProtectHostname=true", "ProtectProc=invisible", "SystemCallArchitectures=native",
		"SystemCallFilter=@system-service", "SystemCallErrorNumber=EPERM",
		"RestrictAddressFamilies=AF_INET AF_INET6"} {
		// The last assignment counts: a later CapabilityBoundingSet=CAP_… adds back to the empty set.
		key, _, _ := strings.Cut(d, "=")
		last := ""
		for _, line := range serviceSection(t, string(packaged)) {
			if strings.HasPrefix(line, key+"=") {
				last = line
			}
		}
		if last != d {
			t.Errorf("frpc.service: last %s is %q, want %q", key, last, d)
		}
	}
}

// R-0707: on Linux the packages and scripts/agent-install.sh set the agent up; service install
// refuses and points there, without a file or a systemctl call.
func TestInstallRefusesAndPointsToThePackages(t *testing.T) {
	called := filepath.Join(t.TempDir(), "called")
	fakeSystemctl(t, "/bin/touch "+called)
	err := Install()
	if err == nil || !strings.Contains(err.Error(), "agent-install.sh") || !strings.Contains(err.Error(), "deb/rpm") {
		t.Fatalf("Install = %v, want a refusal that names the deb/rpm packages and agent-install.sh", err)
	}
	if _, err := os.Stat(called); !os.IsNotExist(err) {
		t.Error("Install called systemctl")
	}
}
