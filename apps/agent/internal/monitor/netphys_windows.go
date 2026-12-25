// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//go:build windows

package monitor

import (
	"bytes"
	"unsafe"

	"golang.org/x/sys/windows"
)

// The first two bit fields of MIB_IF_ROW2.InterfaceAndOperStatusFlags (netioapi.h).
const (
	ifHardwareInterface = 1 << 0
	ifFilterInterface   = 1 << 1
)

// hardwareNetTotals sums the byte counters since boot of the hardware adapters, n cards of them
// (sumAdapters): a NIC also when it sits in a team or under a Hyper-V switch and has no IP of its
// own, but not the team or vEthernet adapter, which only carry traffic a NIC already counts, nor a
// filter module's row of a NIC (R-2031), nor the row of a removed or disabled NIC (OperStatus
// NotPresent). GetIfTable2Ex lists every interface whether TCP/IP is bound to it or not, and exists
// since Windows Vista.
func hardwareNetTotals() (rx, tx uint64, n int, err error) {
	var table *windows.MibIfTable2
	if err := windows.GetIfTable2Ex(windows.MibIfTableNormal, &table); err != nil {
		return 0, 0, 0, err
	}
	defer windows.FreeMibTable(unsafe.Pointer(table))
	var adapters []adapterBytes
	for _, row := range unsafe.Slice(&table.Table[0], table.NumEntries) {
		if row.InterfaceAndOperStatusFlags&(ifHardwareInterface|ifFilterInterface) != ifHardwareInterface ||
			row.OperStatus == windows.IfOperStatusNotPresent {
			continue
		}
		a := adapterBytes{rx: row.InOctets, tx: row.OutOctets}
		if size := min(int(row.PhysicalAddressLength), len(row.PermanentPhysicalAddress)); size > 0 {
			if addr := row.PermanentPhysicalAddress[:size]; !bytes.Equal(addr, make([]byte, size)) {
				a.addr = string(addr)
			}
		}
		adapters = append(adapters, a)
	}
	rx, tx, n = sumAdapters(adapters)
	return rx, tx, n, nil
}
