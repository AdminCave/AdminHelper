// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package monitor

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"sync/atomic"
	"testing"
	"time"

	"github.com/shirou/gopsutil/v4/cpu"

	"adminhelper-agent/internal/config"
)

// sampledCPU is what the stubbed 1s sample reports, so a result tells the sample from an average.
const sampledCPU = 77.0

// cpuStub stands in for cpuCalls: times returns *times (an error while nil), the 1s sample returns
// sampledCPU and counts its calls.
type cpuStub struct {
	times   *cpu.TimesStat
	samples int
}

func stubCPU(t *testing.T) *cpuStub {
	t.Helper()
	s := &cpuStub{}
	old := cpuCalls
	cpuCalls.times = func(bool) ([]cpu.TimesStat, error) {
		if s.times == nil {
			return nil, errors.New("cpu times unreadable")
		}
		return []cpu.TimesStat{*s.times}, nil
	}
	cpuCalls.percent = func(time.Duration, bool) ([]float64, error) {
		s.samples++
		return []float64{sampledCPU}, nil
	}
	t.Cleanup(func() { cpuCalls = old })
	return s
}

// cpuTimes is a host's counters without guest time, so total and busy are the same on every OS.
func cpuTimes(busy, idle float64) *cpu.TimesStat {
	return &cpu.TimesStat{CPU: "cpu-total", User: busy, Idle: idle}
}

func TestReportStateCPUShare(t *testing.T) {
	prev := &cpuSample{Unix: 1_700_000_000, Total: 1000, Busy: 200}
	cases := []struct {
		name string
		cur  cpuSample
		want float64
	}{
		{"a quarter busy", cpuSample{Unix: prev.Unix + 300, Total: 1400, Busy: 300}, 25},
		{"idle window", cpuSample{Unix: prev.Unix + 300, Total: 1400, Busy: 200}, 0},
		{"busy counter went back: 0", cpuSample{Unix: prev.Unix + 300, Total: 1400, Busy: 150}, 0},
		{"busy grew more than the total: 100", cpuSample{Unix: prev.Unix + 300, Total: 1100, Busy: 400}, 100},
		{"exactly 15 min old", cpuSample{Unix: prev.Unix + 900, Total: 1400, Busy: 300}, 25},
	}
	for _, c := range cases {
		got, ok := cpuPercentSince(prev, c.cur)
		if !ok || got != c.want {
			t.Errorf("%s: cpuPercentSince = %v, %v; want %v, true", c.name, got, ok, c.want)
		}
	}
}

func TestReportStateCPUBusyTimes(t *testing.T) {
	ts := cpu.TimesStat{User: 40, Nice: 5, System: 10, Idle: 100, Iowait: 20, Irq: 2, Softirq: 3, Steal: 1,
		Guest: 8, GuestNice: 2}
	// gopsutil's getAllBusy leaves the guest times out of the total on Linux only.
	wantTotal := 191.0
	if runtime.GOOS == "linux" {
		wantTotal = 181
	}
	total, busy := cpuBusyTimes(ts)
	if total != wantTotal || busy != wantTotal-120 {
		t.Errorf("cpuBusyTimes = %v, %v; want %v, %v", total, busy, wantTotal, wantTotal-120)
	}
}

func TestReportStateCPUFallback(t *testing.T) {
	now := time.Unix(1_700_000_000, 0)
	corrupt := filepath.Join(t.TempDir(), ".report-state.json")
	if err := os.WriteFile(corrupt, []byte("{kaputt"), 0600); err != nil {
		t.Fatal(err)
	}
	cases := []struct {
		name string
		prev *cpuSample
	}{
		{"no state", nil},
		{"corrupt state file", loadReportState(corrupt).CPU},
		{"16 min old", &cpuSample{Unix: now.Add(-16 * time.Minute).Unix(), Total: 1000, Busy: 200}},
		{"from the future", &cpuSample{Unix: now.Add(time.Minute).Unix(), Total: 1000, Busy: 200}},
		{"smaller total (reboot)", &cpuSample{Unix: now.Add(-5 * time.Minute).Unix(), Total: 5000, Busy: 900}},
		{"unchanged total", &cpuSample{Unix: now.Add(-5 * time.Minute).Unix(), Total: 1400, Busy: 200}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			s := stubCPU(t)
			s.times = cpuTimes(300, 1100)
			got, next := collectCPUSince(c.prev, now)
			if got != sampledCPU || s.samples != 1 {
				t.Errorf("cpu = %v after %d samples, want the 1s sample %v", got, s.samples, sampledCPU)
			}
			// The fallback still saves the current times, so the next run can average again.
			want := cpuSample{Unix: now.Unix(), Total: 1400, Busy: 300}
			if next == nil || *next != want {
				t.Errorf("next sample = %+v, want %+v", next, want)
			}
		})
	}
}

func TestReportStateCPUAverage(t *testing.T) {
	now := time.Unix(1_700_000_000, 0)
	s := stubCPU(t)
	s.times = cpuTimes(300, 1100)
	got, next := collectCPUSince(&cpuSample{Unix: now.Add(-5 * time.Minute).Unix(), Total: 1000, Busy: 200}, now)
	if got != 25 || s.samples != 0 {
		t.Errorf("cpu = %v after %d samples, want the average 25 without a sample", got, s.samples)
	}
	if want := (cpuSample{Unix: now.Unix(), Total: 1400, Busy: 300}); next == nil || *next != want {
		t.Errorf("next sample = %+v, want %+v", next, want)
	}
}

func TestReportStateCPUTimesUnreadable(t *testing.T) {
	now := time.Unix(1_700_000_000, 0)
	s := stubCPU(t)
	got, next := collectCPUSince(&cpuSample{Unix: now.Add(-5 * time.Minute).Unix(), Total: 1000, Busy: 200}, now)
	if got != sampledCPU || s.samples != 1 {
		t.Errorf("cpu = %v after %d samples, want the 1s sample %v", got, s.samples, sampledCPU)
	}
	if next != nil {
		t.Errorf("next sample = %+v, want none without CPU times", next)
	}
}

func TestReportStateRoundtrip(t *testing.T) {
	path := filepath.Join(t.TempDir(), ".report-state.json")
	if st := loadReportState(path); st.CPU != nil {
		t.Errorf("missing file: want the empty state, got %+v", st.CPU)
	}

	want := cpuSample{Unix: 1_700_000_000, Total: 1234.5, Busy: 321.25}
	if err := saveReportState(path, reportState{CPU: &want}); err != nil {
		t.Fatalf("saveReportState: %v", err)
	}
	if got := loadReportState(path); got.CPU == nil || *got.CPU != want {
		t.Errorf("roundtrip: got %+v, want %+v", got.CPU, want)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if got := string(data); got != `{"cpu":{"unix":1700000000,"total":1234.5,"busy":321.25}}` {
		t.Errorf("file = %s, want the documented form", got)
	}
	// The state is the agent's own; nobody else needs to read it (POSIX only).
	if runtime.GOOS != "windows" {
		info, err := os.Stat(path)
		if err != nil {
			t.Fatal(err)
		}
		if perm := info.Mode().Perm(); perm != 0600 {
			t.Errorf("perm = %o, want 600", perm)
		}
	}

	if err := os.WriteFile(path, []byte("{kaputt"), 0600); err != nil {
		t.Fatal(err)
	}
	if st := loadReportState(path); st.CPU != nil {
		t.Errorf("corrupt file: want the empty state, got %+v", st.CPU)
	}
}

func TestReportStateProxmoxBackups(t *testing.T) {
	// The backup index survives the state file, an empty one as empty (read, no backups yet), not as
	// nil (never read), which would read the storages again in every report. So do its details, the
	// jobs read without one as an empty list, not as nil (not read). A state an older agent saved has
	// none.
	path := filepath.Join(t.TempDir(), ".report-state.json")
	index := func(m map[int]int64) backupIndexCheck {
		return backupIndexCheck{CheckedUnix: 1760090000, Node: "pve", Storages: []string{"local", "nas"}, Index: m}
	}
	withDetails := index(map[int]int64{100: 1760000000, 101: 1760000001})
	withDetails.Newest = map[int]backupDetail{100: {Storage: "nas", Size: 2147483648, Verify: "ok"}, 101: {Storage: "local"}}
	withDetails.Jobs = []backupJob{
		{ID: "backup-a", Schedule: "daily", Storage: "nas", VMIDs: []int{100, 101}, Node: "pve"},
		{ID: "backup-b", Schedule: "sun 01:00", Storage: "local", Pool: "prod"},
		{Schedule: "hourly", All: true, Exclude: []int{102}},
	}
	withDetails.ErrorTask = "UPID:pve:0000ABCD:0123ABCD:68E8A0D0:vzdump::root@pam:"
	withDetails.Errors = map[int]backupError{102: {Unix: 1760050000, Text: "no space left on device"}}
	noJobs := index(map[int]int64{100: 1760000000})
	noJobs.Jobs = []backupJob{}
	for name, want := range map[string]backupIndexCheck{
		"empty":        index(map[int]int64{}),
		"two":          index(map[int]int64{100: 1760000000, 101: 1760000001}),
		"with details": withDetails,
		"no jobs":      noJobs,
	} {
		t.Run(name, func(t *testing.T) {
			if err := saveReportState(path, reportState{ProxmoxBackups: &want}); err != nil {
				t.Fatalf("saveReportState: %v", err)
			}
			got := loadReportState(path).ProxmoxBackups
			if got == nil || got.Index == nil || !reflect.DeepEqual(*got, want) {
				t.Errorf("roundtrip: got %+v, want %+v", got, want)
			}
		})
	}
	if err := os.WriteFile(path, []byte(`{"cpu":{"unix":1,"total":2,"busy":1}}`), 0600); err != nil {
		t.Fatal(err)
	}
	if st := loadReportState(path); st.ProxmoxBackups != nil {
		t.Errorf("older state: got %+v, want no backup index", st.ProxmoxBackups)
	}
}

func TestReportStateUpdatesPackages(t *testing.T) {
	// The counted package names survive the state file, so a count within the hour reports them
	// again; a count without names keeps the file form without them.
	path := filepath.Join(t.TempDir(), ".report-state.json")
	cases := []struct {
		name  string
		check updatesCheck
		file  string
	}{
		{"with names", updatesCheck{CheckedUnix: 1760000000, Security: new(2), Packages: []string{"curl", "openssl"}},
			`{"updates":{"checked_unix":1760000000,"security":2,"packages":["curl","openssl"]}}`},
		{"without names", updatesCheck{CheckedUnix: 1760000000, Security: new(0)},
			`{"updates":{"checked_unix":1760000000,"security":0}}`},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			if err := saveReportState(path, reportState{Updates: &c.check}); err != nil {
				t.Fatalf("saveReportState: %v", err)
			}
			if got := loadReportState(path).Updates; got == nil || !reflect.DeepEqual(*got, c.check) {
				t.Errorf("roundtrip: got %+v, want %+v", got, c.check)
			}
			if data, err := os.ReadFile(path); err != nil || string(data) != c.file {
				t.Errorf("file = %s (%v), want %s", data, err, c.file)
			}
		})
	}
}

func TestBuildReportCarriesProxmoxBackups(t *testing.T) {
	// The report hands the collector the saved index and the time of the report, and saves what it
	// returns: nil as well, when Proxmox is gone.
	stubReportHost(t)
	saved := &backupIndexCheck{CheckedUnix: 1, Node: "pve", Index: map[int]int64{}}
	read := &backupIndexCheck{CheckedUnix: 2, Node: "pve", Index: map[int]int64{100: 3}}
	now := time.Unix(1760090000, 0)
	for name, ret := range map[string]*backupIndexCheck{"read": read, "gone": nil} {
		t.Run(name, func(t *testing.T) {
			var gotSaved *backupIndexCheck
			var gotNow time.Time
			pluginCollectors.proxmox = func(_ context.Context, s *backupIndexCheck, n time.Time) (*ProxmoxBlock, *backupIndexCheck) {
				gotSaved, gotNow = s, n
				return nil, ret
			}
			_, next := buildReportWithState(context.Background(), nil, nil, reportState{ProxmoxBackups: saved}, now)
			if gotSaved != saved || !gotNow.Equal(now) {
				t.Errorf("collector got %+v at %v, want %+v at %v", gotSaved, gotNow, saved, now)
			}
			if next.ProxmoxBackups != ret {
				t.Errorf("next.ProxmoxBackups = %+v, want %+v", next.ProxmoxBackups, ret)
			}
		})
	}
}

func TestReportStateOOMKillSource(t *testing.T) {
	// The state keeps where the OOM counter came from; a file from before the source was saved holds a
	// /proc/vmstat counter.
	path := filepath.Join(t.TempDir(), ".report-state.json")
	count := uint64(3)
	if err := saveReportState(path, reportState{OOMKill: &count, OOMKillSource: oomSourceCgroup}); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if got := string(data); got != `{"oom_kill":3,"oom_kill_source":"cgroup"}` {
		t.Errorf("file = %s, want the documented form", got)
	}
	if st := loadReportState(path); st.OOMKill == nil || *st.OOMKill != 3 || st.oomKillSource() != oomSourceCgroup {
		t.Errorf("roundtrip: oom_kill %v from %q, want 3 from %q", st.OOMKill, st.oomKillSource(), oomSourceCgroup)
	}

	if err := os.WriteFile(path, []byte(`{"oom_kill":5}`), 0600); err != nil {
		t.Fatal(err)
	}
	if st := loadReportState(path); st.OOMKill == nil || *st.OOMKill != 5 || st.oomKillSource() != oomSourceVMStat {
		t.Errorf("file without a source: oom_kill %v from %q, want 5 from %q", st.OOMKill, st.oomKillSource(),
			oomSourceVMStat)
	}
}

func TestReportStateNotUsedByBuildReport(t *testing.T) {
	// monitor init's test push builds its report with BuildReport: the 1s sample, even with a usable
	// state on disk, and the state stays as it was.
	stubReportHost(t)
	t.Setenv("ADMINHELPER_MONITOR_DIR", t.TempDir())
	path := config.MonitorReportStateFile()
	if err := saveReportState(path, reportState{CPU: &cpuSample{Unix: time.Now().Unix(), Total: 1000, Busy: 200}}); err != nil {
		t.Fatal(err)
	}
	before, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	s := stubCPU(t)
	s.times = cpuTimes(300, 1100)

	report := BuildReport(nil)
	if got := report.Resources.CPUPercent; got != sampledCPU || s.samples != 1 {
		t.Errorf("cpu_percent = %v after %d samples, want the 1s sample %v", got, s.samples, sampledCPU)
	}
	if after, _ := os.ReadFile(path); !bytes.Equal(after, before) {
		t.Errorf("state file changed to %s", after)
	}
}

// errLostPush stands for the error of a push that did not go through.
var errLostPush = errors.New("lost push")

// runCycle is a run as Push makes it, without the push itself: Collect, then Done as pushed or lost.
// It returns the report as the monitoring service decodes it, and errLostPush for a lost push.
func runCycle(t *testing.T, pushed bool) ([]byte, error) {
	t.Helper()
	cfg, err := config.LoadMonitorConfig()
	if err != nil {
		t.Fatal(err)
	}
	c := Collect(context.Background(), cfg)
	data, err := json.Marshal(c.Report)
	if err != nil {
		t.Fatal(err)
	}
	c.Done(pushed)
	if !pushed {
		return data, errLostPush
	}
	return data, nil
}

// Since kern-agent-23 this test runs runCycle (Collect, then Done), not Push; the name stays.
func TestReportStatePushSavesOnlyAfterSuccess(t *testing.T) {
	stubReportHost(t)
	s := stubCPU(t)
	t.Setenv("ADMINHELPER_MONITOR_DIR", t.TempDir())

	var status atomic.Int32
	status.Store(http.StatusOK)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// The plan: none, as from a monitoring service without probes.
		w.WriteHeader(http.StatusNotFound)
	}))
	defer srv.Close()
	if err := config.WriteKeyValue(config.MonitorConfFile(), []config.KeyValue{
		{Key: "MONITOR_URL", Value: srv.URL},
		{Key: "API_KEY", Value: "key"},
		{Key: "SERVER_ID", Value: "srv-1"},
	}); err != nil {
		t.Fatal(err)
	}
	statePath := config.MonitorReportStateFile()

	// push runs one run with the given CPU counters, pushed or lost after status, and returns the
	// cpu_percent of its report and errLostPush for a lost push.
	push := func(busy, idle float64) (float64, error) {
		t.Helper()
		s.times = cpuTimes(busy, idle)
		data, err := runCycle(t, status.Load() == http.StatusOK)
		var body struct {
			Resources struct {
				CPUPercent float64 `json:"cpu_percent"`
			} `json:"resources"`
		}
		if uerr := json.Unmarshal(data, &body); uerr != nil {
			t.Fatal(uerr)
		}
		return body.Resources.CPUPercent, err
	}
	savedCPU := func() *cpuSample {
		t.Helper()
		return loadReportState(statePath).CPU
	}

	// 1) No state yet: the 1s sample goes out and the counters are saved.
	before := time.Now().Unix()
	if got, err := push(200, 800); err != nil || got != sampledCPU {
		t.Fatalf("first push: err %v, cpu_percent %v; want the 1s sample %v", err, got, sampledCPU)
	}
	if st := savedCPU(); st == nil || st.Total != 1000 || st.Busy != 200 || st.Unix < before || st.Unix > time.Now().Unix() {
		t.Fatalf("state after the first push = %+v, want total 1000, busy 200 from now", st)
	}
	if runtime.GOOS != "windows" {
		if info, err := os.Stat(statePath); err != nil || info.Mode().Perm() != 0600 {
			t.Fatalf("state file: %v, %v; want mode 600", info, err)
		}
	}

	// 2) The next push averages since the saved counters, without a sample.
	if got, err := push(300, 1100); err != nil || got != 25 || s.samples != 1 {
		t.Fatalf("second push: err %v, cpu_percent %v after %d samples; want 25 from the state", err, got, s.samples)
	}
	if st := savedCPU(); st == nil || st.Total != 1400 || st.Busy != 300 {
		t.Fatalf("state after the second push = %+v, want total 1400, busy 300", st)
	}

	// 3) A lost push (both attempts fail) leaves the state as it was, but for the self-throttle: that
	// counts the run all the same (here the third clean one, which resets the count). The hourly
	// update count, the backup index, the FreeBSD service block and the answer of needs-restarting
	// read in this run are kept too (R-1700, R-1706, R-2030): read again in every run while the service is away, they would cost their full
	// price each five minutes.
	saved := loadReportState(statePath)
	security := 3
	readUpdates := &updatesCheck{CheckedUnix: 1700000000, Security: &security}
	required := true
	readReboot := &rebootCheck{CheckedUnix: 1700000000, Required: &required, Packages: []string{"kernel"}}
	readBackups := &backupIndexCheck{CheckedUnix: 1700000000, Node: "pve1", Index: map[int]int64{100: 1699990000}}
	systemStateCollector = func(_ context.Context, st reportState) (*SystemState, reportState) {
		st.Updates = readUpdates
		st.Reboot = readReboot
		return nil, st
	}
	pluginCollectors.proxmox = func(context.Context, *backupIndexCheck, time.Time) (*ProxmoxBlock, *backupIndexCheck) {
		return nil, readBackups
	}
	readServices := &serviceCache{CheckedUnix: 1700000000, Stamp: "s", Enabled: []string{"/etc/rc.d/cron"},
		Health: &ServiceHealth{Failed: []string{}, EnabledInactive: []string{}, AllServices: []ServiceEntry{}}}
	serviceHealthCollector = func(context.Context, *serviceCache, time.Time) (*ServiceHealth, *serviceCache) {
		return &ServiceHealth{}, readServices
	}
	status.Store(http.StatusBadGateway)
	if _, err := push(900, 1500); err == nil {
		t.Fatal("push against 502: want an error")
	}
	after := loadReportState(statePath)
	if th := after.Throttle[probesCollector]; th != (throttle{Factor: 1}) || saved.Throttle[probesCollector].Clean != 2 {
		t.Errorf("probes throttle after a failed push = %+v (before %+v), want the third clean run counted", th, saved.Throttle[probesCollector])
	}
	if !reflect.DeepEqual(after.Updates, readUpdates) {
		t.Errorf("updates after a failed push = %+v, want the count read in that run %+v", after.Updates, readUpdates)
	}
	if !reflect.DeepEqual(after.Reboot, readReboot) {
		t.Errorf("reboot answer after a failed push = %+v, want the one read in that run %+v", after.Reboot, readReboot)
	}
	if !reflect.DeepEqual(after.ProxmoxBackups, readBackups) {
		t.Errorf("backup index after a failed push = %+v, want the one read in that run %+v", after.ProxmoxBackups, readBackups)
	}
	if !reflect.DeepEqual(after.Services, readServices) {
		t.Errorf("service block after a failed push = %+v, want the one read in that run %+v", after.Services, readServices)
	}
	after.Throttle, saved.Throttle = nil, nil
	after.Updates, saved.Updates = nil, nil
	after.Reboot, saved.Reboot = nil, nil
	after.ProxmoxBackups, saved.ProxmoxBackups = nil, nil
	after.Services, saved.Services = nil, nil
	if !reflect.DeepEqual(after, saved) {
		t.Fatalf("state after a failed push = %+v, want it unchanged %+v", after, saved)
	}

	// 4) The next successful push measures since the last successful one: (600-300)/(2400-1400).
	status.Store(http.StatusOK)
	if got, err := push(600, 1800); err != nil || got != 30 {
		t.Fatalf("push after the failure: err %v, cpu_percent %v; want 30 since push 2", err, got)
	}
}

// The redirects of a saved state go into the run and back into the next state, after a push and
// after a lost one; a state without them, saved by an older agent, reads (R-2037).
func TestReportStateKeepsTheRedirectsFromRunToRun(t *testing.T) {
	stubReportHost(t)
	stubCPU(t)
	t.Setenv("ADMINHELPER_MONITOR_DIR", t.TempDir())
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusNotFound)
	}))
	defer srv.Close()
	if err := config.WriteKeyValue(config.MonitorConfFile(), []config.KeyValue{
		{Key: "MONITOR_URL", Value: srv.URL},
		{Key: "API_KEY", Value: "key"},
		{Key: "SERVER_ID", Value: "srv-1"},
	}); err != nil {
		t.Fatal(err)
	}
	statePath := config.MonitorReportStateFile()
	if err := os.WriteFile(statePath, []byte(`{"brake":{"db":"c1"}}`), 0600); err != nil {
		t.Fatal(err)
	}
	if st := loadReportState(statePath); st.Redirects != nil || st.Brake["db"] != "c1" {
		t.Fatalf("an older state = %+v, want it read without redirects", st)
	}

	// One redirect within its hour and one past it: the run keeps the first and drops the second, the
	// state does not hand them on unread.
	told := time.Now().Add(-5 * time.Minute).Unix()
	saved := map[string]int64{"198.51.100.7:3306": told, "198.51.100.8:5432": time.Now().Add(-2 * time.Hour).Unix()}
	if err := saveReportState(statePath, reportState{Redirects: saved}); err != nil {
		t.Fatal(err)
	}
	want := map[string]int64{"198.51.100.7:3306": told}
	for _, pushed := range []bool{false, true} {
		_, _ = runCycle(t, pushed)
		if got := loadReportState(statePath).Redirects; !reflect.DeepEqual(got, want) {
			t.Errorf("pushed %v: redirects = %v, want %v", pushed, got, want)
		}
	}
}
