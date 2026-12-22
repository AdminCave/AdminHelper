// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux

package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// debStep is one maintainer script and its $1.
type debStep struct{ script, arg string }

// debRedirected is what the test redirects or the scripts may name as it is: /etc/ points into
// the host's root, /dev/null is the real one.
var debRedirected = strings.NewReplacer("/etc/", "", "/dev/null", "")

// unredirectedPaths returns the lines of a script that name an absolute path the test does
// not redirect: such a path would reach the real host (rm -rf, mkdir, chmod) when the
// scripts run. Comment lines (and with them the shebang) are no code.
func unredirectedPaths(script string) []string {
	var lines []string
	for _, line := range strings.Split(script, "\n") {
		if strings.HasPrefix(strings.TrimSpace(line), "#") {
			continue
		}
		if absPath.MatchString(debRedirected.Replace(line)) {
			lines = append(lines, line)
		}
	}
	return lines
}

// runDEB runs the maintainer scripts in order with /bin/sh, the way dpkg does, with /etc/
// pointing into the host's root and systemctl on the stub of packaging_rpm_test.go.
func (h *rpmHost) runDEB(t *testing.T, steps ...debStep) {
	t.Helper()
	for _, s := range steps {
		data, err := os.ReadFile(filepath.Join("../../deb/DEBIAN", s.script))
		if err != nil {
			t.Fatal(err)
		}
		if bad := unredirectedPaths(string(data)); len(bad) > 0 {
			t.Fatalf("%s names a path the test does not redirect: %q", s.script, bad)
		}
		script := filepath.Join(h.scripts, s.script)
		body := strings.ReplaceAll(string(data), "/etc/", h.root+"/etc/")
		if err := os.WriteFile(script, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
		cmd := exec.Command("/bin/sh", script, s.arg)
		cmd.Env = append(os.Environ(), "PATH="+h.path, "AH_SYSTEMCTL_STATE="+h.state)
		out, err := cmd.CombinedOutput()
		if err != nil {
			t.Fatalf("%s %s: %v\n%s", s.script, s.arg, err, out)
		}
		// The guard keeps the failed reload out of the dpkg output, too.
		if strings.Contains(string(out), "has not been booted") {
			t.Errorf("%s %s shows the failed systemctl call:\n%s", s.script, s.arg, out)
		}
	}
}

var (
	debInstall = []debStep{{"postinst", "configure"}}
	debUpgrade = []debStep{{"prerm", "upgrade"}, {"postrm", "upgrade"}, {"postinst", "configure"}}
	debRemove  = []debStep{{"prerm", "remove"}, {"postrm", "remove"}}
	debPurge   = []debStep{{"postrm", "purge"}}
)

// dpkg runs the maintainer scripts under their own set -e: an unguarded systemctl call
// without systemd as PID 1 (a container, a chroot) fails the whole install or removal
// (R-1670).
func TestDEBMaintainerScriptsPassWithoutSystemd(t *testing.T) {
	t.Setenv("AH_SYSTEMCTL_DOWN", "1")
	for name, steps := range map[string][]debStep{
		"install": debInstall, "upgrade": debUpgrade, "remove": debRemove, "purge": debPurge,
	} {
		t.Run(name, func(t *testing.T) {
			newRPMHost(t, true).runDEB(t, steps...)
		})
	}
}

// With systemd up, the same steps leave the units in the state the admin expects. The timer
// runs without a config (it skips quietly); frpc.service only on a provisioned host, so a
// fresh install does not loop on a missing frpc.toml.
func TestDEBInstallStartsTheTimerAndFrpcOnlyWithAConfig(t *testing.T) {
	for _, tc := range []struct {
		name       string
		frpcConfig bool
		wantFrpc   bool
	}{{"without frpc.toml", false, false}, {"with frpc.toml", true, true}} {
		t.Run(tc.name, func(t *testing.T) {
			h := newRPMHost(t, tc.frpcConfig)
			h.runDEB(t, debInstall...)
			if enabled, active := h.unit(timerUnit); !enabled || !active {
				t.Errorf("%s: enabled=%v active=%v, want both", timerUnit, enabled, active)
			}
			if enabled, active := h.unit(frpcUnit); enabled != tc.wantFrpc || active != tc.wantFrpc {
				t.Errorf("%s: enabled=%v active=%v, want both %v", frpcUnit, enabled, active, tc.wantFrpc)
			}
		})
	}
}

func TestDEBUpgradeKeepsBothUnitsRunning(t *testing.T) {
	h := newRPMHost(t, true, timerUnit, frpcUnit)
	h.runDEB(t, debUpgrade...)
	for _, u := range []string{timerUnit, frpcUnit} {
		if enabled, active := h.unit(u); !enabled || !active {
			t.Errorf("%s after the upgrade: enabled=%v active=%v, want both", u, enabled, active)
		}
	}
}

// An upgrade from a package with the units under /etc/systemd/system leaves their
// .wants links pointing nowhere; postinst has to set them anew and start both (R-2152).
func TestDEBUpgradeFromUnitsUnderEtcReenablesBoth(t *testing.T) {
	h := newRPMHost(t, true, timerUnit, frpcUnit)
	h.leaveStale(t, timerUnit, frpcUnit)
	h.runDEB(t, debUpgrade...)
	for _, u := range []string{timerUnit, frpcUnit} {
		if enabled, active := h.unit(u); !enabled || !active || h.stale(u) {
			t.Errorf("%s after the upgrade: enabled=%v active=%v stale link=%v, want enabled, active, no stale link",
				u, enabled, active, h.stale(u))
		}
	}
}

func TestDEBRemoveStopsAndDisablesBothAndPurgeDeletesTheirDirectories(t *testing.T) {
	h := newRPMHost(t, true, timerUnit, frpcUnit)
	h.runDEB(t, debInstall...)
	h.runDEB(t, debRemove...)
	for _, u := range []string{timerUnit, frpcUnit} {
		if enabled, active := h.unit(u); enabled || active {
			t.Errorf("%s after the removal: enabled=%v active=%v, want neither", u, enabled, active)
		}
	}
	for _, d := range []string{"etc/frp", "etc/adminhelper"} {
		if !exists(t, filepath.Join(h.root, d)) {
			t.Errorf("%s is gone after remove, which keeps the configuration", d)
		}
	}
	h.runDEB(t, debPurge...)
	for _, d := range []string{"etc/frp", "etc/adminhelper"} {
		if exists(t, filepath.Join(h.root, d)) {
			t.Errorf("%s is left after purge", d)
		}
	}
}

// The guard has to be able to fail: a path the test does not redirect is found, the
// redirected ones and the shebang are not.
func TestDEBPathGuardFindsAnUnredirectedPath(t *testing.T) {
	for line, want := range map[string]bool{
		"rm -rf /var/lib/x":                         true,
		"mkdir -p /etc/frp/pki && chmod 700 /opt/x": true,
		"rm -rf /etc/frp":                           false,
		"systemctl stop x >/dev/null 2>&1 || true":  false,
		"#!/bin/sh":           false,
		"# rm -rf /var/lib/x": false,
	} {
		if got := len(unredirectedPaths(line)) > 0; got != want {
			t.Errorf("unredirectedPaths(%q) found one = %v, want %v", line, got, want)
		}
	}
}
