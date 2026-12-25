// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows

package selfupdate

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/svc"
	"golang.org/x/sys/windows/svc/mgr"

	"adminhelper-agent/internal/securefs"
	"adminhelper-agent/internal/service"
)

// The service the agent registers (service_windows.go serviceName).
const chainServiceName = "AdminHelper-Agent"

// R-2026: the self-update chain end to end against the real service control manager: the
// installed service, the update helper started from the stage, the swap, the health marker of
// the new service and the rollback. Only the signed fetch and the service starting the helper
// itself are left out: the test has no release key, so it starts the helper as the service
// would. The binaries are built with the tag e2e, which shortens the health wait
// (e2e_windows.go) and lets a release fail every cycle (cmd/adminhelper-agent/e2e.go).
//
// It needs an elevated prompt, as the CI job agent-windows has, and a host without the agent:
// it installs the real service and removes it afterwards.
func TestSelfUpdateChainEndToEnd(t *testing.T) {
	if !windows.GetCurrentProcessToken().IsElevated() {
		t.Fatal("needs an elevated prompt: it registers the agent service (CI agent-windows runs elevated)")
	}
	progDir, err := service.ProgramDir()
	if err != nil {
		t.Fatal(err)
	}
	pd, err := windows.KnownFolderPath(windows.FOLDERID_ProgramData, 0)
	if err != nil {
		t.Fatal(err)
	}
	// The data directory too: a config left there by an uninstall without --purge would let the
	// test's service talk to a real server.
	for _, dir := range []string{progDir, filepath.Join(pd, "AdminHelper")} {
		if _, err := os.Stat(dir); err == nil {
			t.Fatalf("%s exists: run this test only on a host without the agent", dir)
		}
	}
	m, err := mgr.Connect()
	if err != nil {
		t.Fatal(err)
	}
	defer m.Disconnect()
	if s, err := m.OpenService(chainServiceName); err == nil {
		s.Close()
		t.Fatalf("the service %s exists: run this test only on a host without the agent", chainServiceName)
	}

	bin := t.TempDir()
	old := buildAgent(t, filepath.Join(bin, "old", AgentFile), "1.0.0", false)
	t.Cleanup(func() {
		if out, err := exec.Command(old, "service", "uninstall", "--purge").CombinedOutput(); err != nil {
			t.Logf("service uninstall --purge: %v\n%s", err, out)
		}
	})
	run(t, 2*time.Minute, old, "service", "install")
	installed := filepath.Join(progDir, AgentFile)
	waitRunning(t, m)
	wantVersion(t, installed, "1.0.0")

	update := filepath.Join(progDir, updateDirName)
	if err := securefs.EnsureSecureDir(update); err != nil {
		t.Fatal(err)
	}
	stage := filepath.Join(update, stageDirName)
	if err := securefs.EnsureSecureDir(stage); err != nil {
		t.Fatal(err)
	}
	staged := filepath.Join(stage, AgentFile)

	// A good release: the helper swaps it in and keeps it once its service finished a cycle.
	buildAgent(t, staged, "1.0.1", false)
	run(t, 5*time.Minute, staged, "self-update-apply", "1.0.1")
	waitRunning(t, m)
	wantVersion(t, installed, "1.0.1")
	if b, err := os.ReadFile(filepath.Join(update, healthyFile)); err != nil || strings.TrimSpace(string(b)) != "1.0.1" {
		t.Fatalf("health marker = %q (%v), want 1.0.1", b, err)
	}

	// A release whose every cycle fails: the helper waits in vain, restores 1.0.1 and remembers
	// 1.0.2 as failed.
	buildAgent(t, staged, "1.0.2", true)
	out, err := runErr(5*time.Minute, staged, "self-update-apply", "1.0.2")
	// "finished no cycle in time": the health gate rolled back, not a failed install of 1.0.2.
	if err == nil || !strings.Contains(out, "rolled back") || !strings.Contains(out, "finished no cycle in time") {
		t.Fatalf("self-update-apply 1.0.2 = %v, want a rollback; output:\n%s", err, out)
	}
	waitRunning(t, m)
	wantVersion(t, installed, "1.0.1")
	if b, err := os.ReadFile(filepath.Join(update, failedFile)); err != nil || strings.TrimSpace(string(b)) != "1.0.2" {
		t.Fatalf("failed marker = %q (%v), want 1.0.2", b, err)
	}
}

// buildAgent builds the agent of version with the tag e2e to dst; broken makes every cycle fail.
func buildAgent(t *testing.T, dst, version string, broken bool) string {
	t.Helper()
	ldflags := "-X main.version=" + version
	if broken {
		ldflags += " -X main.e2eBrokenCycle=yes"
	}
	run(t, 5*time.Minute, "go", "build", "-tags", "e2e", "-ldflags", ldflags, "-o", dst,
		"adminhelper-agent/cmd/adminhelper-agent")
	return dst
}

func run(t *testing.T, timeout time.Duration, name string, args ...string) {
	t.Helper()
	if out, err := runErr(timeout, name, args...); err != nil {
		t.Fatalf("%s %s: %v\n%s", name, strings.Join(args, " "), err, out)
	}
}

func runErr(timeout time.Duration, name string, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	out, err := exec.CommandContext(ctx, name, args...).CombinedOutput()
	return string(out), err
}

// waitRunning waits until the agent service reports Running.
func waitRunning(t *testing.T, m *mgr.Mgr) {
	t.Helper()
	s, err := m.OpenService(chainServiceName)
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	deadline := time.Now().Add(2 * time.Minute)
	for {
		st, err := s.Query()
		if err == nil && st.State == svc.Running {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("the service did not run within 2 min: state %v, %v", st.State, err)
		}
		time.Sleep(time.Second)
	}
}

func wantVersion(t *testing.T, exe, want string) {
	t.Helper()
	out, err := runErr(time.Minute, exe, "version")
	if err != nil || strings.TrimSpace(out) != "adminhelper-agent "+want {
		t.Fatalf("%s version = %q (%v), want %s", exe, out, err, want)
	}
}
