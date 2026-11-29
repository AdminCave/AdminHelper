// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package config

import "adminhelper-agent/internal/securefs"

// EnsureDataDir secures dir, a directory of the agent's data, and on Windows the data root
// (MonitorDir) before it (securefs.EnsureDataDir).
func EnsureDataDir(dir string) error {
	return securefs.EnsureDataDir(MonitorDir(), dir)
}

// EnsureLogDir secures the log directory before the logger opens it; Windows only
// (securefs.EnsureLogDir).
func EnsureLogDir() error {
	return securefs.EnsureLogDir(MonitorDir(), LogDir())
}
