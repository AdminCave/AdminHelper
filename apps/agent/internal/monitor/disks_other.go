// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build !freebsd

package monitor

import (
	"sync"
	"time"

	"github.com/shirou/gopsutil/v4/disk"
)

// diskUsageTimeout is how long a run waits for the usage of one mount.
const diskUsageTimeout = 5 * time.Second

// diskCalls indirects the partition list, the usage read and its deadline so tests can hang a mount
// without waiting on a clock.
var diskCalls = struct {
	partitions func(all bool) ([]disk.PartitionStat, error)
	usage      func(path string) (*disk.UsageStat, error)
	deadline   func(mount string) (expired <-chan time.Time, stop func() bool)
}{disk.Partitions, disk.Usage, func(string) (<-chan time.Time, func() bool) {
	t := time.NewTimer(diskUsageTimeout)
	return t.C, t.Stop
}}

// pendingUsage holds the mounts whose usage call has not returned yet. statfs and GetDiskFreeSpaceEx
// have no timeout: on a hung share (an SMB drive whose server is gone) the call never returns, and
// the long-lived Windows service would wait in every later run. Such a mount is left out until its
// call returns, without a second goroutine piling up on it (R-1963).
var pendingUsage sync.Map

func collectDisks() []DiskInfo {
	parts, err := diskCalls.partitions(false)
	if err != nil {
		return nil
	}
	var disks []DiskInfo
	for _, p := range parts {
		if skippedDisk(p, resourceCalls.goos) {
			continue
		}
		usage, ok := diskUsageWithin(p.Mountpoint)
		if !ok || usage.Total == 0 {
			continue
		}
		disks = append(disks, diskInfo(p, usage, resourceCalls.goos))
	}
	return disks
}

// diskUsageWithin reads the usage of mount within diskUsageTimeout. It reports false when the call
// failed, did not return in time, or an earlier call on mount is still pending.
func diskUsageWithin(mount string) (*disk.UsageStat, bool) {
	if _, pending := pendingUsage.LoadOrStore(mount, struct{}{}); pending {
		return nil, false
	}
	type result struct {
		usage *disk.UsageStat
		err   error
	}
	usage := diskCalls.usage
	done := make(chan result, 1)
	go func() {
		u, err := usage(mount)
		pendingUsage.Delete(mount)
		done <- result{u, err}
	}()
	expired, stop := diskCalls.deadline(mount)
	defer stop()
	select {
	case r := <-done:
		return r.usage, r.err == nil
	case <-expired:
		logger.Warnf("disks: usage of %s did not return within %s, left out until it does", mount, diskUsageTimeout)
		return nil, false
	}
}
