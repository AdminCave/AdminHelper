// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package monitor

import (
	"errors"
	"fmt"

	"github.com/shirou/gopsutil/v4/sensors"
)

// TempInfo holds the metrics of a temperature sensor.
type TempInfo struct {
	Sensor   string  `json:"sensor"`
	TempC    float64 `json:"temp_c"`
	High     float64 `json:"high"`
	Critical float64 `json:"critical"`
}

// readTemperatures is gopsutil's sensor read; a seam for the tests.
var readTemperatures = sensors.SensorsTemperatures

// collectTemperatures reads all available temperature sensors via gopsutil.
// On VMs without hwmon sensors, nil is returned (no error). gopsutil returns the sensors it read
// together with a *sensors.Warnings for those it could not; one unreadable sensor costs only itself.
// Two sensors of one name (two NVMe drives, two sockets without a label) get _2, _3 in the order
// gopsutil reads them, which follows the hwmon numbering and so may change across a reboot.
func collectTemperatures() []TempInfo {
	temps, err := readTemperatures()
	if err != nil {
		var warns *sensors.Warnings
		if !errors.As(err, &warns) {
			return nil
		}
		logger.Warnf("temperatures: %d sensor(s) not read: %v", len(warns.List), err)
	}

	var result []TempInfo
	seen := map[string]int{}
	for _, t := range temps {
		if t.Temperature <= 0 {
			continue
		}
		name := t.SensorKey
		seen[t.SensorKey]++
		if n := seen[t.SensorKey]; n > 1 {
			name = fmt.Sprintf("%s_%d", t.SensorKey, n)
		}
		result = append(result, TempInfo{
			Sensor:   name,
			TempC:    round1(t.Temperature),
			High:     round1(t.High),
			Critical: round1(t.Critical),
		})
	}

	if len(result) == 0 {
		return nil
	}
	return result
}
