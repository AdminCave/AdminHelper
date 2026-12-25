// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package service

import _ "embed"

// frpcLicenseName is the file of the program directory that carries frpc's licence text.
const frpcLicenseName = "LICENSE-frpc.txt"

// frpcLicense is the text the Apache licence wants with every copy of frpc: a copy of
// third_party/frp/LICENSE, which go:embed cannot reach. The Windows update set carries frpc.exe
// without it, so the agent puts it beside frpc.exe itself (R-2541).
//
//go:embed LICENSE-frpc.txt
var frpcLicense []byte
