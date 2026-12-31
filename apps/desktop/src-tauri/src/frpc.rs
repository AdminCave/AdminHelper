// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The FRP visitor of the desktop: frpc runs as a sidecar on a config the server sends.

mod config;
mod files;
mod process;
mod reconcile;

pub(crate) use files::VISITOR_CONFIG;
pub use process::{bindings_for, new_frpc_state, stop_frpc, tunnel_status, FrpcState};
#[cfg(unix)]
pub use reconcile::stop_on_signal;
pub use reconcile::{clean_at_start, refresh_tunnel, RefreshLock};

#[cfg(test)]
mod tests;
