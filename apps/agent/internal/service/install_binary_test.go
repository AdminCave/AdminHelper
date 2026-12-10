// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build !windows

package service

import (
	"os"
	"path/filepath"
	"testing"
)

func TestInstallBinaryReplacesTheBinary(t *testing.T) {
	dir := t.TempDir()
	src, dst := filepath.Join(dir, "new"), filepath.Join(dir, "adminhelper-agent")
	mustWriteFile(t, src, "new binary", 0o700)
	mustWriteFile(t, dst, "old binary", 0o755)

	if err := installBinary(src, dst); err != nil {
		t.Fatal(err)
	}
	data, _ := os.ReadFile(dst)
	info, _ := os.Stat(dst)
	if string(data) != "new binary" || info.Mode().Perm() != 0o755 {
		t.Errorf("dst = %q mode %o, want the new binary with mode 755", data, info.Mode().Perm())
	}
	wantOnly(t, dir, "adminhelper-agent", "new")
}

// R-2155: a copy that breaks off (here a source that cannot be read) leaves the old binary as
// it was and no staged file beside it.
func TestInstallBinaryBrokenOffKeepsTheOldBinary(t *testing.T) {
	dir := t.TempDir()
	src, dst := filepath.Join(dir, "unreadable"), filepath.Join(dir, "adminhelper-agent")
	if err := os.Mkdir(src, 0o755); err != nil {
		t.Fatal(err)
	}
	mustWriteFile(t, dst, "old binary", 0o755)

	if err := installBinary(src, dst); err == nil {
		t.Fatal("installBinary from a directory succeeded")
	}
	if data, _ := os.ReadFile(dst); string(data) != "old binary" {
		t.Errorf("dst = %q, want the old binary untouched", data)
	}
	wantOnly(t, dir, "adminhelper-agent", "unreadable")
}

func mustWriteFile(t *testing.T, path, content string, mode os.FileMode) {
	t.Helper()
	if err := os.WriteFile(path, []byte(content), mode); err != nil {
		t.Fatal(err)
	}
}

func wantOnly(t *testing.T, dir string, names ...string) {
	t.Helper()
	entries, _ := os.ReadDir(dir)
	var got []string
	for _, e := range entries {
		got = append(got, e.Name())
	}
	if len(got) != len(names) {
		t.Fatalf("dir holds %v, want %v", got, names)
	}
}
