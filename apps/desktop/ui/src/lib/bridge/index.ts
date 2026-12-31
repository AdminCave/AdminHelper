// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Typed wrappers around tauri.invoke() for all backend commands.
//
// Each function maps 1:1 to a #[tauri::command] in
// apps/desktop/src-tauri/src/commands.rs. The signature types come from ./types.
//
// When adding/changing a command:
//   1. Adjust commands.rs + models.rs
//   2. Extend the main.rs invoke_handler list
//   3. Update ./types.ts if the payload changes
//   4. Add/adjust the function here

import {
  Channel,
  invoke as tauriInvoke,
  type InvokeArgs,
  type InvokeOptions,
} from '@tauri-apps/api/core';
import {
  availableMonitors,
  currentMonitor,
  getCurrentWindow,
  type Monitor,
} from '@tauri-apps/api/window';
import { fromIpc } from '$lib/utils/errors';
import type {
  AnsibleRunSwitches,
  AnsibleTarget,
  AuthSession,
  ClientInfo,
  Connection,
  ConnectionSession,
  DeviceIdentity,
  HttpMethod,
  PasswordState,
  ProbeTarget,
  RdpAttached,
  RdpDisplay,
  RdpSessionInfo,
  RdpStarted,
  ResetOutcome,
  ResolvedConnection,
  Settings,
  SftpListing,
  SftpTransfer,
  SftpUploaded,
  SystemMonitor,
  TerminalExit,
  TunnelMapping,
  TunnelRefresh,
  TunnelStatus,
  WorkspaceContext,
  WorkspaceDraft,
  WorkspaceList,
} from './types';

// Every refusal reaches the UI as an Error (R-0709): Tauri rejects with whatever the command
// serialised, an object or a string, and a raw object showed as "[object Object]".
async function invoke<T>(cmd: string, args?: InvokeArgs, options?: InvokeOptions): Promise<T> {
  try {
    // A third argument only where one is given: the call tests compare the arguments.
    return await (options ? tauriInvoke<T>(cmd, args, options) : tauriInvoke<T>(cmd, args));
  } catch (raw) {
    throw fromIpc(raw);
  }
}

// ─────────────────────────── Persistence ──────────────────────────

export function loadConnections(): Promise<Connection[]> {
  return invoke<Connection[]>('load_connections');
}

export function saveConnections(connections: Connection[]): Promise<void> {
  return invoke('save_connections', { connections });
}

export function loadSettings(): Promise<Settings> {
  return invoke<Settings>('load_settings');
}

export function saveSettings(settings: Settings): Promise<void> {
  return invoke('save_settings', { settings });
}

// ─────────────────────────── Workspaces ───────────────────────────
// The launcher manages the workspaces; each one runs in a process of its own. A command
// for the launcher rejects in a workspace process and the other way round.

/** Which process this webview talks to: the launcher, or the workspace it serves. */
export function workspaceContext(): Promise<WorkspaceContext> {
  return invoke<WorkspaceContext>('workspace_context');
}

/** Launcher only: the workspaces, whether each is open, and the one used last. */
export function listWorkspaces(): Promise<WorkspaceList> {
  return invoke<WorkspaceList>('list_workspaces');
}

/** Launcher only: makes the workspace (no id) or edits the closed one; resolves to its id. */
export function saveWorkspace(draft: WorkspaceDraft): Promise<string> {
  return invoke<string>('save_workspace', { draft });
}

/**
 * Launcher only: deletes the closed workspace. A server workspace revokes its device first;
 * the outcome says how that went (as resetDeviceIdentity). Takes up to two minutes.
 */
export function deleteWorkspace(id: string): Promise<ResetOutcome> {
  return invoke<ResetOutcome>('delete_workspace', { id });
}

/**
 * Launcher only: opens the workspace in a process of its own and waits up to 10 s until it
 * runs; then the launcher ends, so on success the promise may never settle.
 */
export function openWorkspace(id: string): Promise<void> {
  return invoke('open_workspace', { id });
}

/** Workspace only: "Workspaces…" starts the launcher or brings up the one that runs. */
export function openLauncher(): Promise<void> {
  return invoke('open_launcher');
}

// ─────────────────────────── Diagnostics ──────────────────────────

/** Build a redacted diagnostics report and return the path of the written file. */
export function generateDiagnostics(): Promise<string> {
  return invoke<string>('generate_diagnostics');
}

// ─────────────────────────── Auth ─────────────────────────────────

// Starts the session in the Rust process: server, tokens and the certificate choice stay
// there. Every command that talks to the server as the user (api_proxy, the tunnel, the
// notification stream, …) acts for that session and fails with "Keine aktive Sitzung"
// without one.
export function login(
  serverUrl: string,
  username: string,
  password: string,
  allowSelfSigned?: boolean,
): Promise<AuthSession> {
  return invoke<AuthSession>('login', {
    serverUrl,
    username,
    password,
    allowSelfSigned,
  });
}

export function logout(): Promise<void> {
  return invoke('logout');
}

// A wrong current password rejects as IpcError with status 400; the server ends every session
// of the account on success.
export function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  return invoke('change_password', { currentPassword, newPassword });
}

// Forget the pinned (TOFU) certificate for a server so the next connection
// re-pins on first use — for recovering from a legitimate certificate rotation.
export function resetServerCertPin(serverUrl: string): Promise<void> {
  return invoke('reset_server_cert_pin', { serverUrl });
}

// Pin the certificate the user confirmed in the trust dialog (its fingerprint from
// ERR_TLS_UNKNOWN_ISSUER): the retry accepts that certificate only (R-2041).
export function pinServerCert(serverUrl: string, fingerprint: string): Promise<void> {
  return invoke('pin_server_cert', { serverUrl, fingerprint });
}

// Whether this device holds an enrolled mTLS identity — gates the
// "reset device identity" action in the settings UI.
export function isDeviceEnrolled(): Promise<boolean> {
  return invoke<boolean>('is_device_enrolled');
}

// Reset the enrolled mTLS identity AND the TOFU pin for a server — the recovery
// path after a server reinstall / PKI re-creation. The identity is revoked at the
// server first where it can be. The user must re-enroll after.
export function resetDeviceIdentity(serverUrl: string): Promise<ResetOutcome> {
  return invoke<ResetOutcome>('reset_device_identity', { serverUrl });
}

// SHA-256 fingerprint of the CA pinned at enrollment (access intermediate) —
// embedded as the agent's --ca-fp by the provisioning tab. Null until enrolled.
export function pinnedCaFingerprint(): Promise<string | null> {
  return invoke<string | null>('pinned_ca_fingerprint');
}

// Opens a page of the AdminHelper docs in the default browser; `path` is the page below
// docs/ as the provisioning catalog names it (the desktop side fixes the base).
export function openDoc(path: string): Promise<void> {
  return invoke<void>('open_doc', { path });
}

// Name (CN) and expiry of this device's enrolled certificate — the identity line in
// the settings. Null until enrolled; rejects when the stored certificate is unreadable.
export function deviceIdentity(): Promise<DeviceIdentity | null> {
  return invoke<DeviceIdentity | null>('device_identity');
}

// Decoupled enrollment (ADR 0003): enroll this device with a one-time token an
// admin minted out-of-band — without a prior login. Lets a brand-new client get
// its mTLS cert under enforced mTLS, where it can't reach the login on :443. True if
// the old certificate of this device could not be read, so nothing replaced it at the server.
export function enrollWithToken(
  serverUrl: string,
  token: string,
  allowSelfSigned?: boolean,
): Promise<boolean> {
  return invoke<boolean>('enroll_with_token', { serverUrl, token, allowSelfSigned });
}

// Enroll a long-lived browser certificate at the signed-in server and write it as a
// password-protected .p12 where the user saves it in the save dialog the backend opens;
// resolves to the absolute path the user imports into their browser's certificate store
// (needed once mTLS is enforced), to null once the dialog is cancelled (nothing enrolled).
export function exportBrowserP12(password: string): Promise<string | null> {
  return invoke<string | null>('export_browser_p12', { password });
}

// Writes a CSV export where the user saves it in the save dialog the backend opens, which
// suggests `name` (the file must end in .csv); resolves to the written path, to null once
// the dialog is cancelled.
export function writeExportCsv(name: string, content: string): Promise<string | null> {
  return invoke<string | null>('write_export_csv', { name, content });
}

// TCP connect time per target in ms, null when it did not answer within 1.5 s; at most 256
// targets per call.
export function probeTargets(targets: ProbeTarget[]): Promise<(number | null)[]> {
  return invoke<(number | null)[]>('probe_targets', { targets });
}

// ─────────────────────────── Server API proxy ────────────────────

export function apiProxy<T = unknown>(method: HttpMethod, path: string, body?: string): Promise<T> {
  return invoke<T>('api_proxy', { method, path, body });
}

export function fetchConnectionsJwt(): Promise<Connection[]> {
  return invoke<Connection[]>('fetch_connections_jwt');
}

export function syncConnections(url: string): Promise<Connection[]> {
  return invoke<Connection[]>('sync_connections', { url });
}

// ─────────────────────────── Connect-Flow ─────────────────────────

export function openConnection(
  connection: Connection,
  password?: string,
  client?: ClientInfo,
  correlationId?: string,
): Promise<void> {
  return invoke('open_connection', { connection, password, client, correlationId });
}

// credentialConnection: the connection as listed, before a tunnel resolved it to
// 127.0.0.1:<visitor port>. The stored password is keyed by its host and port.
export function openConnectionStored(
  connection: Connection,
  credentialConnection?: Connection,
  client?: ClientInfo,
  correlationId?: string,
): Promise<void> {
  return invoke('open_connection_stored', {
    connection,
    credentialConnection,
    client,
    correlationId,
  });
}

export function resolveConnection(
  connection: Connection,
  tunnels: TunnelMapping[],
): Promise<ResolvedConnection> {
  return invoke<ResolvedConnection>('resolve_connection', { connection, tunnels });
}

// ─────────────────────────── Session history (R-1068) ─────────────

// The local history of a local or sync workspace; a server workspace asks the server.
export function startSession(connectionId: string): Promise<ConnectionSession> {
  return invoke<ConnectionSession>('start_session', { connectionId });
}

export function endSession(sessionId: string): Promise<void> {
  return invoke('end_session', { sessionId });
}

export function listSessions(connectionId: string, limit: number): Promise<ConnectionSession[]> {
  return invoke<ConnectionSession[]>('list_sessions', { connectionId, limit });
}

// The name of this computer, sent as the device of a server session.
export function deviceName(): Promise<string | null> {
  return invoke<string | null>('device_name');
}

// ─────────────────────────── Embedded terminal (R-1069) ───────────

// The end of the kept output terminalAttach replays first; what follows is live.
export interface TerminalReplayed {
  replayed: true;
}

// What a terminal session sends, in order: its output as raw bytes, then one TerminalExit; on a
// channel of terminalAttach the kept output and TerminalReplayed come first.
export type TerminalMessage = ArrayBuffer | TerminalExit | TerminalReplayed;

// Opens `connection`, resolved as for openConnection, in a pseudo console of cols×rows and
// returns the id of the session.
export function terminalOpenSsh(
  connection: Connection,
  cols: number,
  rows: number,
  onMessage: (message: TerminalMessage) => void,
): Promise<number> {
  const output = new Channel<TerminalMessage>(onMessage);
  return invoke<number>('terminal_open_ssh', { connection, cols, rows, output });
}

// Opens `connection` as terminalOpenSsh, but runs only `sudo adminhelper-agent monitor credential
// set <credentialRef>` there: the admin types the secret into the agent's prompt. Main window
// only; Rust builds the command and refuses a ref the agent would not take.
export function terminalOpenSshCredential(
  connection: Connection,
  credentialRef: string,
  cols: number,
  rows: number,
  onMessage: (message: TerminalMessage) => void,
): Promise<number> {
  const output = new Channel<TerminalMessage>(onMessage);
  return invoke<number>('terminal_open_ssh_credential', {
    connection,
    credentialRef,
    cols,
    rows,
    output,
  });
}

/** The platform whose log "Mehr Log" reads: the journal, the event log or the syslog (R-1391). */
export type JournalPlatform = 'linux' | 'windows' | 'freebsd';

// Opens `connection` as terminalOpenSsh, but shows only the last log lines of the service `unit`
// there, from the log of `platform`, with the rights of the login (arch-monitoring-ui-3, R-1391).
// Main window only; Rust builds the command and refuses a name the agent would not report.
export function terminalOpenSshJournal(
  connection: Connection,
  unit: string,
  platform: JournalPlatform,
  cols: number,
  rows: number,
  onMessage: (message: TerminalMessage) => void,
): Promise<number> {
  const output = new Channel<TerminalMessage>(onMessage);
  return invoke<number>('terminal_open_ssh_journal', {
    connection,
    unit,
    platform,
    cols,
    rows,
    output,
  });
}

// The bytes as typed. Two writes in flight for one session may reach the program in either
// order: the caller sends the next one after the last has settled.
export function terminalWrite(id: number, data: Uint8Array): Promise<void> {
  // The bytes are the body: as a JSON argument a paste would cost several characters a byte.
  return invoke('terminal_write', data, { headers: { 'terminal-id': String(id) } });
}

// Tells Rust the terminal has worked through `bytes` more of the output of session `id`: past
// 1 MiB it has not, Rust holds the program.
export function terminalAck(id: number, bytes: number): Promise<void> {
  return invoke('terminal_ack', { id, bytes });
}

// Writes the bytes to every running SSH session and resolves to how many it reached; main
// window only.
export function terminalBroadcast(data: Uint8Array): Promise<number> {
  return invoke('terminal_broadcast', { data: Array.from(data) });
}

// Switches the broadcast; every window hears `terminal-broadcast` with the new state. Main
// window only.
export function terminalSetBroadcast(on: boolean): Promise<void> {
  return invoke('terminal_set_broadcast', { on });
}

export function terminalBroadcastState(): Promise<boolean> {
  return invoke<boolean>('terminal_broadcast_state');
}

export function terminalResize(id: number, cols: number, rows: number): Promise<void> {
  return invoke('terminal_resize', { id, cols, rows });
}

// Ends the program; its TerminalExit still follows on the session's channel.
export function terminalClose(id: number): Promise<void> {
  return invoke('terminal_close', { id });
}

// Ends every session of this window, those of a webview before a reload among them.
export function terminalCloseAll(): Promise<void> {
  return invoke('terminal_close_all');
}

// ─────────────────────────── SFTP of a terminal session (R-1072) ──
// Main window only; each goes over the connection of the running SSH session `session`.

// The entries of `path` on the host; '.' is the login directory.
export function sftpList(session: number, path: string): Promise<SftpListing> {
  return invoke<SftpListing>('sftp_list', { session, path });
}

export function sftpMkdir(session: number, path: string): Promise<void> {
  return invoke('sftp_mkdir', { session, path });
}

// Uploads the files the user picks in the file dialog into `dir`; null once the dialog is
// cancelled. Files that exist there stay and are named in `existing`: sftpUploadDropped with
// the returned `drop` and `overwrite` replaces them.
export function sftpUpload(
  session: number,
  dir: string,
  onProgress: (step: SftpTransfer) => void,
): Promise<SftpUploaded | null> {
  const progress = new Channel<SftpTransfer>(onProgress);
  return invoke<SftpUploaded | null>('sftp_upload', { session, dir, progress });
}

// Uploads what is left of the files of `drop` (event `sftp-drop`, or a sftpUpload) into
// `dir`; only the last drop counts, and a folder in it refuses the whole drop.
export function sftpUploadDropped(
  session: number,
  dir: string,
  drop: number,
  overwrite: boolean,
  onProgress: (step: SftpTransfer) => void,
): Promise<SftpUploaded> {
  const progress = new Channel<SftpTransfer>(onProgress);
  return invoke<SftpUploaded>('sftp_upload_dropped', { session, dir, drop, overwrite, progress });
}

// Downloads the file `path` to where the user saves it; false once the dialog is cancelled.
export function sftpDownload(
  session: number,
  path: string,
  onProgress: (step: SftpTransfer) => void,
): Promise<boolean> {
  const progress = new Channel<SftpTransfer>(onProgress);
  return invoke<boolean>('sftp_download', { session, path, progress });
}

// Stops the transfers running for `session`: the file in work stays as it was, and the call that
// started the transfer fails.
export function sftpCancel(session: number): Promise<void> {
  return invoke('sftp_cancel', { session });
}

// Moves session `id` to this window and `onMessage`; the channel before hears nothing more.
export function terminalAttach(
  id: number,
  onMessage: (message: TerminalMessage) => void,
): Promise<void> {
  const output = new Channel<TerminalMessage>(onMessage);
  return invoke('terminal_attach', { id, output });
}

// Opens session `id` in a window of its own titled `title`, or brings that window to the front.
export function terminalDetach(id: number, title: string): Promise<void> {
  return invoke('terminal_detach', { id, title });
}

// Closes the window of session `id`; main hears `terminal-docked`.
export function terminalDock(id: number): Promise<void> {
  return invoke('terminal_dock', { id });
}

// ─────────────────────────── Embedded RDP ─────────────────────────

// Starts an embedded session; its phases follow as `rdp-session` events, so listen first. A typed
// `password` goes to this session alone; without one Rust takes the stored one. `display` is the
// desktop to start with; without one Rust starts with 1280×720 at 100 %.
export function rdpSessionStart(
  connection: Connection,
  password?: string,
  display?: RdpDisplay,
): Promise<RdpStarted> {
  return invoke<RdpStarted>('rdp_session_start', {
    connection,
    password: password ?? null,
    display: display ?? null,
  });
}

export function rdpSessionStop(sessionId: string): Promise<void> {
  return invoke('rdp_session_stop', { sessionId });
}

// Port and a fresh token for the window that shows screen `screen` of session `sessionId` from
// now on (R-1101); the window before it loses the picture of that screen.
export function rdpSessionAttach(sessionId: string, screen = 0): Promise<RdpAttached> {
  return invoke<RdpAttached>('rdp_session_attach', { sessionId, screen });
}

// Opens screen `screen` of session `sessionId` in a window of its own titled `title`, or brings
// that window to the front; screen 1 is the second monitor of a session across two.
export function rdpDetach(sessionId: string, title: string, screen = 0): Promise<void> {
  return invoke('rdp_detach', { sessionId, title, screen });
}

// The monitors of the system, the one this window is on first (R-1101).
export async function systemMonitors(): Promise<SystemMonitor[]> {
  const [current, all] = await Promise.all([currentMonitor(), availableMonitors()]);
  const at = (m: Monitor, other: Monitor) =>
    m.position.x === other.position.x && m.position.y === other.position.y;
  const first = all.find((m) => current !== null && at(m, current)) ?? all[0];
  if (!first) return [];
  return [first, ...all.filter((m) => m !== first)].map((m) => ({
    x: m.position.x,
    y: m.position.y,
    width: m.size.width,
    height: m.size.height,
    scaleFactor: m.scaleFactor,
  }));
}

// Closes the windows of session `sessionId`, of both its screens; main hears `rdp-docked`.
export function rdpDock(sessionId: string): Promise<void> {
  return invoke('rdp_dock', { sessionId });
}

// Deletes Cisco's OpenH264 library, when the settings turn H.264 off; nothing to do off Linux.
export function openh264Remove(): Promise<void> {
  return invoke('openh264_remove');
}

// Saves the desktop as a PNG where the user chooses; false once the dialog is cancelled.
export function rdpSessionScreenshot(sessionId: string): Promise<boolean> {
  return invoke<boolean>('rdp_session_screenshot', { sessionId });
}

export function rdpSessionInfo(sessionId: string): Promise<RdpSessionInfo> {
  return invoke<RdpSessionInfo>('rdp_session_info', { sessionId });
}

// The main window in or out of full screen, for an RDP tab shown full screen (R-1100).
export function setFullscreen(on: boolean): Promise<void> {
  return getCurrentWindow().setFullscreen(on);
}

// Pins the fingerprint the user confirmed for `identity`; the session then starts again.
export function rdpTrustCertificate(identity: string, fingerprint: string): Promise<void> {
  return invoke('rdp_trust_certificate', { identity, fingerprint });
}

// ─────────────────────────── Password keychain ───────────────────

export function passwordState(connection: Connection): Promise<PasswordState> {
  return invoke<PasswordState>('password_state', { connection });
}

export function savePassword(connection: Connection, password: string): Promise<void> {
  return invoke('save_password', { connection, password });
}

export function deletePassword(connection: Connection): Promise<void> {
  return invoke('delete_password', { connection });
}

// ─────────────────────────── Tunnel (frpc) ────────────────────────

export function refreshTunnel(): Promise<TunnelRefresh> {
  return invoke<TunnelRefresh>('refresh_tunnel');
}

export function stopTunnel(): Promise<void> {
  return invoke('stop_tunnel');
}

export function tunnelStatus(): Promise<TunnelStatus> {
  return invoke<TunnelStatus>('tunnel_status');
}

export function fetchTunnels(): Promise<TunnelMapping[]> {
  return invoke<TunnelMapping[]>('fetch_tunnels');
}

// ─────────────────────────── Ansible ──────────────────────────────

// The backend loads file name and content of the playbook from the signed-in server itself.
// `switches` pick a dry run and the passwords Ansible asks for, in the terminal of the OS. A
// target's connection (resolved, R-1202) is checked there as Verbinden checks it.
export function ansibleRun(
  playbookId: string,
  targets: AnsibleTarget[],
  switches: AnsibleRunSwitches,
): Promise<void> {
  return invoke('ansible_run', {
    playbookId,
    targets,
    check: switches.check,
    askBecomePass: switches.askBecomePass,
    askVaultPass: switches.askVaultPass,
  });
}

// The same run in a pseudo console of cols×rows, main window only; returns the id of the
// session, whose output arrives as for terminalOpenSsh.
export function terminalOpenAnsible(
  playbookId: string,
  targets: AnsibleTarget[],
  switches: AnsibleRunSwitches,
  cols: number,
  rows: number,
  onMessage: (message: TerminalMessage) => void,
): Promise<number> {
  const output = new Channel<TerminalMessage>(onMessage);
  return invoke<number>('terminal_open_ansible', {
    playbookId,
    targets,
    check: switches.check,
    askBecomePass: switches.askBecomePass,
    askVaultPass: switches.askVaultPass,
    cols,
    rows,
    output,
  });
}

// ─────────────────────────── Notifications (SSE) ──────────────────

// Open the long-lived SSE notification stream (tunnelled through Rust because the
// WebView can't EventSource against the self-signed server). The Rust side emits
// a `notification` Tauri event whenever a new notification arrives.
export function startNotificationStream(): Promise<void> {
  return invoke('start_notification_stream');
}

export function stopNotificationStream(): Promise<void> {
  return invoke('stop_notification_stream');
}

export type {
  Connection,
  Settings,
  AuthSession,
  TunnelStatus,
  TunnelMapping,
  ResetOutcome,
  TerminalExit,
};
