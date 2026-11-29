// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Package securefs keeps the agent's secret-bearing directories and files to the agent: on
// Windows owned by the Administrators, with SYSTEM and the Administrators alone in the ACL.
package securefs

// EnsureSecureDir(dir string) error is defined in securefs_unix.go and
// securefs_windows.go: it creates a secret-bearing directory before its first use
// and restricts it to the agent.

// The well-known SIDs of LocalSystem and of the built-in Administrators group.
const (
	systemSID         = "S-1-5-18"
	administratorsSID = "S-1-5-32-544"
)

// TrustedOwner reports whether an existing directory or lock file whose owner is the SID sid
// (string form) is one the agent keeps. Only Windows asks: the agent runs as LocalSystem
// there and creates its directories and files owned by the Administrators, so one with any
// other owner is not one the agent created.
func TrustedOwner(sid string) bool {
	return sid == systemSID || sid == administratorsSID
}
