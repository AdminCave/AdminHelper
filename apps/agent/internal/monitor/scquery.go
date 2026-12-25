// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package monitor

import (
	"sort"
	"strconv"
	"strings"
)

// Service states of SERVICE_STATUS.dwCurrentState (winsvc.h), here so the mapping is tested on any
// platform.
const (
	winServiceStopped      = 1
	winServiceStartPending = 2
	winServiceStopPending  = 3
	winServiceRunning      = 4
	winServicePaused       = 7
)

// winService is one Win32 service as the Service Control Manager lists it (EnumServicesStatusEx,
// services_windows.go): numbers and names straight from the API, so the inventory depends on no
// display language. sc query prints the same fields under labels Windows translates.
type winService struct {
	Name         string
	Display      string
	State        uint32
	Win32Exit    uint32
	SpecificExit uint32
}

// scServiceHealth builds the Windows service-health block from the Service Control Manager's service
// list, in the format of the systemd block; no build tag, so it is tested on any platform. A failed
// enumeration sets error and leaves the inventory empty and the counts out: without error the server
// would read the empty block as all OK, and counts would claim 0 of 0.
//
// crashEvents runs the scmCrashArgs call, only when a stopped service carries an exit: its events
// add result and since to those services (addScmCrashes). A failed call adds nothing, like the
// facts batch on Linux.
//
// startStates maps service names to their enabled_state (windowsEnabledState); a service it leaves
// out keeps "unknown". enabled_inactive holds every stopped "enabled" service, an admin's stop as
// much as a crash: trigger-started services are "manual" already, and an automatic service that
// ends on its own by design is excluded by the ignore list of the monitoring rule.
func scServiceHealth(list []winService, err error, crashEvents func() ([]byte, error), startStates func(names []string) map[string]string) *ServiceHealth {
	result := &ServiceHealth{Failed: []string{}, EnabledInactive: []string{}, AllServices: []ServiceEntry{}}
	if err != nil {
		result.Error = "service list failed: " + err.Error()
		return result
	}
	services, byName := windowsServiceEntries(list)
	if startStates != nil {
		names := make([]string, len(services))
		for i, svc := range services {
			names[i] = svc["unit"]
		}
		states := startStates(names)
		enabledInactive := []string{}
		for _, svc := range services {
			if state, ok := states[svc["unit"]]; ok {
				svc["enabled_state"] = state
			}
			if svc["active_state"] == "inactive" && svc["enabled_state"] == "enabled" {
				enabledInactive = append(enabledInactive, svc["unit"])
			}
		}
		sort.Strings(enabledInactive)
		result.EnabledInactive = enabledInactive
	}
	// A list without a single service (not a real Windows host) leaves services nil: all_services is
	// then omitted (omitzero), not sent as [] or null, and throttleInventory sends the report as is.
	result.AllServices = services
	result.Counts = serviceCounts(services)
	for _, svc := range services {
		if svc["exit"] != "" {
			if events, err := crashEvents(); err == nil {
				addScmCrashes(services, byName, parseScmCrashes(events))
			}
			break
		}
	}
	return result
}

// windowsServiceEntries maps the Service Control Manager's list to systemd-compatible service
// entries. The start type is not part of the list: every entry has enabled_state "unknown" here, and
// scServiceHealth fills it in from the registry.
//
// byName maps every service name and display name, in lower case, to the service name; the SCM
// keeps both unique across all services.
func windowsServiceEntries(list []winService) (allServices []ServiceEntry, byName map[string]string) {
	byName = map[string]string{}
	for _, ws := range list {
		if ws.Name == "" {
			continue
		}
		svc := mapWindowsService(ws.Name, ws.State)
		if ws.State == winServiceStopped {
			if exit := windowsExit(ws.Win32Exit, ws.SpecificExit); exit != "" {
				svc["exit"] = exit
			}
		}
		allServices = append(allServices, svc)
		byName[strings.ToLower(ws.Name)] = ws.Name
		if ws.Display != "" {
			byName[strings.ToLower(ws.Display)] = ws.Name
		}
	}
	return allServices, byName
}

// windowsExit is the exit of a stopped service from its Win32 and service-specific exit codes, or ""
// when it ended without an error: 0 (NO_ERROR) and 1077 (ERROR_SERVICE_NEVER_STARTED, a service not
// started since boot) are none. 1066 (ERROR_SERVICE_SPECIFIC_ERROR) says the service's own code is in
// dwServiceSpecificExitCode, which counts only then (SERVICE_STATUS).
func windowsExit(win32, specific uint32) string {
	switch win32 {
	case 0, 1077:
		return ""
	case 1066:
		if specific != 0 {
			return "service=" + strconv.FormatUint(uint64(specific), 10)
		}
	}
	return "win32=" + strconv.FormatUint(uint64(win32), 10)
}

// mapWindowsService maps a Windows service to the systemd-compatible format.
func mapWindowsService(name string, state uint32) ServiceEntry {
	activeState := "unknown"
	switch state {
	case winServiceRunning:
		activeState = "active"
	case winServiceStopped, winServicePaused:
		activeState = "inactive"
	case winServiceStartPending, winServiceStopPending:
		activeState = "activating"
	}
	return ServiceEntry{
		"unit":          name,
		"active_state":  activeState,
		"enabled_state": "unknown",
	}
}

// windowsEnabledState maps the Start value of a service's registry key
// (HKLM\SYSTEM\CurrentControlSet\Services\<name>) to an enabled_state: boot, system and automatic
// start are "enabled", demand start "manual", disabled "disabled". An automatic service with start
// triggers (a TriggerInfo subkey) is "manual": the SCM starts it on an event and it may rest stopped
// by design, as a trigger-started service on Linux (TriggeredBy=). Another value is "unknown".
func windowsEnabledState(start uint64, triggered bool) string {
	switch start {
	case 0, 1:
		return "enabled"
	case 2:
		if triggered {
			return "manual"
		}
		return "enabled"
	case 3:
		return "manual"
	case 4:
		return "disabled"
	}
	return "unknown"
}
