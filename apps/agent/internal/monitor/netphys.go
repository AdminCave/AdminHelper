// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package monitor

// adapterBytes are the byte counters of a hardware adapter and its permanent address, "" if it has none.
type adapterBytes struct {
	addr   string
	rx, tx uint64
}

// sumAdapters adds up the counters of n cards. Adapters of one permanent address are one card: with
// accelerated networking Hyper-V shows a VM the synthetic NIC and its virtual function, both as
// hardware and with nearly the same bytes (R-2492). Such a card counts with the highest value per
// direction, which never goes back as long as no counter does.
func sumAdapters(adapters []adapterBytes) (rx, tx uint64, n int) {
	cards := map[string]adapterBytes{}
	for _, a := range adapters {
		if a.addr == "" {
			rx, tx, n = rx+a.rx, tx+a.tx, n+1
			continue
		}
		c := cards[a.addr]
		cards[a.addr] = adapterBytes{a.addr, max(c.rx, a.rx), max(c.tx, a.tx)}
	}
	for _, c := range cards {
		rx, tx, n = rx+c.rx, tx+c.tx, n+1
	}
	return rx, tx, n
}
