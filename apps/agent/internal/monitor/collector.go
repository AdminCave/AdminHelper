// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package monitor

import (
	"math"
	stdnet "net"
	"os"
	"runtime"
	"strings"
	"time"

	"github.com/shirou/gopsutil/v4/cpu"
	"github.com/shirou/gopsutil/v4/disk"
	"github.com/shirou/gopsutil/v4/host"
	"github.com/shirou/gopsutil/v4/load"
	"github.com/shirou/gopsutil/v4/mem"
	gnet "github.com/shirou/gopsutil/v4/net"

	"adminhelper-agent/internal/probe"
)

// Filesystem types to skip (Linux and FreeBSD; Windows ignores these). On FreeBSD the pseudo
// filesystems and nullfs, whose mounts show a directory of another filesystem again (jails).
var skipFSTypes = map[string]bool{
	"squashfs": true, "tmpfs": true, "devtmpfs": true, "overlay": true,
	"proc": true, "sysfs": true, "devpts": true, "cgroup": true,
	"cgroup2": true, "pstore": true, "bpf": true, "debugfs": true,
	"tracefs": true, "securityfs": true, "configfs": true, "fusectl": true,
	"mqueue": true, "hugetlbfs": true, "autofs": true, "binfmt_misc": true,
	"efivarfs": true, "fuse.lxcfs": true,
	"devfs": true, "fdescfs": true, "procfs": true, "linprocfs": true,
	"linsysfs": true, "nullfs": true,
}

// Mount prefixes to skip (Linux-specific).
var skipMountPrefixes = []string{"/sys", "/proc", "/dev/", "/run/snapd", "/snap"}

// cpuSampleInterval is a variable so tests can skip the 1s blocking CPU sample.
var cpuSampleInterval = 1 * time.Second

// cpuStateMaxAge bounds the window collectCPUSince averages over: older CPU times (agent stopped,
// pushes failing) say little about the last minutes, so the 1s sample is taken instead.
const cpuStateMaxAge = 15 * time.Minute

// cpuCalls indirects gopsutil's CPU reads so tests can drive the average and observe the fallback
// sample without depending on the host (same reason as hostFactsCalls, 6.18).
var cpuCalls = struct {
	times   func(percpu bool) ([]cpu.TimesStat, error)
	percent func(interval time.Duration, percpu bool) ([]float64, error)
}{cpu.Times, cpu.Percent}

func collectCPU() float64 {
	percents, err := cpuCalls.percent(cpuSampleInterval, false)
	if err != nil || len(percents) == 0 {
		return 0
	}
	return round1(percents[0])
}

// collectCPUSince reports the CPU share since prev, the sample the last successful push saved, and
// returns the current sample for the next run (nil if the CPU times are unreadable). Without a usable
// prev it takes the 1s sample.
func collectCPUSince(prev *cpuSample, now time.Time) (float64, *cpuSample) {
	times, err := cpuCalls.times(false)
	if err != nil || len(times) == 0 {
		return collectCPU(), nil
	}
	total, busy := cpuBusyTimes(times[0])
	cur := &cpuSample{Unix: now.Unix(), Total: total, Busy: busy, Iowait: times[0].Iowait}
	if percent, ok := cpuPercentSince(prev, *cur); ok {
		return round1(percent), cur
	}
	return collectCPU(), cur
}

// cpuBusyTimes sums t as gopsutil's getAllBusy does for cpu.Percent (v4.26.10 cpu/cpu.go:106-116, not
// exported): the total leaves out the guest times on Linux, busy is the total without idle and iowait.
// Total() is not used, gopsutil marks it as internal.
func cpuBusyTimes(t cpu.TimesStat) (total, busy float64) {
	total = t.User + t.System + t.Idle + t.Nice + t.Iowait + t.Irq + t.Softirq + t.Steal + t.Guest + t.GuestNice
	if runtime.GOOS == "linux" {
		total -= t.Guest + t.GuestNice
	}
	return total, total - t.Idle - t.Iowait
}

// cpuPercentSince is gopsutil's calculateBusy (cpu/cpu.go:118-129) between two saved samples, limited
// to 0-100. ok is false when prev cannot open the window (cpuWindowOpen).
func cpuPercentSince(prev *cpuSample, cur cpuSample) (float64, bool) {
	if !cpuWindowOpen(prev, cur) {
		return 0, false
	}
	return math.Min(100, math.Max(0, (cur.Busy-prev.Busy)/(cur.Total-prev.Total)*100)), true
}

// cpuWindowOpen says whether prev and cur open a window to measure the CPU in: not when prev is
// missing, older than cpuStateMaxAge, from the future (clock set back) or with a total that did not
// grow (reboot), where calculateBusy would say 100.
func cpuWindowOpen(prev *cpuSample, cur cpuSample) bool {
	if prev == nil {
		return false
	}
	age := cur.Unix - prev.Unix
	return age >= 0 && age <= int64(cpuStateMaxAge/time.Second) && cur.Total > prev.Total
}

// MemoryUsage is the resources block's memory share and sizes.
type MemoryUsage struct {
	MemoryPercent float64 `json:"memory_percent"`
	MemoryTotalMB int     `json:"memory_total_mb"`
	MemoryUsedMB  int     `json:"memory_used_mb"`
}

// collectMemory reports the memory as gopsutil reads it (used = total - available), less the ZFS ARC
// above c_min outside a container: gopsutil counts the ARC as used, though the kernel shrinks it to
// c_min under pressure, so a ZFS host would sit at the memory threshold from its cache alone
// (R-1760). In a container arcstats is the host's ARC, the total the container's limit. The figure
// is therefore lower than "used" in free(1) on a ZFS host.
func collectMemory() *MemoryUsage {
	v, err := resourceCalls.vmem()
	if err != nil || v.Total == 0 {
		return nil
	}
	used, pct := v.Used, v.UsedPercent
	// Only a host with an ARC gets a figure of its own: elsewhere UsedPercent stays as gopsutil
	// reads it, on Windows dwMemoryLoad, which is not Used/Total.
	if arc := resourceCalls.arc(); arc > 0 && !inContainer() {
		used -= min(used, arc)
		pct = float64(used) / float64(v.Total) * 100
	}
	return &MemoryUsage{
		MemoryPercent: round1(pct),
		MemoryTotalMB: int(v.Total / 1024 / 1024),
		MemoryUsedMB:  int(used / 1024 / 1024),
	}
}

// LoadAverage is the resources block's load averages.
type LoadAverage struct {
	Load1m  float64 `json:"load_1m"`
	Load5m  float64 `json:"load_5m"`
	Load15m float64 `json:"load_15m"`
}

func collectLoad() *LoadAverage {
	if runtime.GOOS == "windows" {
		return nil
	}
	avg, err := load.Avg()
	if err != nil {
		return nil
	}
	return &LoadAverage{Load1m: round2(avg.Load1), Load5m: round2(avg.Load5), Load15m: round2(avg.Load15)}
}

// resourceCalls indirects the swap and CPU count reads and the OS so tests can drive every path, the
// Windows branch included, without depending on the host (same reason as hostFactsCalls, 6.18).
var resourceCalls = struct {
	goos     string
	swap     func() (*mem.SwapMemoryStat, error)
	counts   func(logical bool) (int, error)
	netIO    func(pernic bool) ([]gnet.IOCountersStat, error)
	loopback func() (map[string]bool, error)
	device   func(name string) bool
	hwNet    func() (rx, tx uint64, n int, err error)
	// arc is the ZFS ARC the kernel gives back under memory pressure (arcReclaimable).
	arc  func() uint64
	vmem func() (*mem.VirtualMemoryStat, error)
}{runtime.GOOS, mem.SwapMemory, cpu.Counts, gnet.IOCounters, loopbackNames, hasNetDevice, hardwareNetTotals, arcReclaimable, mem.VirtualMemory}

// loopbackNames are the interfaces flagged loopback. gopsutil names its counters like the standard
// library on Windows and like /proc/net/dev on Linux, both the names net.Interfaces returns.
func loopbackNames() (map[string]bool, error) {
	ifs, err := stdnet.Interfaces()
	if err != nil {
		return nil, err
	}
	out := map[string]bool{}
	for _, i := range ifs {
		if i.Flags&stdnet.FlagLoopback != 0 {
			out[i.Name] = true
		}
	}
	return out, nil
}

// hasNetDevice is true for a Linux interface backed by a device (NIC, virtio), false for bridges,
// veth, tap, tun and bonds, which only carry traffic a device already counts.
func hasNetDevice(name string) bool { return countsAsNIC("/sys/class/net", name) }

// countsAsNIC is hasNetDevice on the interface directory root. A device below a master that has a
// device itself is left out: Hyper-V's synthetic NIC (hv_netvsc) is the master of the virtual function
// of accelerated networking and counts its traffic too (R-2492). A bond or bridge has no device.
func countsAsNIC(root, name string) bool {
	if _, err := os.Stat(root + "/" + name + "/device"); err != nil {
		return false
	}
	_, err := os.Stat(root + "/" + name + "/master/device")
	return err != nil
}

// collectNetwork sums the byte counters since boot over the counted interfaces: on Linux those
// with a device, on Windows the hardware adapters (hardwareNetTotals), or every non-loopback one if
// there is none (a container sees only its veth); elsewhere every non-loopback one. A Proxmox host so
// counts eno1 but not again vmbr0 and the guests' tap devices, a Hyper-V host its NIC but not again
// the vEthernet adapter. Any failed read drops both fields: a partial sum would read as a traffic drop.
func collectNetwork() *NetTotals {
	if resourceCalls.goos == "windows" {
		rx, tx, n, err := resourceCalls.hwNet()
		if err != nil {
			return nil
		}
		if n > 0 {
			return &NetTotals{NetRxBytesTotal: rx, NetTxBytesTotal: tx}
		}
	}
	counters, err := resourceCalls.netIO(true)
	if err != nil {
		return nil
	}
	loop, err := resourceCalls.loopback()
	if err != nil {
		return nil
	}
	var candidates, devices []gnet.IOCountersStat
	for _, c := range counters {
		if loop[c.Name] {
			continue
		}
		candidates = append(candidates, c)
		if resourceCalls.goos == "linux" && resourceCalls.device(c.Name) {
			devices = append(devices, c)
		}
	}
	if len(devices) > 0 {
		candidates = devices
	}
	if len(candidates) == 0 {
		return nil
	}
	var rx, tx uint64
	for _, c := range candidates {
		rx += c.BytesRecv
		tx += c.BytesSent
	}
	return &NetTotals{NetRxBytesTotal: rx, NetTxBytesTotal: tx}
}

// NetTotals are the resources block's byte counters since boot.
type NetTotals struct {
	NetRxBytesTotal uint64 `json:"net_rx_bytes_total"`
	NetTxBytesTotal uint64 `json:"net_tx_bytes_total"`
}

// freebsdNoSwap is the error text of gopsutil's FreeBSD SwapMemory (mem/mem_freebsd.go) on a
// host without a swap device. gopsutil exports no error value for it, so a bump that changes the
// text would turn "no swap" into "swap unreadable"; TestFreeBSDNoSwapMatchesGopsutil pins it.
const freebsdNoSwap = "no swap devices found"

// SwapAndCPUs are the resources block's logical CPUs and swap; a part that could not be read is nil.
type SwapAndCPUs struct {
	CPUCount    *int     `json:"cpu_count,omitempty"`
	SwapTotalMB *int     `json:"swap_total_mb,omitempty"`
	SwapUsedMB  *int     `json:"swap_used_mb,omitempty"`
	SwapPercent *float64 `json:"swap_percent,omitempty"`
}

// collectSwapAndCPUCount reports the logical CPUs and the swap on Linux and FreeBSD, like the load
// they put into proportion (nil elsewhere). A failed part drops only its own fields. Without a swap
// device there is no swap_percent: gopsutil's 0 there is no measurement.
func collectSwapAndCPUCount() *SwapAndCPUs {
	if resourceCalls.goos != "linux" && resourceCalls.goos != "freebsd" {
		return nil
	}
	res := &SwapAndCPUs{}
	// A count of 0 is a failed read; the service divides the load by it.
	if n, err := resourceCalls.counts(true); err == nil && n > 0 {
		res.CPUCount = &n
	}
	s, err := resourceCalls.swap()
	// gopsutil's FreeBSD SwapMemory fails with freebsdNoSwap when vm.nswapdev is 0; that is
	// "no swap", which Linux reports as 0/0, not an unreadable swap.
	if err != nil && resourceCalls.goos == "freebsd" && err.Error() == freebsdNoSwap {
		s, err = &mem.SwapMemoryStat{}, nil
	}
	if err == nil {
		total, used := int(s.Total/1024/1024), int(s.Used/1024/1024)
		res.SwapTotalMB, res.SwapUsedMB = &total, &used
		if s.Total > 0 {
			percent := round1(s.UsedPercent)
			res.SwapPercent = &percent
		}
	}
	return res
}

// DiskInfo holds the metrics of a partition.
type DiskInfo struct {
	Mount   string  `json:"mount"`
	FSType  string  `json:"fstype"`
	Percent float64 `json:"percent"`
	TotalGB float64 `json:"total_gb"`
	UsedGB  float64 `json:"used_gb"`
	FreeGB  float64 `json:"free_gb"`
	// InodesPercent is nil off Linux and on filesystems without inode counts (btrfs, vfat).
	InodesPercent *float64 `json:"inodes_percent,omitempty"`
}

// diskInfo maps a partition's usage to its report entry. free_gb is gopsutil's Free, the space left
// to non-root users (Bavail), so it can be less than total minus used.
func diskInfo(p disk.PartitionStat, usage *disk.UsageStat, goos string) DiskInfo {
	d := DiskInfo{
		Mount:   p.Mountpoint,
		FSType:  p.Fstype,
		Percent: round1(usage.UsedPercent),
		TotalGB: round1(float64(usage.Total) / (1024 * 1024 * 1024)),
		UsedGB:  round1(float64(usage.Used) / (1024 * 1024 * 1024)),
		FreeGB:  round1(float64(usage.Free) / (1024 * 1024 * 1024)),
	}
	if goos == "linux" && usage.InodesTotal > 0 {
		inodes := round1(usage.InodesUsedPercent)
		d.InodesPercent = &inodes
	}
	return d
}

// skippedDisk says whether a mount is no disk of the list: a pseudo file system, a system path, or on
// Linux a network share. A share that hangs would hang statfs and with it the run; on Linux the share
// check measures it in a process of its own (R-1267), elsewhere it stays a disk.
func skippedDisk(p disk.PartitionStat, goos string) bool {
	return skipFSTypes[p.Fstype] || (goos == "linux" && probe.NetFSTypes[p.Fstype]) ||
		hasPrefix(p.Mountpoint, skipMountPrefixes)
}

// fsStat is the part of a statfs record the disk list needs, as getfsstat(2) returns it on FreeBSD.
type fsStat struct {
	Mount, FSType        string
	Bsize, Blocks, Bfree uint64
	Bavail               int64
}

// disksFromFsstat maps mount records to the disk list with gopsutil's arithmetic (disk.Usage):
// free is Bavail (negative when root dips into its reserve, then 0), used is Blocks - Bfree, the
// percent is used / (used + free).
func disksFromFsstat(stats []fsStat, goos string) []DiskInfo {
	var disks []DiskInfo
	for _, s := range stats {
		p := disk.PartitionStat{Mountpoint: s.Mount, Fstype: s.FSType}
		if skippedDisk(p, goos) || s.Blocks == 0 {
			continue
		}
		avail := uint64(0)
		if s.Bavail > 0 {
			avail = uint64(s.Bavail)
		}
		usage := &disk.UsageStat{
			Path:   s.Mount,
			Fstype: s.FSType,
			Total:  s.Blocks * s.Bsize,
			Free:   avail * s.Bsize,
			Used:   (s.Blocks - s.Bfree) * s.Bsize,
		}
		if usage.Used+usage.Free > 0 {
			usage.UsedPercent = float64(usage.Used) / float64(usage.Used+usage.Free) * 100
		}
		disks = append(disks, diskInfo(p, usage, goos))
	}
	return disks
}

func collectUptime() int {
	uptime, err := host.Uptime()
	if err != nil {
		return 0
	}
	return int(uptime)
}

// Helper functions

func hasPrefix(s string, prefixes []string) bool {
	for _, p := range prefixes {
		if strings.HasPrefix(s, p) {
			return true
		}
	}
	return false
}

func round1(f float64) float64 {
	return math.Round(f*10) / 10
}

func round2(f float64) float64 {
	return math.Round(f*100) / 100
}
