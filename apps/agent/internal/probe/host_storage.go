// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package probe

import (
	"context"
	"errors"
	"fmt"
	"io/fs"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// sysBlock is where the kernel lists the block devices; tests point it at a tree of their own.
var sysBlock = "/sys/block"

// mdArrays counts this host's md arrays from sysfs (kernel admin-guide md.rst, "md devices in
// sysfs"), never through mdadm, whose other modes write. degraded counts the arrays that miss a
// device or serve nothing (array_state inactive or broken); faulty_devices the members marked faulty;
// resyncing the arrays a resync, recovery, check, repair or reshape runs on; mismatch_cnt the sum of
// the sectors the last check found differing. A host without sysfs is unsupported, one without
// arrays reports zero.
func mdArrays(_ context.Context) (map[string]any, error) {
	if _, err := os.Stat(sysBlock); err != nil {
		if errors.Is(err, fs.ErrNotExist) {
			return nil, fmt.Errorf("%w: no sysfs, this host has no md arrays", ErrUnsupported)
		}
		return nil, errors.New("md: sysfs cannot be read")
	}
	dirs, err := filepath.Glob(filepath.Join(sysBlock, "md*", "md"))
	if err != nil {
		return nil, err
	}
	var arrays, degraded, faulty, resyncing, mismatches int
	for _, dir := range dirs {
		state, err := mdAttr(dir, "array_state")
		if errors.Is(err, fs.ErrNotExist) {
			continue
		}
		if err != nil {
			return nil, err
		}
		// "clear": the md device exists without an array on it (mdadm --stop, or a node opened before
		// assembly).
		if state == "clear" {
			continue
		}
		arrays++
		// Levels without redundancy (raid0, linear) have no degraded, sync_action or mismatch_cnt.
		missing, err := mdCount(dir, "degraded")
		if err != nil {
			return nil, err
		}
		if missing > 0 || state == "inactive" || state == "broken" {
			degraded++
		}
		switch action, err := mdAttr(dir, "sync_action"); {
		case errors.Is(err, fs.ErrNotExist):
		case err != nil:
			return nil, err
		case action == "resync" || action == "recover" || action == "check" || action == "repair" ||
			action == "reshape":
			resyncing++
		}
		n, err := mdCount(dir, "mismatch_cnt")
		if err != nil {
			return nil, err
		}
		mismatches += n
		members, err := filepath.Glob(filepath.Join(dir, "dev-*", "state"))
		if err != nil {
			return nil, err
		}
		for _, member := range members {
			raw, err := os.ReadFile(member)
			if errors.Is(err, fs.ErrNotExist) {
				continue // the member left the array since the glob
			}
			if err != nil {
				return nil, errors.New("md: a member state cannot be read")
			}
			// A comma-separated list of flags that "may grow" (md.rst).
			for _, flag := range strings.Split(strings.TrimSpace(string(raw)), ",") {
				if flag == "faulty" {
					faulty++
					break
				}
			}
		}
	}
	return map[string]any{
		"arrays": arrays, "degraded": degraded, "faulty_devices": faulty, "resyncing": resyncing,
		"mismatch_cnt": mismatches,
	}, nil
}

// mdAttr is one attribute of the array in dir, trimmed; fs.ErrNotExist when the array has none. The
// error names no device.
func mdAttr(dir, name string) (string, error) {
	raw, err := os.ReadFile(filepath.Join(dir, name))
	if errors.Is(err, fs.ErrNotExist) {
		return "", err
	}
	if err != nil {
		return "", fmt.Errorf("md: %s cannot be read", name)
	}
	return strings.TrimSpace(string(raw)), nil
}

// mdCount is a count attribute of the array in dir, 0 when the array has none.
func mdCount(dir, name string) (int, error) {
	text, err := mdAttr(dir, name)
	if errors.Is(err, fs.ErrNotExist) {
		return 0, nil
	}
	if err != nil {
		return 0, err
	}
	n, err := strconv.Atoi(text)
	if err != nil || n < 0 {
		return 0, fmt.Errorf("md: %s of another form", name)
	}
	return n, nil
}

// dmsetupTimeout caps dmsetup: a status ioctl takes no LVM lock and reads no device, but a pool on a
// hung device can still hold it. A call it ends is a value (busy), not an error.
const dmsetupTimeout = 15 * time.Second

// dmsetupArgs are the fixed arguments of dmsetup: the status of every thin-pool target the kernel has
// mapped. --noflush keeps the pool from committing its metadata for the report, so the call writes
// nothing; unlike lvs it scans no PV, so it wakes no sleeping disk (R-2036).
var dmsetupArgs = []string{"status", "--target", "thin-pool", "--noflush"}

// lvmThin reads the fill levels and the health of this host's active thin pools: how many, the fullest
// data and metadata in percent, how many failed, are read-only, out of data space or need a check, and
// busy when dmsetup did not answer within dmsetupTimeout. No device name leaves it.
func lvmThin(ctx context.Context) (map[string]any, error) {
	out, err := runTool(ctx, dmsetupTimeout, "dmsetup", dmsetupArgs...)
	switch {
	case errors.Is(err, exec.ErrNotFound):
		return nil, fmt.Errorf("%w: dmsetup is not installed", ErrUnsupported)
	case ctx.Err() != nil:
		return nil, ctx.Err()
	case errors.Is(err, context.DeadlineExceeded):
		return map[string]any{"busy": true}, nil
	case err != nil:
		return nil, toolError("dmsetup", err)
	}
	var pools, failed int
	var maxData, maxMeta float64
	for _, line := range strings.Split(string(out), "\n") {
		f, ok := thinPoolStatus(line)
		if !ok {
			continue // "No devices found", or a line of another target
		}
		pools++
		// The status line (Documentation/admin-guide/device-mapper/thin-provisioning.rst): <transaction
		// id> <used>/<total metadata blocks> <used>/<total data blocks> <held root> ro|rw|out_of_data_space
		// [no_]discard_passdown error|queue_if_no_space needs_check|- <metadata low watermark>; a pool
		// failed after device errors says "Fail" alone, and "Error" alone when the kernel cannot read
		// its state (pool_status in drivers/md/dm-thin.c). Older kernels end before needs_check.
		if len(f) == 1 && (f[0] == "Fail" || f[0] == "Error") {
			failed++
			continue
		}
		if len(f) < 7 {
			return nil, errors.New("dmsetup: a thin-pool status of another form")
		}
		meta, err1 := blocksPercent(f[1])
		data, err2 := blocksPercent(f[2])
		if err1 != nil || err2 != nil {
			return nil, errors.New("dmsetup: a block count of another form")
		}
		if f[4] != "rw" || (len(f) > 7 && f[7] == "needs_check") {
			failed++
		}
		maxData, maxMeta = math.Max(maxData, data), math.Max(maxMeta, meta)
	}
	return map[string]any{
		"pools": pools, "max_data_pct": maxData, "max_meta_pct": maxMeta, "failed": failed, "busy": false,
	}, nil
}

// thinPoolStatus is the status fields of a line of dmsetup status for a thin-pool target: what follows
// "<start> <length> thin-pool", with or without the device name before it.
func thinPoolStatus(line string) ([]string, bool) {
	t := strings.Fields(line)
	for i := 2; i < len(t)-1; i++ {
		if t[i] != "thin-pool" {
			continue
		}
		if _, err := strconv.ParseUint(t[i-2], 10, 64); err != nil {
			continue
		}
		if _, err := strconv.ParseUint(t[i-1], 10, 64); err != nil {
			continue
		}
		return t[i+1:], true
	}
	return nil, false
}

// blocksPercent is "<used>/<total>" blocks as a percentage with two decimals, as lvs printed it.
func blocksPercent(text string) (float64, error) {
	u, t, ok := strings.Cut(text, "/")
	used, err1 := strconv.ParseUint(u, 10, 64)
	total, err2 := strconv.ParseUint(t, 10, 64)
	if !ok || err1 != nil || err2 != nil || total == 0 || used > total {
		return 0, errors.New("out of range")
	}
	return math.Round(float64(used)/float64(total)*10000) / 100, nil
}
