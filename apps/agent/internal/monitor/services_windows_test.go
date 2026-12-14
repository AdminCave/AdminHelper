// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows

package monitor

import (
	"context"
	"testing"
)

func TestReWinServiceNameRejectsOptionLikeNames(t *testing.T) {
	// 3.44: a server-supplied name that looks like an sc option (type=, state=, bufsize=) is no
	// service name and must be rejected before the Service Control Manager is asked.
	valid := []string{"Spooler", "W32Time", "my.service", "svc_1", "svc-2", "MSSQL$SQLEXPRESS"}
	for _, n := range valid {
		if !reWinServiceName.MatchString(n) {
			t.Errorf("gueltiger Service-Name %q wurde abgelehnt", n)
		}
	}
	invalid := []string{"type= driver", "state= all", "bufsize= 100", "svc name", "a=b", "", `a\b`, "a/b"}
	for _, n := range invalid {
		if reWinServiceName.MatchString(n) {
			t.Errorf("option-aehnlicher Name %q wurde akzeptiert", n)
		}
	}
}

func TestServiceStartStatesReadsTheRegistry(t *testing.T) {
	// EventLog starts automatically on every Windows without a trigger; a service that does not
	// exist and a name with a path separator are left out.
	got := serviceStartStates([]string{"EventLog", "NoSuchService-AdminHelper", `EventLog\..\x`})
	if got["EventLog"] != "enabled" {
		t.Errorf("EventLog = %q, want enabled", got["EventLog"])
	}
	if len(got) != 1 {
		t.Errorf("start states = %v, want only EventLog", got)
	}
}

func TestCollectWatchedServicesAsksTheServiceControlManager(t *testing.T) {
	// EventLog runs on every Windows, in a process of its own or a shared svchost: running with a
	// PID. A valid name of no service is not running and carries no PID.
	got := collectWatchedServices(context.Background(), []string{"EventLog", "NoSuchService-AdminHelper"})
	if len(got) != 2 {
		t.Fatalf("watched = %v, want two entries", got)
	}
	if !got[0].Running || got[0].PID == nil || *got[0].PID == "0" {
		t.Errorf("EventLog = %+v, want running with a PID", got[0])
	}
	if got[1].Running || got[1].PID != nil {
		t.Errorf("NoSuchService-AdminHelper = %+v, want not running without a PID", got[1])
	}
}
