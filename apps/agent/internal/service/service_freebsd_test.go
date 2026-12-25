// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build freebsd

package service

import (
	"os"
	"path/filepath"
	"testing"
)

// EnableTimer writes the cron table under a dot name, which cron skips, and renames it into
// place with mode 0644, also over a staged file a former run left with another mode.
func TestEnableTimerInstallsTheCronFile(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "cron.d")
	old := cronFile
	cronFile = filepath.Join(dir, "adminhelper")
	t.Cleanup(func() { cronFile = old })
	staged := filepath.Join(dir, ".adminhelper.tmp")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(staged, []byte("stale"), 0o600); err != nil {
		t.Fatal(err)
	}

	if err := EnableTimer(); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(cronFile)
	if err != nil {
		t.Fatal(err)
	}
	if string(data) != cronTable(agentBinary) {
		t.Errorf("cron file = %q, want %q", data, cronTable(agentBinary))
	}
	info, err := os.Stat(cronFile)
	if err != nil {
		t.Fatal(err)
	}
	if mode := info.Mode().Perm(); mode != 0o644 {
		t.Errorf("cron file mode = %o, want 644", mode)
	}
	if _, err := os.Stat(staged); !os.IsNotExist(err) {
		t.Errorf("the staged file is still there: %v", err)
	}
}

// R-2023: uninstall removes the cron file and stops and disables the tunnel's rc.d service.
func TestUninstallSwitchesOffTheTunnel(t *testing.T) {
	dir := t.TempDir()
	oldCron, oldRc, oldSvc := cronFile, frpcRcScript, serviceCommand
	t.Cleanup(func() { cronFile, frpcRcScript, serviceCommand = oldCron, oldRc, oldSvc })
	cronFile = filepath.Join(dir, "adminhelper")
	frpcRcScript = filepath.Join(dir, "adminhelper_frpc")
	serviceCommand = filepath.Join(dir, "service")
	calls := filepath.Join(dir, "calls")
	for path, body := range map[string]string{
		cronFile:       "cron",
		frpcRcScript:   "#!/bin/sh\n",
		serviceCommand: "#!/bin/sh\nprintf '%s\\n' \"$*\" >> '" + calls + "'\n",
	} {
		if err := os.WriteFile(path, []byte(body), 0o755); err != nil {
			t.Fatal(err)
		}
	}

	if err := Uninstall(); err != nil {
		t.Fatalf("Uninstall: %v", err)
	}
	if _, err := os.Stat(cronFile); !os.IsNotExist(err) {
		t.Errorf("the cron file is still there: %v", err)
	}
	got, _ := os.ReadFile(calls)
	if want := "adminhelper_frpc faststop\nadminhelper_frpc disable\n"; string(got) != want {
		t.Errorf("service calls = %q, want %q", got, want)
	}

	// A failed step is an error.
	if err := os.WriteFile(serviceCommand, []byte("#!/bin/sh\nexit 1\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := Uninstall(); err == nil {
		t.Error("Uninstall with a failing service(8) reported success")
	}
}

// Without the tunnel's rc.d script (no pkg install) uninstall only removes the cron file.
func TestUninstallWithoutTheTunnelScript(t *testing.T) {
	dir := t.TempDir()
	oldCron, oldRc, oldSvc := cronFile, frpcRcScript, serviceCommand
	t.Cleanup(func() { cronFile, frpcRcScript, serviceCommand = oldCron, oldRc, oldSvc })
	cronFile = filepath.Join(dir, "adminhelper")
	frpcRcScript = filepath.Join(dir, "adminhelper_frpc")
	serviceCommand = filepath.Join(dir, "service-must-not-run")

	if err := Uninstall(); err != nil {
		t.Fatalf("Uninstall without cron file and rc.d script: %v", err)
	}
}
