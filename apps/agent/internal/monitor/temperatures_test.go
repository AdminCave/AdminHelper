// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package monitor

import (
	"bytes"
	"errors"
	"log/slog"
	"strings"
	"testing"

	"github.com/shirou/gopsutil/v4/sensors"
)

func stubTemperatures(t *testing.T, temps []sensors.TemperatureStat, err error) *bytes.Buffer {
	t.Helper()
	prevRead := readTemperatures
	readTemperatures = func() ([]sensors.TemperatureStat, error) { return temps, err }
	var buf bytes.Buffer
	prevLog := slog.Default()
	slog.SetDefault(slog.New(slog.NewTextHandler(&buf, &slog.HandlerOptions{Level: slog.LevelWarn})))
	t.Cleanup(func() {
		readTemperatures = prevRead
		slog.SetDefault(prevLog)
	})
	return &buf
}

func TestCollectTemperaturesKeepsTheSensorsItReadWhenOneFails(t *testing.T) {
	warns := &sensors.Warnings{List: []error{errors.New("read temp3_input: no such device")}}
	logs := stubTemperatures(t, []sensors.TemperatureStat{
		{SensorKey: "coretemp_package_id_0", Temperature: 51.24},
		{SensorKey: "acpitz", Temperature: 40},
	}, warns)

	got := collectTemperatures()

	if len(got) != 2 || got[0].Sensor != "coretemp_package_id_0" || got[0].TempC != 51.2 || got[1].Sensor != "acpitz" {
		t.Fatalf("collectTemperatures() = %+v, want both sensors read", got)
	}
	if !strings.Contains(logs.String(), "1 sensor") {
		t.Errorf("log = %q, want a line naming the one sensor that could not be read", logs.String())
	}
}

func TestCollectTemperaturesReportsNothingOnAnotherError(t *testing.T) {
	logs := stubTemperatures(t, []sensors.TemperatureStat{{SensorKey: "acpitz", Temperature: 40}}, errors.New("no hwmon"))

	if got := collectTemperatures(); got != nil {
		t.Fatalf("collectTemperatures() = %+v, want nil", got)
	}
	if logs.Len() != 0 {
		t.Errorf("log = %q, want none: a host without sensors is no failure", logs.String())
	}
}

func TestCollectTemperaturesNamesEachInstanceOfASensorApart(t *testing.T) {
	stubTemperatures(t, []sensors.TemperatureStat{
		{SensorKey: "nvme_composite", Temperature: 38},
		{SensorKey: "nvme_composite", Temperature: 44},
		{SensorKey: "acpitz", Temperature: 40},
		{SensorKey: "nvme_composite", Temperature: 41},
	}, nil)

	var names []string
	for _, s := range collectTemperatures() {
		names = append(names, s.Sensor)
	}

	want := "nvme_composite nvme_composite_2 acpitz nvme_composite_3"
	if strings.Join(names, " ") != want {
		t.Fatalf("sensor names = %v, want %s", names, want)
	}
}

func TestCollectTemperaturesKeepsTheNumberOfASensorWithoutAReading(t *testing.T) {
	stubTemperatures(t, []sensors.TemperatureStat{
		{SensorKey: "nvme_composite", Temperature: 0},
		{SensorKey: "nvme_composite", Temperature: 44},
	}, nil)
	got := collectTemperatures()
	if len(got) != 1 || got[0].Sensor != "nvme_composite_2" || got[0].TempC != 44 {
		t.Fatalf("collectTemperatures() = %+v, want the second drive under its own name", got)
	}
}
