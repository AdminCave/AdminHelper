// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build linux || freebsd

package securefs

import "os"

// replace moves the file from to path, replacing what is there.
func replace(from, path string) error {
	return os.Rename(from, path)
}
