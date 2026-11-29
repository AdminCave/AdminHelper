// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package securefs

import (
	"os"
	"path/filepath"
)

// replaceFile moves the finished temp file over the target; tests make it fail.
var replaceFile = replace

// WriteFileAtomic writes data to path so that a crash or a failed write leaves the old file or the
// new one, never a part of either: a temp file of its own in path's directory, synced, given perm
// and handed to the Administrators (OwnByAdministrators, without effect on Linux), then moved over
// path. A failure removes the temp file and leaves path as it was.
func WriteFileAtomic(path string, data []byte, perm os.FileMode) error {
	dir := filepath.Dir(path)
	tmp, err := os.CreateTemp(dir, "."+filepath.Base(path)+".*.tmp")
	if err != nil {
		return err
	}
	name := tmp.Name()
	done := false
	defer func() {
		if !done {
			_ = tmp.Close()
			_ = os.Remove(name)
		}
	}()
	if _, err := tmp.Write(data); err != nil {
		return err
	}
	if err := tmp.Sync(); err != nil {
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Chmod(name, perm); err != nil {
		return err
	}
	if err := OwnByAdministrators(name); err != nil {
		return err
	}
	if err := replaceFile(name, path); err != nil {
		return err
	}
	done = true
	syncDir(dir)
	return nil
}

// syncDir makes the rename in dir durable. Some file systems, and Windows for a directory handle,
// reject the sync; the rename is atomic either way, so a failure only costs the durability.
func syncDir(dir string) {
	d, err := os.Open(dir)
	if err != nil {
		return
	}
	_ = d.Sync()
	_ = d.Close()
}
