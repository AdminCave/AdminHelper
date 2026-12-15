// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows

package monitor

import (
	"context"
	"errors"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

// reWinServiceName matches the characters a real Windows service name uses
// (including `$` for named instances like MSSQL$SQLEXPRESS). A watched name outside it is no
// service name and is reported not running without asking the Service Control Manager; it once
// kept option-like names (type=, state=) away from sc, which has no `--` (3.44).
var reWinServiceName = regexp.MustCompile(`^[A-Za-z0-9._$-]+$`)

// collectServiceHealthCached is collectServiceHealth: one call costs little here, nothing is cached.
func collectServiceHealthCached(ctx context.Context, _ *serviceCache, _ time.Time) (*ServiceHealth, *serviceCache) {
	return collectServiceHealth(ctx), nil
}

// collectServiceHealth collects Windows service status from the Service Control Manager's list.
// The format is compatible with the systemd format for the monitoring server.
func collectServiceHealth(ctx context.Context) *ServiceHealth {
	// The block is built in scServiceHealth (no build tag) so it is unit-tested on any platform —
	// see scquery.go / scquery_test.go (6.20).
	list, err := enumWindowsServices()
	return scServiceHealth(list, err, func() ([]byte, error) {
		return runWithTimeout(ctx, "wevtutil", scmCrashArgs...)
	}, serviceStartStates)
}

// enumWindowsServices lists every Win32 service with its state and exit codes through
// EnumServicesStatusEx, as sc query state= all does, but without sc's translated labels (R-1962).
// The buffer grows until the list fits; services added between two calls make it grow again.
func enumWindowsServices() ([]winService, error) {
	m, err := windows.OpenSCManager(nil, nil, windows.SC_MANAGER_ENUMERATE_SERVICE)
	if err != nil {
		return nil, err
	}
	defer windows.CloseServiceHandle(m)
	var buf []byte
	var needed, returned uint32
	for {
		var p *byte
		if len(buf) > 0 {
			p = &buf[0]
		}
		err = windows.EnumServicesStatusEx(m, windows.SC_ENUM_PROCESS_INFO, windows.SERVICE_WIN32,
			windows.SERVICE_STATE_ALL, p, uint32(len(buf)), &needed, &returned, nil, nil)
		if err == nil {
			break
		}
		if !errors.Is(err, windows.ERROR_MORE_DATA) || needed <= uint32(len(buf)) {
			return nil, err
		}
		buf = make([]byte, needed)
	}
	if returned == 0 {
		return nil, nil
	}
	entries := unsafe.Slice((*windows.ENUM_SERVICE_STATUS_PROCESS)(unsafe.Pointer(&buf[0])), int(returned))
	list := make([]winService, 0, len(entries))
	for _, e := range entries {
		st := e.ServiceStatusProcess
		list = append(list, winService{
			Name:         windows.UTF16PtrToString(e.ServiceName),
			Display:      windows.UTF16PtrToString(e.DisplayName),
			State:        st.CurrentState,
			Win32Exit:    st.Win32ExitCode,
			SpecificExit: st.ServiceSpecificExitCode,
		})
	}
	return list, nil
}

// servicesKey is the registry key under which every service has its own key with its Start value.
const servicesKey = `SYSTEM\CurrentControlSet\Services\`

// serviceStartStates reads the start type of each service from its registry key in one pass (no
// process per service, unlike sc qc) and maps it with windowsEnabledState. A service whose key or
// Start value cannot be read is left out and keeps "unknown".
func serviceStartStates(names []string) map[string]string {
	states := make(map[string]string, len(names))
	for _, name := range names {
		if name == "" || strings.ContainsAny(name, `\/`) {
			continue
		}
		start, ok := serviceStart(name)
		if !ok {
			continue
		}
		states[name] = windowsEnabledState(start, serviceHasTriggers(name))
	}
	return states
}

// serviceStart reads the Start value of the service's registry key.
func serviceStart(name string) (uint64, bool) {
	k, err := registry.OpenKey(registry.LOCAL_MACHINE, servicesKey+name, registry.QUERY_VALUE)
	if err != nil {
		return 0, false
	}
	defer k.Close()
	start, _, err := k.GetIntegerValue("Start")
	return start, err == nil
}

// serviceHasTriggers reports whether the service has start triggers: a TriggerInfo subkey with at
// least one trigger under it.
func serviceHasTriggers(name string) bool {
	k, err := registry.OpenKey(registry.LOCAL_MACHINE, servicesKey+name+`\TriggerInfo`, registry.QUERY_VALUE)
	if err != nil {
		return false
	}
	defer k.Close()
	info, err := k.Stat()
	return err == nil && info.SubKeyCount > 0
}

// collectWatchedServices checks the status of specific Windows services through the Service Control
// Manager (QueryServiceStatusEx): running and, while it runs, the process id. A service that does not
// exist or cannot be queried is reported not running. ctx is unused: each call answers at once.
func collectWatchedServices(_ context.Context, names []string) []WatchedService {
	var services []WatchedService
	var m windows.Handle
	for _, name := range names {
		svc := WatchedService{Name: name}
		if reWinServiceName.MatchString(name) {
			if m == 0 {
				h, err := windows.OpenSCManager(nil, nil, windows.SC_MANAGER_CONNECT)
				if err == nil {
					m = h
					defer windows.CloseServiceHandle(m)
				}
			}
			if m != 0 {
				if st, ok := queryWindowsService(m, name); ok && st.CurrentState == winServiceRunning {
					svc.Running = true
					if st.ProcessId != 0 {
						pid := strconv.FormatUint(uint64(st.ProcessId), 10)
						svc.PID = &pid
					}
				}
			}
		}
		services = append(services, svc)
	}
	return services
}

// queryWindowsService reads the status of one service, with its process id.
func queryWindowsService(m windows.Handle, name string) (windows.SERVICE_STATUS_PROCESS, bool) {
	var st windows.SERVICE_STATUS_PROCESS
	n, err := windows.UTF16PtrFromString(name)
	if err != nil {
		return st, false
	}
	h, err := windows.OpenService(m, n, windows.SERVICE_QUERY_STATUS)
	if err != nil {
		return st, false
	}
	defer windows.CloseServiceHandle(h)
	var needed uint32
	err = windows.QueryServiceStatusEx(h, windows.SC_STATUS_PROCESS_INFO, (*byte)(unsafe.Pointer(&st)),
		uint32(unsafe.Sizeof(st)), &needed)
	return st, err == nil
}
