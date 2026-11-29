// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows

package securefs

import (
	"errors"
	"os"
	"path/filepath"
	"time"

	"golang.org/x/sys/windows"
)

// replaceWait is how long replace keeps trying; tests shorten it.
var replaceWait = 2 * time.Second

// replace moves the file from, in the directory of path, to path, replacing what is there. os.Rename
// (MoveFileEx) cannot replace a file another handle holds open, even one that shares delete access;
// os.Root.Rename asks for POSIX semantics (FILE_RENAME_POSIX_SEMANTICS), which can, and falls back
// on file systems without them. A process that holds path open without sharing delete access, a
// virus scanner or an indexer, still makes it fail with ERROR_ACCESS_DENIED or
// ERROR_SHARING_VIOLATION until it lets go; replace tries again until replaceWait has passed, the
// way the Go toolchain's robustio does.
func replace(from, path string) error {
	root, err := os.OpenRoot(filepath.Dir(path))
	if err != nil {
		return err
	}
	defer root.Close()
	deadline := time.Now().Add(replaceWait)
	pause := time.Millisecond
	for {
		err = root.Rename(filepath.Base(from), filepath.Base(path))
		if err == nil || !transient(err) ||
			!time.Now().Add(pause).Before(deadline) {
			return err
		}
		time.Sleep(pause)
		pause = min(2*pause, 100*time.Millisecond)
	}
}

func transient(err error) bool {
	return errors.Is(err, windows.ERROR_ACCESS_DENIED) || errors.Is(err, windows.ERROR_SHARING_VIOLATION)
}
