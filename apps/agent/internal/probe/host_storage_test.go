// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package probe

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

// stubSysBlock points sysBlock at a fresh tree holding files (path below /sys/block → content).
func stubSysBlock(t *testing.T, files map[string]string) {
	t.Helper()
	root := t.TempDir()
	for name, content := range files {
		path := filepath.Join(root, name)
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(content+"\n"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	old := sysBlock
	sysBlock = root
	t.Cleanup(func() { sysBlock = old })
}

func TestMdArraysCountsStatesFaultsAndChecks(t *testing.T) {
	stubSysBlock(t, map[string]string{
		// A healthy raid1 during a check, with mismatches from the last one.
		"md0/md/array_state":    "clean",
		"md0/md/degraded":       "0",
		"md0/md/sync_action":    "check",
		"md0/md/mismatch_cnt":   "128",
		"md0/md/dev-sda1/state": "in_sync",
		"md0/md/dev-sdb1/state": "in_sync,writemostly",
		// A raid5 that lost a member and recovers onto a spare.
		"md1/md/array_state":    "active",
		"md1/md/degraded":       "1",
		"md1/md/sync_action":    "recover",
		"md1/md/mismatch_cnt":   "0",
		"md1/md/dev-sdc1/state": "faulty,write_error",
		"md1/md/dev-sdd1/state": "spare",
		// A raid0: no degraded, no sync_action, no mismatch_cnt.
		"md2/md/array_state":    "clean",
		"md2/md/dev-sde1/state": "in_sync",
		// Not started at boot: it serves nothing.
		"md3/md/array_state": "inactive",
		// A node without an array, and a device that is no md device.
		"md127/md/array_state": "clear",
		"sda/queue/rotational": "1",
	})
	got, err := mdArrays(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]any{"arrays": 4, "degraded": 2, "faulty_devices": 1, "resyncing": 2, "mismatch_cnt": 128}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("md %v, want %v", got, want)
	}
}

func TestMdArraysReportsZeroWithoutArrays(t *testing.T) {
	stubSysBlock(t, map[string]string{"sda/queue/rotational": "1"})
	got, err := mdArrays(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if got["arrays"] != 0 || got["degraded"] != 0 {
		t.Errorf("md %v, want zero arrays", got)
	}
}

func TestMdArraysIsUnsupportedWithoutSysfs(t *testing.T) {
	old := sysBlock
	sysBlock = filepath.Join(t.TempDir(), "absent")
	t.Cleanup(func() { sysBlock = old })
	if _, err := mdArrays(context.Background()); !errors.Is(err, ErrUnsupported) {
		t.Errorf("err %v, want unsupported", err)
	}
}

func TestMdArraysRejectsACountOfAnotherFormWithoutTheDeviceName(t *testing.T) {
	stubSysBlock(t, map[string]string{"md0/md/array_state": "clean", "md0/md/degraded": "one"})
	_, err := mdArrays(context.Background())
	if err == nil || strings.Contains(err.Error(), "md0") {
		t.Errorf("err %v, want an error that names no device", err)
	}
}

var dmsetupCall = append([]string{"dmsetup"}, dmsetupArgs...)

// A thin-pool status line as the kernel writes it (thin-provisioning.rst), behind dmsetup's name.
func poolLine(name, meta, data, mode, check string) string {
	return name + ": 0 209715200 thin-pool 7 " + meta + " " + data + " - " + mode +
		" discard_passdown queue_if_no_space " + check + " 1024\n"
}

func TestLvmThinCountsPoolsAndTheirFill(t *testing.T) {
	calls := stubTools(t, answer{out: poolLine("vg0-pool-tpool", "1204/10000", "163/200", "rw", "-") +
		poolLine("vg1-pool-tpool", "40/100", "500/500", "out_of_data_space", "-") +
		"vg0-thin1: 0 41943040 thin 1048576 41943039\n" +
		"vg0-root: 0 41943040 linear 8:2 2048\n"})
	got, err := lvmThin(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]any{"pools": 2, "max_data_pct": 100.0, "max_meta_pct": 40.0, "failed": 1, "busy": false}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("lvm %v, want %v", got, want)
	}
	if !reflect.DeepEqual(*calls, [][]string{dmsetupCall}) {
		t.Errorf("calls %q, want %q", *calls, dmsetupCall)
	}
}

// Each pool that is not plain rw counts as failed: read-only metadata, out of data space, a pending
// check, "Fail" after device errors or "Error" when the kernel cannot read the pool's state; a
// line without the device name counts as well.
func TestLvmThinCountsEveryUnhealthyMode(t *testing.T) {
	for name, tc := range map[string]struct {
		out    string
		failed int
		data   float64
	}{
		"rw":                {poolLine("p", "1/100", "1/3", "rw", "-"), 0, 33.33},
		"ro":                {poolLine("p", "1/100", "1/3", "ro", "-"), 1, 33.33},
		"out of data space": {poolLine("p", "1/100", "3/3", "out_of_data_space", "-"), 1, 100},
		"needs check":       {poolLine("p", "1/100", "1/3", "rw", "needs_check"), 1, 33.33},
		"fail":              {"vg0-pool-tpool: 0 209715200 thin-pool Fail\n", 1, 0},
		"error":             {"vg0-pool-tpool: 0 209715200 thin-pool Error\n", 1, 0},
		"no name":           {"0 209715200 thin-pool 7 1/100 2/4 - rw discard_passdown queue_if_no_space -\n", 0, 50},
		"older kernel":      {"p: 0 8 thin-pool 7 1/100 2/4 - rw discard_passdown queue_if_no_space\n", 0, 50},
	} {
		stubTools(t, answer{out: tc.out})
		got, err := lvmThin(context.Background())
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		if got["pools"] != 1 || got["failed"] != tc.failed || got["max_data_pct"] != tc.data {
			t.Errorf("%s: lvm %v, want 1 pool, %d failed, %v%% data", name, got, tc.failed, tc.data)
		}
	}
}

func TestLvmThinCountsNoPoolWithoutDevices(t *testing.T) {
	stubTools(t, answer{out: "No devices found\n"})
	got, err := lvmThin(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if got["pools"] != 0 || got["failed"] != 0 {
		t.Errorf("lvm %v, want no pool", got)
	}
}

func TestLvmThinReportsBusyWhenDmsetupTimesOut(t *testing.T) {
	stubTools(t, answer{err: context.DeadlineExceeded})
	got, err := lvmThin(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(got, map[string]any{"busy": true}) {
		t.Errorf("lvm %v, want busy alone", got)
	}
}

func TestLvmThinGivesUpWhenTheProbeEnds(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	stubTools(t, answer{err: context.Canceled})
	if _, err := lvmThin(ctx); !errors.Is(err, context.Canceled) {
		t.Errorf("err %v, want the probe's own end", err)
	}
}

func TestLvmThinIsUnsupportedWithoutDmsetup(t *testing.T) {
	stubTools(t, answer{err: exec.ErrNotFound})
	if _, err := lvmThin(context.Background()); !errors.Is(err, ErrUnsupported) {
		t.Errorf("err %v, want unsupported", err)
	}
}

// A status of another form is an error that names no device.
func TestLvmThinRejectsAStatusOfAnotherForm(t *testing.T) {
	for name, out := range map[string]string{
		"too few fields":  "secret-pool: 0 8 thin-pool 7 1/100 2/4 - rw\n",
		"used over total": poolLine("secret-pool", "1/100", "5/4", "rw", "-"),
		"zero total":      poolLine("secret-pool", "1/0", "2/4", "rw", "-"),
		"no slash":        poolLine("secret-pool", "1/100", "24", "rw", "-"),
		"not a number":    poolLine("secret-pool", "x/100", "2/4", "rw", "-"),
	} {
		stubTools(t, answer{out: out})
		if _, err := lvmThin(context.Background()); err == nil || strings.Contains(err.Error(), "secret") {
			t.Errorf("%s: err %v, want an error that names no device", name, err)
		}
	}
}

func TestTheHostSensorRunsDmsetupUnderItsOwnTimeout(t *testing.T) {
	var got time.Duration
	old := runTool
	runTool = func(_ context.Context, timeout time.Duration, name string, args ...string) ([]byte, error) {
		checkAllowed(t, name, args)
		got = timeout
		return []byte("No devices found\n"), nil
	}
	t.Cleanup(func() { runTool = old })
	if _, err := lvmThin(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got != dmsetupTimeout {
		t.Errorf("timeout %s, want %s", got, dmsetupTimeout)
	}
}
