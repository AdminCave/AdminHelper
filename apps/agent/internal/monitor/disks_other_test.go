// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build !freebsd

package monitor

import (
	"errors"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/shirou/gopsutil/v4/disk"
)

// stubDisks lists the mounts and answers their usage through usage. The deadline of a mount expires at
// once while expire says so for it and never otherwise, so no test waits on a clock.
func stubDisks(t *testing.T, mounts []string, usage func(path string) (*disk.UsageStat, error), expire func(mount string) bool) {
	t.Helper()
	old := diskCalls
	t.Cleanup(func() { diskCalls = old })
	diskCalls.partitions = func(bool) ([]disk.PartitionStat, error) {
		parts := make([]disk.PartitionStat, len(mounts))
		for i, m := range mounts {
			parts[i] = disk.PartitionStat{Mountpoint: m, Fstype: "ext4"}
		}
		return parts, nil
	}
	diskCalls.usage = usage
	diskCalls.deadline = func(mount string) (<-chan time.Time, func() bool) {
		if expire(mount) {
			expired := make(chan time.Time)
			close(expired)
			return expired, func() bool { return false }
		}
		return nil, func() bool { return false }
	}
}

func diskMounts(disks []DiskInfo) []string {
	mounts := make([]string, len(disks))
	for i, d := range disks {
		mounts[i] = d.Mount
	}
	return mounts
}

func TestCollectDisksLeavesOutAHangingMountUntilItsCallReturns(t *testing.T) {
	release := make(chan struct{})
	var released atomic.Bool
	var mu sync.Mutex
	calls := map[string]int{}
	hanging := make(chan struct{})
	stubDisks(t, []string{"/data", "/share"}, func(path string) (*disk.UsageStat, error) {
		mu.Lock()
		calls[path]++
		hang := path == "/share" && calls[path] == 1
		mu.Unlock()
		if hang {
			close(hanging)
			<-release
		}
		return &disk.UsageStat{Path: path, Total: 100, Used: 40, Free: 60, UsedPercent: 40}, nil
	}, func(mount string) bool { return mount == "/share" && !released.Load() })
	var once sync.Once
	t.Cleanup(func() { once.Do(func() { close(release) }) })

	if got := diskMounts(collectDisks()); len(got) != 1 || got[0] != "/data" {
		t.Fatalf("first run = %v, want only /data", got)
	}
	// The expired deadline may win before the goroutine has made the call.
	select {
	case <-hanging:
	case <-time.After(30 * time.Second):
		t.Fatal("the call on /share never started")
	}
	// The call is still pending: the mount stays out and no second call starts on it.
	if got := diskMounts(collectDisks()); len(got) != 1 || got[0] != "/data" {
		t.Errorf("second run = %v, want only /data", got)
	}
	mu.Lock()
	if n := calls["/share"]; n != 1 {
		t.Errorf("/share asked %d times while its call hung, want once", n)
	}
	mu.Unlock()

	// Once the call returns, the mount is measured again.
	released.Store(true)
	once.Do(func() { close(release) })
	deadline := time.Now().Add(30 * time.Second)
	for {
		if _, pending := pendingUsage.Load("/share"); !pending {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("/share still pending after its call returned")
		}
		time.Sleep(5 * time.Millisecond)
	}
	if got := diskMounts(collectDisks()); len(got) != 2 || got[0] != "/data" || got[1] != "/share" {
		t.Errorf("run after the call returned = %v, want /data and /share", got)
	}
}

func TestCollectDisksLeavesOutAFailedMount(t *testing.T) {
	stubDisks(t, []string{"/data", "/gone"}, func(path string) (*disk.UsageStat, error) {
		if path == "/gone" {
			return nil, errors.New("no such file or directory")
		}
		return &disk.UsageStat{Path: path, Total: 100, Used: 40, Free: 60, UsedPercent: 40}, nil
	}, func(string) bool { return false })
	if got := diskMounts(collectDisks()); len(got) != 1 || got[0] != "/data" {
		t.Errorf("disks = %v, want only /data", got)
	}
	if _, pending := pendingUsage.Load("/gone"); pending {
		t.Error("/gone stays pending after its call returned")
	}
}
