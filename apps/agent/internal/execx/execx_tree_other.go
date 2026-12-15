// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build !windows

package execx

import "os/exec"

// tree is nothing outside Windows: there the process group (ownGroup) carries the kill to the tree.
type tree struct{}

func ownTree(*exec.Cmd) *tree { return &tree{} }

func (*tree) started(*exec.Cmd) {}

func (*tree) close() {}
