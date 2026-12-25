// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux

package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

// debStep is one maintainer script and its arguments, split at blanks. A script with a
// path is read from there, any other from apps/agent/deb/DEBIAN.
type debStep struct{ script, args string }

// releasedPrerm is the upgrade branch of the prerm up to 0.48: it stopped both units,
// the new postinst has to start them again.
const releasedPrerm = `#!/bin/sh
set -e
case "$1" in
    upgrade|failed-upgrade)
        systemctl stop adminhelper-agent.timer 2>/dev/null || true
        systemctl stop frpc.service 2>/dev/null || true
        ;;
esac
`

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
		src := s.script
		if !strings.Contains(src, "/") {
			src = filepath.Join("../../deb/DEBIAN", src)
		}
		data, err := os.ReadFile(src)
		if err != nil {
			t.Fatal(err)
		}
		if bad := unredirectedPaths(string(data)); len(bad) > 0 {
			t.Fatalf("%s names a path the test does not redirect: %q", s.script, bad)
		}
		script := filepath.Join(h.scripts, filepath.Base(s.script))
		body := strings.ReplaceAll(string(data), "/etc/", h.root+"/etc/")
		if err := os.WriteFile(script, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
		cmd := exec.Command("/bin/sh", append([]string{script}, strings.Fields(s.args)...)...)
		cmd.Env = append(os.Environ(), "PATH="+h.path, "AH_SYSTEMCTL_STATE="+h.state, "AH_SYSTEMCTL_ROOT="+h.root)
		out, err := cmd.CombinedOutput()
		if err != nil {
			t.Fatalf("%s %s: %v\n%s", s.script, s.args, err, out)
		}
		if s.script == "postinst" {
			h.checkTimerMessage(t, s.script+" "+s.args, string(out))
		}
		// The guard keeps the failed reload out of the dpkg output, too.
		if strings.Contains(string(out), "has not been booted") {
			t.Errorf("%s %s shows the failed systemctl call:\n%s", s.script, s.args, out)
		}
	}
}

// The orders of Debian Policy, chapter 6.
var (
	debInstall = []debStep{{"preinst", "install"}, {"postinst", "configure"}}
	debUpgrade = []debStep{{"prerm", "upgrade 1.1"}, {"preinst", "upgrade 1.0"}, {"postrm", "upgrade 1.1"},
		{"postinst", "configure 1.0"}}
	debRemove = []debStep{{"prerm", "remove"}, {"postrm", "remove"}}
	debPurge  = []debStep{{"postrm", "purge"}}
	// debReinstall installs again after a remove: dpkg passes the version still in state rc.
	debReinstall = []debStep{{"preinst", "install 1.0"}, {"postinst", "configure 1.0"}}
)

// dpkg runs the maintainer scripts under their own set -e: an unguarded systemctl call
// without systemd as PID 1 (a container, a chroot) fails the whole install or removal
// (R-1670).
func TestDEBMaintainerScriptsPassWithoutSystemd(t *testing.T) {
	t.Setenv("AH_SYSTEMCTL_DOWN", "1")
	for name, steps := range map[string][]debStep{
		"install": debInstall, "upgrade": debUpgrade, "remove": debRemove, "purge": debPurge,
		"reinstall": debReinstall,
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
			if h.freshMarker(t) {
				t.Error("the marker of the first install is left after postinst")
			}
		})
	}
}

func TestDEBUpgradeKeepsBothUnitsRunning(t *testing.T) {
	released := filepath.Join(t.TempDir(), "prerm")
	if err := os.WriteFile(released, []byte(releasedPrerm), 0o600); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct{ name, oldPrerm string }{
		{"from the released package", released}, {"to the same version", "prerm"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			h := newRPMHost(t, true, timerUnit, frpcUnit)
			steps := append([]debStep{{tc.oldPrerm, "upgrade 1.1"}}, debUpgrade[1:]...)
			h.runDEB(t, steps...)
			for _, u := range []string{timerUnit, frpcUnit} {
				if enabled, active := h.unit(u); !enabled || !active {
					t.Errorf("%s after the upgrade: enabled=%v active=%v, want both", u, enabled, active)
				}
			}
		})
	}
}

// prerm upgrade stops nothing: an upgrade that fails before postinst leaves the tunnel up
// (R-2021).
func TestDEBPrermUpgradeStopsNothing(t *testing.T) {
	for _, arg := range []string{"upgrade 1.1", "failed-upgrade 1.1"} {
		t.Run(arg, func(t *testing.T) {
			h := newRPMHost(t, true, timerUnit, frpcUnit)
			h.runDEB(t, debStep{"prerm", arg})
			for _, u := range []string{timerUnit, frpcUnit} {
				if enabled, active := h.unit(u); !enabled || !active {
					t.Errorf("%s after prerm %s: enabled=%v active=%v, want both", u, arg, enabled, active)
				}
			}
		})
	}
}

// An upgrade leaves a unit the admin disabled off (R-2468).
func TestDEBUpgradeLeavesDisabledUnitsOff(t *testing.T) {
	h := newRPMHost(t, true)
	h.runDEB(t, debUpgrade...)
	for _, u := range []string{timerUnit, frpcUnit} {
		if enabled, active := h.unit(u); enabled || active {
			t.Errorf("%s after the upgrade: enabled=%v active=%v, want neither", u, enabled, active)
		}
	}
}

// A unit that runs without being enabled gets onto the new binary and stays not enabled
// (R-2551).
func TestDEBUpgradeRestartsAUnitThatRunsButIsNotEnabled(t *testing.T) {
	h := newRPMHost(t, true)
	h.startedByHand(t, timerUnit, frpcUnit)
	h.runDEB(t, debUpgrade...)
	for _, u := range []string{timerUnit, frpcUnit} {
		if enabled, active := h.unit(u); enabled || !active {
			t.Errorf("%s after the upgrade: enabled=%v active=%v, want only active", u, enabled, active)
		}
		if !slices.Contains(h.lines(t, "starts"), u) {
			t.Errorf("%s not restarted by the upgrade", u)
		}
	}
}

// dpkg calls preinst upgrade over a reinstall whose postinst failed, too: its marker is still
// there, and the timer it never got to enable has to start with the next package.
func TestDEBUpgradeFinishesAReinstallThatBrokeOff(t *testing.T) {
	h := newRPMHost(t, true)
	h.runDEB(t, debReinstall[0])
	h.runDEB(t, debUpgrade...)
	for _, u := range []string{timerUnit, frpcUnit} {
		if enabled, active := h.unit(u); !enabled || !active {
			t.Errorf("%s after the upgrade: enabled=%v active=%v, want both", u, enabled, active)
		}
	}
	if h.freshMarker(t) {
		t.Error("the marker is left after postinst")
	}
}

// postinst configure after a remove carries the old version like an upgrade; the marker of
// preinst install makes it an install that enables both again.
func TestDEBReinstallAfterRemoveStartsBoth(t *testing.T) {
	h := newRPMHost(t, true)
	h.runDEB(t, debInstall...)
	h.runDEB(t, debRemove...)
	h.runDEB(t, debReinstall...)
	for _, u := range []string{timerUnit, frpcUnit} {
		if enabled, active := h.unit(u); !enabled || !active {
			t.Errorf("%s after the reinstall: enabled=%v active=%v, want both", u, enabled, active)
		}
	}
	if h.freshMarker(t) {
		t.Error("the marker of the first install is left after postinst")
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
