// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build !freebsd

package monitor

import (
	"errors"
	"time"

	"github.com/shirou/gopsutil/v4/disk"
)

// diskCallTimeout is how long a run waits for the partition list, and then for the usage of all
// mounts together.
const diskCallTimeout = 5 * time.Second

// partitionList stands for the partition list among the calls of boundedStats; no mount is named so.
const partitionList = "the partition list"

// diskCalls indirects the partition list, the usage read and their deadline so tests can hang a call
// without waiting on a clock.
var diskCalls = struct {
	partitions func(all bool) ([]disk.PartitionStat, error)
	usage      func(path string) (*disk.UsageStat, error)
	deadline   func() (expired <-chan time.Time, stop func() bool)
}{disk.Partitions, disk.Usage, func() (<-chan time.Time, func() bool) {
	t := time.NewTimer(diskCallTimeout)
	return t.C, t.Stop
}}

var errNoCapacity = errors.New("no capacity")

// collectDisks reads the partitions and their usage, both through boundedStats: statfs,
// GetDiskFreeSpaceEx and GetVolumeInformation have no timeout, and on a hung share (an SMB drive
// whose server is gone) they never return, so the long-lived Windows service would wait in every
// later run (R-1963, R-2480).
func collectDisks() []DiskInfo {
	partitions := diskCalls.partitions
	listed := boundedDisks([]string{partitionList}, func(string) ([]disk.PartitionStat, error) {
		return partitionsOf(partitions)
	})
	if len(listed) == 0 {
		return nil
	}
	goos := resourceCalls.goos
	// Of mounts stacked on one path the last one is the visible one.
	byMount := map[string]disk.PartitionStat{}
	var mounts []string
	for _, p := range listed[0] {
		if !skippedDisk(p, goos) {
			byMount[p.Mountpoint] = p
			mounts = append(mounts, p.Mountpoint)
		}
	}
	usage := diskCalls.usage
	return boundedDisks(uniqueMounts(mounts), func(mount string) (DiskInfo, error) {
		u, err := usage(mount)
		if err != nil {
			return DiskInfo{}, err
		}
		if u.Total == 0 {
			return DiskInfo{}, errNoCapacity
		}
		return diskInfo(byMount[mount], u, goos), nil
	})
}

// partitionsOf keeps the partitions that were read when an error comes next to them. That is how
// gopsutil means to report the failures of single drives on Windows; v4.26 loses them on the way
// and leaves the drive out without an error.
func partitionsOf(partitions func(all bool) ([]disk.PartitionStat, error)) ([]disk.PartitionStat, error) {
	parts, err := partitions(false)
	if err != nil {
		logger.Warnf("disks: partition list incomplete: %v", err)
		if len(parts) == 0 {
			return nil, err
		}
	}
	return parts, nil
}

// boundedDisks is boundedStats with the deadline of diskCalls; it logs a call that did not return.
func boundedDisks[T any](mounts []string, stat func(string) (T, error)) []T {
	expired, stop := diskCalls.deadline()
	defer stop()
	stats, late := boundedStats(mounts, expired, stat)
	for _, mount := range late {
		logger.Warnf("disks: %s did not answer within %s, left out until it does", mount, diskCallTimeout)
	}
	return stats
}
