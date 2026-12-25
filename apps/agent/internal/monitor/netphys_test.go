// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package monitor

import (
	"os"
	"path/filepath"
	"testing"
)

func TestSumAdaptersCountsANetCardOnce(t *testing.T) {
	rx, tx, n := sumAdapters([]adapterBytes{
		{"synthetic+vf", 5_000, 1_900},
		{"synthetic+vf", 4_990, 2_000},
		{"second card", 100, 10},
		{"", 7, 1}, // adapters without an address are cards of their own
		{"", 7, 1},
	})
	if rx != 5_114 || tx != 2_012 || n != 4 {
		t.Errorf("sumAdapters = %d received, %d sent, %d cards, want 5114, 2012, 4", rx, tx, n)
	}
	if rx, tx, n := sumAdapters(nil); rx != 0 || tx != 0 || n != 0 {
		t.Errorf("sumAdapters without adapters = %d, %d, %d, want zeros", rx, tx, n)
	}
}

func TestLinuxNetCountsTheMasterDeviceNotItsVirtualFunction(t *testing.T) {
	root := t.TempDir()
	for name, files := range map[string][]string{
		"eth0":  {"device"}, // hv_netvsc
		"enP1":  {"device"}, // its virtual function
		"eno1":  {"device"}, // a NIC in a bond
		"eno2":  {"device"}, // a NIC alone
		"bond0": {},
	} {
		for _, f := range append(files, "") {
			if err := os.MkdirAll(filepath.Join(root, name, f), 0o755); err != nil {
				t.Fatal(err)
			}
		}
	}
	for name, master := range map[string]string{"enP1": "eth0", "eno1": "bond0"} {
		if err := os.Symlink("../"+master, filepath.Join(root, name, "master")); err != nil {
			t.Skipf("no symlinks here: %v", err)
		}
	}
	for name, want := range map[string]bool{"eth0": true, "enP1": false, "eno1": true, "eno2": true, "bond0": false, "gone": false} {
		if got := countsAsNIC(root, name); got != want {
			t.Errorf("countsAsNIC(%s) = %v, want %v", name, got, want)
		}
	}
}
