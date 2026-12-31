// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package diagnostics

import (
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

func TestRedactConfigLine(t *testing.T) {
	cases := map[string]bool{ // input -> should be redacted
		"API_KEY=topsecret":       true,
		"MONITOR_API_KEY=abc123":  true,
		"AUTH_TOKEN=xyz789":       true,
		"SECRET=zzz":              true,
		"MONITOR_URL=https://x.y": false,
		"SERVER_ID=srv-1":         false,
		"a line without equals":   false,
	}
	for in, shouldRedact := range cases {
		out := redactConfigLine(in)
		redacted := strings.Contains(out, "<redacted>")
		if redacted != shouldRedact {
			t.Errorf("redactConfigLine(%q) = %q; redacted=%v want %v", in, out, redacted, shouldRedact)
		}
		if !shouldRedact && out != in {
			t.Errorf("redactConfigLine(%q) altered a non-secret line: %q", in, out)
		}
	}
}

func TestRedactGeneric(t *testing.T) {
	in := "Authorization: Bearer abcdef123456 key adminhelper_prov_aBcD-eFgH_1234 jwt eyJhbGciOiJI.eyJzdWIiOiJ.sigpart"
	out := redactGeneric(in)

	for _, leak := range []string{"abcdef123456", "aBcD-eFgH_1234"} {
		if strings.Contains(out, leak) {
			t.Errorf("token survived redaction: %q in %q", leak, out)
		}
	}
	for _, want := range []string{"Bearer <redacted>", "adminhelper_prov_<redacted>", "<redacted-jwt>"} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q in %q", want, out)
		}
	}
}

func TestTailFile(t *testing.T) {
	dir := t.TempDir()

	// Missing file: a "(log not available…)" note, not a crash (6.97).
	if got := tailFile(filepath.Join(dir, "nope.log"), 5); !strings.Contains(got, "log not available") {
		t.Errorf("missing file: got %q", got)
	}

	path := filepath.Join(dir, "log")
	write := func(s string) {
		if err := os.WriteFile(path, []byte(s), 0o644); err != nil {
			t.Fatal(err)
		}
	}

	// Fewer lines than n: all lines, exactly one trailing newline.
	write("a\nb\nc\n")
	if got := tailFile(path, 5); got != "a\nb\nc\n" {
		t.Errorf("fewer than n: got %q", got)
	}
	// Exactly n lines: unchanged.
	if got := tailFile(path, 3); got != "a\nb\nc\n" {
		t.Errorf("exactly n: got %q", got)
	}
	// More lines than n: only the last n (off-by-one guard).
	write("a\nb\nc\nd\ne\n")
	if got := tailFile(path, 2); got != "d\ne\n" {
		t.Errorf("more than n: got %q, want %q", got, "d\ne\n")
	}
	// No trailing newline in the source: still one trailing newline out.
	write("x\ny")
	if got := tailFile(path, 5); got != "x\ny\n" {
		t.Errorf("no trailing newline: got %q, want %q", got, "x\ny\n")
	}
}

// TestDiagnosticsReportIsANewFile plants an entry at every report name a fixed
// scheme (prefix + UTC second) could pick during the run: on Linux a symlink to
// a file outside the temp dir, on Windows a file. The report must land in a new
// file of its own and leave all of them untouched.
func TestDiagnosticsReportIsANewFile(t *testing.T) {
	tmp := t.TempDir()
	if runtime.GOOS == "windows" {
		t.Setenv("TMP", tmp)
	} else {
		t.Setenv("TMPDIR", tmp)
	}
	t.Setenv("ADMINHELPER_MONITOR_DIR", t.TempDir())
	t.Setenv("ADMINHELPER_FRP_DIR", t.TempDir())
	t.Setenv("ADMINHELPER_LOG_DIR", t.TempDir())

	const prefix = "adminhelper-agent-diagnostics-"
	const planted = "planted content\n"
	outside := t.TempDir()
	plantedNames := map[string]bool{}
	var keep []string // files whose content must not change
	now := time.Now().UTC()
	for i := -1; i <= 10; i++ {
		name := prefix + now.Add(time.Duration(i)*time.Second).Format("20060102T150405Z") + ".txt"
		plantedNames[name] = true
		at := filepath.Join(tmp, name)
		if runtime.GOOS == "windows" {
			if err := os.WriteFile(at, []byte(planted), 0o644); err != nil {
				t.Fatal(err)
			}
			keep = append(keep, at)
			continue
		}
		target := filepath.Join(outside, name)
		if err := os.WriteFile(target, []byte(planted), 0o644); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(target, at); err != nil {
			t.Fatal(err)
		}
		keep = append(keep, target)
	}

	if err := Run("test"); err != nil {
		t.Fatalf("Run: %v", err)
	}

	for _, p := range keep {
		got, err := os.ReadFile(p)
		if err != nil {
			t.Fatalf("planted %s: %v", p, err)
		}
		if string(got) != planted {
			t.Errorf("planted %s was overwritten (%d bytes now)", p, len(got))
		}
	}

	entries, err := os.ReadDir(tmp)
	if err != nil {
		t.Fatal(err)
	}
	var fresh []string
	for _, e := range entries {
		if strings.HasPrefix(e.Name(), prefix) && !plantedNames[e.Name()] {
			fresh = append(fresh, e.Name())
		}
	}
	if len(fresh) != 1 {
		t.Fatalf("want exactly one new report in %s, got %v", tmp, fresh)
	}
	out := filepath.Join(tmp, fresh[0])
	info, err := os.Lstat(out)
	if err != nil {
		t.Fatal(err)
	}
	if !info.Mode().IsRegular() {
		t.Fatalf("report %s is not a regular file: %v", out, info.Mode())
	}
	if runtime.GOOS != "windows" && info.Mode().Perm() != 0o600 {
		t.Errorf("report mode = %v, want 0600", info.Mode().Perm())
	}
	data, err := os.ReadFile(out)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(data), "AdminHelper agent diagnostics") {
		t.Errorf("report %s lacks the header line: %q", out, data)
	}
}

// A report that cannot be written is an error, and the half-written file does not stay in
// the shared temp dir.
func TestDiagnosticsFailedWriteLeavesNoFile(t *testing.T) {
	tmp := t.TempDir()
	if runtime.GOOS == "windows" {
		t.Setenv("TMP", tmp)
	} else {
		t.Setenv("TMPDIR", tmp)
	}
	t.Setenv("ADMINHELPER_MONITOR_DIR", t.TempDir())
	t.Setenv("ADMINHELPER_FRP_DIR", t.TempDir())
	t.Setenv("ADMINHELPER_LOG_DIR", t.TempDir())
	full := errors.New("no space left on device")
	orig := writeReport
	writeReport = func(f *os.File, report string) error {
		if err := orig(f, report[:len(report)/2]); err != nil {
			t.Fatal(err)
		}
		return full
	}
	t.Cleanup(func() { writeReport = orig })

	if err := Run("test"); !errors.Is(err, full) {
		t.Errorf("Run = %v, want the write error", err)
	}
	left, err := os.ReadDir(tmp)
	if err != nil {
		t.Fatal(err)
	}
	if len(left) != 0 {
		t.Errorf("the temp dir holds %v after the failed write, want nothing", left)
	}
}
