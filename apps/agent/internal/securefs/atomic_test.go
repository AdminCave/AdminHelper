// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package securefs

import (
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"testing"
)

// requireOnly fails unless dir holds exactly the entries want, in order.
func requireOnly(t *testing.T, dir string, want ...string) {
	t.Helper()
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	var got []string
	for _, e := range entries {
		got = append(got, e.Name())
	}
	if len(got) != len(want) {
		t.Fatalf("%s holds %v, want %v", dir, got, want)
	}
	for i := range got {
		if got[i] != want[i] {
			t.Fatalf("%s holds %v, want %v", dir, got, want)
		}
	}
}

func requireContent(t *testing.T, path, want string) {
	t.Helper()
	if got, err := os.ReadFile(path); err != nil || string(got) != want {
		t.Fatalf("the content of %s: %q, %v; want %q", path, got, err, want)
	}
}

// The mode bits are a Linux/FreeBSD matter; on Windows the directory's ACL decides.
func requireMode(t *testing.T, path string, want os.FileMode) {
	t.Helper()
	if runtime.GOOS == "windows" {
		return
	}
	info, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	if got := info.Mode().Perm(); got != want {
		t.Fatalf("the mode of %s is %#o, want %#o", path, got, want)
	}
}

func TestWriteFileAtomicCreatesTheFile(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "agent.conf")
	if err := WriteFileAtomic(path, []byte("new"), 0o600); err != nil {
		t.Fatalf("WriteFileAtomic: %v", err)
	}
	requireContent(t, path, "new")
	requireMode(t, path, 0o600)
	requireOnly(t, dir, "agent.conf")
}

// The new file takes perm, not the mode of the file it replaces.
func TestWriteFileAtomicReplacesTheFile(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "hash")
	if err := os.WriteFile(path, []byte("old content, longer"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := WriteFileAtomic(path, []byte("new"), 0o644); err != nil {
		t.Fatalf("WriteFileAtomic: %v", err)
	}
	requireContent(t, path, "new")
	requireMode(t, path, 0o644)
	requireOnly(t, dir, "hash")
}

// A failed replace leaves the old file whole and removes the temp file.
func TestWriteFileAtomicKeepsTheOldFileWhenTheReplaceFails(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "frpc.toml")
	if err := os.WriteFile(path, []byte("old"), 0o600); err != nil {
		t.Fatal(err)
	}
	failed := errors.New("replace failed")
	old := replaceFile
	replaceFile = func(from, _ string) error {
		requireContent(t, from, "new")
		return failed
	}
	t.Cleanup(func() { replaceFile = old })
	if err := WriteFileAtomic(path, []byte("new"), 0o600); !errors.Is(err, failed) {
		t.Fatalf("WriteFileAtomic = %v, want %v", err, failed)
	}
	requireContent(t, path, "old")
	requireOnly(t, dir, "frpc.toml")
}

// Without the directory there is nothing to write into, and nothing is left behind.
func TestWriteFileAtomicFailsWithoutTheDirectory(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "missing", "agent.conf")
	if err := WriteFileAtomic(path, []byte("new"), 0o600); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("WriteFileAtomic = %v, want a missing directory", err)
	}
	requireOnly(t, dir)
}
