// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows

package monitor

import (
	"bytes"
	"context"
	"encoding/xml"
	"io"
	"maps"
	"slices"
	"strings"
	"testing"
	"time"
)

// TestScmCrashQueryRuns runs the agent's wevtutil call on this host: the allowlist takes it, wevtutil
// takes the XPath (an invalid query exits non-zero) and prints the events as XML the parser reads. A
// host without a crash in 24 hours prints nothing.
func TestScmCrashQueryRuns(t *testing.T) {
	out, err := runWithTimeout(context.Background(), "wevtutil", scmCrashArgs...)
	if err != nil {
		t.Fatalf("wevtutil %q: %v", scmCrashArgs, err)
	}
	trimmed := bytes.TrimSpace(out)
	if len(trimmed) == 0 {
		t.Logf("no crash event in 24 hours: only the query is proven, not the parser")
		return
	}
	if !bytes.HasPrefix(trimmed, []byte("<Event")) {
		t.Fatalf("output does not start with <Event: %q", trimmed[:min(len(trimmed), 80)])
	}
	if crashes := parseScmCrashes(out); len(crashes) == 0 {
		t.Errorf("%d bytes of crash events, none parsed", len(out))
	}
}

// TestScmEventsNameServicesByDisplayName checks on this host what windowsServiceEntries, parseScmCrashes
// and addScmCrashes assume: the service list carries display names, and the Service Control Manager's events carry
// EventID, TimeCreated/@SystemTime and a param1 that names the service by its display name. Crashes
// (7031/7034) are rare on a fresh host, so it reads the provider's state changes (7036), through
// execTimed: a call of this test, not of the agent. The service and selfupdate tests start, stop and
// delete services of their own in parallel packages; their events can fill a short window and name
// no listed service, so it reads a wide one and judges only the events of listed services.
func TestScmEventsNameServicesByDisplayName(t *testing.T) {
	ctx := context.Background()
	list, err := enumWindowsServices()
	if err != nil {
		t.Fatalf("service list: %v", err)
	}
	services, byName := windowsServiceEntries(list)
	if len(services) == 0 || len(byName) <= len(services) {
		t.Fatalf("the service list has %d services and %d names: no display names", len(services), len(byName))
	}
	running := 0
	for _, svc := range services {
		if svc["active_state"] == "active" {
			running++
		}
	}
	if running == 0 {
		t.Errorf("none of %d services is active: the state from the list is not read", len(services))
	}
	out, err := execTimed(ctx, pluginTimeout, nil, "wevtutil", "qe", "System",
		"/q:*[System[Provider[@Name='Service Control Manager'] and EventID=7036]]", "/c:500", "/rd:true", "/f:xml")
	if err != nil {
		t.Fatalf("wevtutil: %v", err)
	}
	events, listed, byDisplay := 0, 0, 0
	unlisted := map[string]bool{}
	// As parseScmCrashes reads it: a display name outside ASCII arrives in an undocumented encoding.
	d := xml.NewDecoder(bytes.NewReader(bytes.ToValidUTF8(out, []byte("\uFFFD"))))
	for {
		var ev scmEvent
		if err := d.Decode(&ev); err == io.EOF {
			break
		} else if err != nil {
			t.Fatalf("event %d: %v", events+1, err)
		}
		events++
		if ev.EventID != "7036" {
			t.Errorf("EventID = %q, want 7036", ev.EventID)
		}
		if _, err := time.Parse(time.RFC3339Nano, ev.TimeCreated.SystemTime); err != nil {
			t.Errorf("SystemTime %q: %v", ev.TimeCreated.SystemTime, err)
		}
		for _, data := range ev.Data {
			if data.Name != "param1" {
				continue
			}
			unit, ok := byName[strings.ToLower(data.Value)]
			switch {
			case !ok:
				unlisted[data.Value] = true
			case strings.EqualFold(unit, data.Value):
				listed++
			default:
				listed++
				byDisplay++
			}
		}
	}
	if events == 0 {
		t.Fatal("no event 7036 of the Service Control Manager in the System log")
	}
	if byDisplay == 0 {
		t.Errorf("none of %d events 7036 (%d of a listed service) names a service by its display name in param1; "+
			"param1 of no listed service: %q", events, listed, slices.Sorted(maps.Keys(unlisted)))
	}
}
