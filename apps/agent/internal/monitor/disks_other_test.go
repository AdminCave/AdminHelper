// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build !freebsd

package monitor

import (
	"errors"
	"reflect"
	"sync/atomic"
	"testing"
	"time"

	"github.com/shirou/gopsutil/v4/disk"
)

// stubDisks answers the partition list with the mounts and their usage with usage. No deadline fires
// unless the test sets one, so no test waits on a clock.
func stubDisks(t *testing.T, mounts []string, usage func(path string) (*disk.UsageStat, error)) {
	t.Helper()
	old := diskCalls
	t.Cleanup(func() { diskCalls = old })
	diskCalls.partitions = func(bool) ([]disk.PartitionStat, error) { return extParts(mounts...), nil }
	diskCalls.usage = usage
	diskCalls.deadline = func() (<-chan time.Time, func() bool) {
		return nil, func() bool { return false }
	}
}

func extParts(mounts ...string) []disk.PartitionStat {
	parts := make([]disk.PartitionStat, len(mounts))
	for i, m := range mounts {
		parts[i] = disk.PartitionStat{Mountpoint: m, Fstype: "ext4"}
	}
	return parts
}

func someUsage(path string) (*disk.UsageStat, error) {
	return &disk.UsageStat{Path: path, Total: 100, Used: 40, Free: 60, UsedPercent: 40}, nil
}

func diskMounts(disks []DiskInfo) []string {
	var mounts []string
	for _, d := range disks {
		mounts = append(mounts, d.Mount)
	}
	return mounts
}

func wantMounts(t *testing.T, run string, want ...string) {
	t.Helper()
	if got := diskMounts(collectDisks()); !reflect.DeepEqual(got, want) {
		t.Errorf("%s = %v, want %v", run, got, want)
	}
}

// answersOf reports every answer that is queued; the returned function waits for the one of mount.
func answersOf(t *testing.T) func(mount string) {
	t.Helper()
	queued := make(chan string, 32)
	old := afterAnswer
	afterAnswer = func(m string) { queued <- m }
	t.Cleanup(func() { afterAnswer = old })
	return func(mount string) {
		t.Helper()
		timeout := time.After(30 * time.Second)
		for {
			select {
			case m := <-queued:
				if m == mount {
					return
				}
			case <-timeout:
				t.Fatalf("%s did not answer", mount)
			}
		}
	}
}

func TestCollectDisksLeavesOutAHangingMountUntilItsCallReturns(t *testing.T) {
	waitFor := answersOf(t)
	release := make(chan struct{})
	var asked atomic.Int32
	stubDisks(t, []string{"/data", "/share"}, func(path string) (*disk.UsageStat, error) {
		if path == "/share" && asked.Add(1) == 1 {
			<-release
		}
		return someUsage(path)
	})
	noDeadline := diskCalls.deadline
	// The first deadline is the partition list's and never fires; the second one, for the usage,
	// fires once /data has answered.
	calls := 0
	diskCalls.deadline = func() (<-chan time.Time, func() bool) {
		if calls++; calls != 2 {
			return noDeadline()
		}
		expired := make(chan time.Time)
		go func() {
			waitFor("/data")
			close(expired)
		}()
		return expired, func() bool { return false }
	}

	wantMounts(t, "first run", "/data")
	// The call is still pending: the mount stays out, and the run ends without a deadline.
	wantMounts(t, "second run", "/data")

	// Once the call returns, the mount is measured again.
	close(release)
	waitFor("/share")
	if n := asked.Load(); n != 1 {
		t.Errorf("/share asked %d times while its call hung, want once", n)
	}
	wantMounts(t, "run after the call returned", "/data", "/share")
}

// R-2480: GetVolumeInformation on a network drive whose server is gone hangs the partition list.
func TestCollectDisksDoesNotWaitForAHangingPartitionList(t *testing.T) {
	waitFor := answersOf(t)
	stubDisks(t, nil, someUsage)
	release := make(chan struct{})
	var asked atomic.Int32
	diskCalls.partitions = func(bool) ([]disk.PartitionStat, error) {
		if asked.Add(1) == 1 {
			<-release
		}
		return extParts("/data"), nil
	}
	noDeadline := diskCalls.deadline
	diskCalls.deadline = func() (<-chan time.Time, func() bool) {
		expired := make(chan time.Time)
		close(expired)
		return expired, func() bool { return false }
	}
	wantMounts(t, "first run")
	diskCalls.deadline = noDeadline
	wantMounts(t, "second run")

	close(release)
	waitFor(partitionList)
	if n := asked.Load(); n != 1 {
		t.Errorf("partition list asked %d times while its call hung, want once", n)
	}
	wantMounts(t, "run after the list returned", "/data")
}

func TestCollectDisksLeavesOutAFailedMount(t *testing.T) {
	stubDisks(t, []string{"/data", "/gone", "/empty"}, func(path string) (*disk.UsageStat, error) {
		switch path {
		case "/gone":
			return nil, errors.New("no such file or directory")
		case "/empty":
			return &disk.UsageStat{Path: path}, nil
		}
		return someUsage(path)
	})
	wantMounts(t, "disks", "/data")
	// The failed call returned, so nothing of it is pending.
	diskCalls.usage = someUsage
	wantMounts(t, "disks once /gone is back", "/data", "/gone", "/empty")
}

// R-2480: gopsutil returns the failure of a single Windows drive as the error next to the others.
func TestCollectDisksKeepsTheDrivesNextToAFailedOne(t *testing.T) {
	stubDisks(t, nil, someUsage)
	diskCalls.partitions = func(bool) ([]disk.PartitionStat, error) {
		return extParts("C:", "D:"), errors.New("volume information of E: failed")
	}
	wantMounts(t, "disks", "C:", "D:")

	diskCalls.partitions = func(bool) ([]disk.PartitionStat, error) { return nil, errors.New("no drives") }
	wantMounts(t, "disks without a list")
}

func TestCollectDisksNamesAStackedMountOnceWithItsTopFileSystem(t *testing.T) {
	stubDisks(t, nil, someUsage)
	diskCalls.partitions = func(bool) ([]disk.PartitionStat, error) {
		return []disk.PartitionStat{{Mountpoint: "/mnt", Fstype: "ext4"}, {Mountpoint: "/mnt", Fstype: "xfs"}}, nil
	}
	got := collectDisks()
	if len(got) != 1 || got[0].FSType != "xfs" {
		t.Errorf("disks = %+v, want /mnt once as xfs", got)
	}
}
