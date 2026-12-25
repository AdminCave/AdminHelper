// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

export type ConnectionKind = 'ssh' | 'rdp' | 'web';

export interface Connection {
  id: string;
  /** The display name the server derives (R-1210); without a server the name itself. */
  name: string;
  /** The stored own text of the display name; without a server the name itself. */
  label?: string;
  kind: ConnectionKind;
  host?: string | null;
  url?: string | null;
  port?: number | null;
  username?: string | null;
  domain?: string | null;
  keyPath?: string | null;
  serverId?: string | null;
  tags?: string[];
  notes?: string | null;
  trustCert?: boolean | null;
  lastUsed?: string | null;
  options?: ConnectionOptions | null;
}

export type SshForwardKind = 'L' | 'R' | 'D';
export type SshAuthMethod = 'key' | 'agent' | 'password';

export interface SshForward {
  type: SshForwardKind;
  listen: string;
  target?: string | null;
}

export interface SshOptions {
  jumpHost?: string | null;
  forwards?: SshForward[];
  agentForwarding?: boolean | null;
  compression?: boolean | null;
  keepalive?: number | null;
  authMethod?: SshAuthMethod | null;
}

export type RdpAudio = 'local' | 'remote' | 'off';

export interface RdpConnectionOptions {
  scalingMode?: 'auto' | 'normal' | 'hdpi' | null;
  windowMode?: 'fit' | 'fullscreen' | 'multimon' | 'custom' | null;
  customSize?: string | null;
  performanceProfile?: 'auto' | 'lan' | 'broadband' | 'low' | null;
  drives?: boolean | null;
  audio?: RdpAudio | null;
  printers?: boolean | null;
  gateway?: string | null;
  nla?: boolean | null;
  clipboard?: boolean | null;
}

// `options` of the server API (R-1066), the same shape as the desktop model.
export interface ConnectionOptions {
  ssh?: SshOptions | null;
  rdp?: RdpConnectionOptions | null;
}

/** The platform a server runs (R-1594); null: not chosen. */
export type ServerPlatform = 'linux' | 'windows' | 'freebsd' | 'opnsense' | 'other';

export interface Server {
  id: string;
  name: string;
  /** Where the server is reached: its own hostname, else its name (R-1210). */
  hostname: string;
  /** True when an own hostname is stored, false when the address follows the name. */
  customHostname?: boolean;
  osType?: ServerPlatform | null;
  tags?: string[];
  notes?: string | null;
  connections?: Connection[];
  frpTunnels?: FrpTunnel[];
  createdAt?: string | null;
}

export interface ServerInput {
  name: string;
  hostname: string;
  os_type: ServerPlatform | null;
  tags: string[];
  notes: string;
}

// info: a hint without an alarm (R-1280); host and group lights count it like ok.
export type MonStatus = 'ok' | 'info' | 'warning' | 'critical' | 'unknown' | 'pending';

export interface MonCheckSummary {
  id: string;
  serverId?: string | null;
  state?: { status?: MonStatus } | null;
}

export interface TemplateAssignment {
  templateId: string;
  serverId: string;
  id?: string;
  serverHostname?: string;
  serverName?: string;
  templateName?: string | null;
  // 'manual' = user-created, 'tag' = materialized by the monitoring tag-sync.
  source?: 'manual' | 'tag';
  // Template checks deleted on this server; the template sync leaves them deleted.
  removedChecks?: number;
}

export interface Playbook {
  id: string;
  name: string;
  filename: string;
  description?: string | null;
  tags?: string[];
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface PlaybookContent {
  content: string;
}

export interface PlaybookInput {
  name: string;
  filename: string;
  description: string;
  tags: string[];
  content: string;
}

export interface FrpConfig {
  id: string;
  name: string;
  serverAddr: string;
  bindPort: number | null;
  vhostHttpsPort?: number | null;
  authToken?: string | null;
  subdomainHost?: string | null;
  maxPortsPerClient?: number | null;
  dashboardPort?: number | null;
  dashboardUser?: string | null;
  dashboardPassword?: string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export type FrpTunnelType = 'stcp' | 'https';
export type FrpProtocol = 'ssh' | 'rdp' | 'web';

export interface FrpTunnel {
  id: string;
  serverId: string;
  frpConfigId: string;
  /** The display name the server derives (R-1210): "{server} · {label|SSH|RDP|Web} (FRP)". */
  name: string;
  /** The stored own text of the display name, '' for none. */
  label?: string;
  tunnelType: FrpTunnelType;
  protocol: FrpProtocol;
  localIp: string | null;
  localPort: number;
  secretKey?: string | null;
  customDomains?: string | null;
  visitorPort?: number | null;
  connectionId?: string | null;
  enabled: boolean | null;
  tags?: string[];
  createdAt?: string | null;
}

export interface FrpTunnelInput {
  server_id: string;
  frp_config_id: string;
  name: string;
  /** The own text of the display name (R-1210); a server from before ignores it. */
  label?: string;
  tunnel_type: FrpTunnelType;
  protocol: FrpProtocol;
  local_ip: string;
  local_port: number;
  secret_key?: string | null;
  custom_domains?: string | null;
  visitor_port?: number | null;
  auto_create_connection: boolean;
  auto_connection_username?: string | null;
  /** For a web tunnel's connection (R-1540); a server from before ignores them. */
  auto_connection_scheme?: 'http' | 'https';
  auto_connection_path?: string | null;
  tags: string[];
}

export interface FrpStatusProxy {
  name: string;
  type: string;
  status: string;
  curConns: number;
  clientVersion?: string;
  todayTrafficIn: number;
  todayTrafficOut: number;
  lastStartTime?: string;
  lastCloseTime?: string;
  /** The tunnel the proxy belongs to; its `name` is the display name the server derives (R-1210). */
  tunnel?: { id: string; name: string } | null;
}

export interface FrpStatus {
  proxies: FrpStatusProxy[];
  total?: number;
  error?: string | null;
}

export interface FrpProvisionToken {
  id: string;
  serverId: string;
  expiresAt: string | null;
  usedAt?: string | null;
  isValid: boolean;
  createdAt?: string | null;
}

export interface FrpProvisionTokenCreateResult {
  token: string;
  expiresAt: string | null;
  serverId: string;
  serverName: string;
}

// ── Provisioning catalog and progress (GET /api/provisioning/platforms,
// GET /api/servers/:id/provision/progress) ───────────────────────────────
export type ProvisionPlatformId = 'linux' | 'windows' | 'freebsd' | 'opnsense';
export type ProvisionAction = 'install' | 'update' | 'reregister' | 'remove';

// Kinds stay `string` on purpose: the server may name a shell or value kind this desktop does
// not know, and command.ts then builds no command instead of guessing.
export interface ProvisionCommandArg {
  flag: string;
  value: string;
  optional: boolean;
  mode: string | null;
}

export interface ProvisionCommandSpec {
  action: string;
  shell: string;
  base: string;
  args: ProvisionCommandArg[];
}

export interface ProvisionPort {
  port: number;
  purpose: string;
  tunnelOnly: boolean;
}

export interface ProvisionPlatform {
  id: string;
  available: boolean;
  reason: string | null;
  versions: string[];
  arch: string[];
  abis: string[];
  prerequisites: { systems: string[]; ports: ProvisionPort[] };
  commands: ProvisionCommandSpec[];
  doc: { de: string; en: string } | null;
}

export interface ProvisionPlatformsResponse {
  platforms: ProvisionPlatform[];
}

export interface ProvisionHostFacts {
  os: string | null;
  platform: string | null;
  platformVersion: string | null;
}

export interface ProvisionProgress {
  token: { createdAt: string | null; usedAt: string | null; expiresAt: string | null } | null;
  certificate: { issuedAt: string | null } | null;
  report: { lastReportAt: string | null; hostFacts: ProvisionHostFacts | null } | null;
  monitoringReachable: boolean;
  tunnel: { configured: boolean; connected: boolean | null };
  reportedPlatform: string | null;
  platformMismatch: boolean;
}

// ── Monitoring (full payloads from the monitoring service) ──────────────
export type MonitorCheckType =
  | 'ping'
  | 'tcp'
  | 'http'
  | 'agent_ping'
  | 'agent_resources'
  | 'service_process'
  | 'proxmox_backup'
  | 'zfs_health'
  | 'docker_health'
  | 'smart_health'
  | 'disk_forecast'
  | 'system_state'
  | 'probe'
  | 'central';

export type MonitorSeverity = 'critical' | 'warning' | 'info';
export type MonitorInterval = '1m' | '5m' | '15m' | '30m' | '1h' | '6h' | '12h' | '24h';
export type AlertChannel = 'webhook' | 'email';

export interface MonitorCheckConfig {
  // ping / tcp / http
  target?: string;
  port?: number;
  timeout?: number;
  url?: string;
  method?: string;
  expected_status?: number;
  verify_ssl?: boolean;
  search_string?: string;

  // agent_ping
  stale_minutes?: number;
  server_id?: string;

  // agent_resources
  cpu_warn?: number;
  cpu_crit?: number;
  memory_warn?: number;
  memory_crit?: number;
  disk_warn?: number;
  disk_crit?: number;
  // A disk's percentage alarm counts only below this many GB free; 0 turns it off.
  disk_min_free_gb?: number;
  // ignore_mounts and disk_overrides name exact mount paths.
  ignore_mounts?: string[];
  disk_overrides?: Record<string, { warn?: number; crit?: number; min_free_gb?: number }>;
  swap_warn?: number;
  swap_crit?: number;
  inode_warn?: number;
  inode_crit?: number;
  // Per CPU (load_5m / cpu_count), not a percentage.
  load_warn?: number;
  load_crit?: number;
  temp_warn?: number;
  temp_crit?: number;
  hysteresis_pp?: number;
  temp_overrides?: Record<string, { warn?: number; crit?: number }>;

  // service_process
  mode?: 'auto' | 'list';
  services?: string[];
  ignore?: string[];

  // proxmox_backup
  max_backup_age_hours?: number;
  exclude_vmids?: number[];
  exclude_stopped?: boolean;

  // zfs_health
  capacity_warn?: number;
  capacity_crit?: number;

  // zfs_health, docker_health and proxmox_backup; absent means true.
  alert_on_unavailable?: boolean;

  // docker_health
  ignore_containers?: string[];
  check_restarts?: boolean;

  // disk_forecast
  window_hours?: number;
  min_history_hours?: number;
  warn_hours?: number;
  crit_hours?: number;

  // smart_health
  reallocated_warn?: number;
  reallocated_crit?: number;
  pending_warn?: number;
  pending_crit?: number;
  nvme_spare_warn?: number;
  nvme_spare_crit?: number;
  nvme_used_warn?: number;
  nvme_used_crit?: number;
  temp_hdd_warn?: number;
  temp_hdd_crit?: number;
  temp_ssd_warn?: number;
  temp_ssd_crit?: number;
  temp_nvme_warn?: number;
  temp_nvme_crit?: number;
  ignore_devices?: string[];

  // system_state; absent means true.
  check_reboot?: boolean;
  check_time_sync?: boolean;
  check_security_updates?: boolean;
  check_oom?: boolean;

  [key: string]: unknown;
}

export interface MonitorResourceDisk {
  mount: string;
  percent: number;
  used_gb?: number;
  total_gb?: number;
  // From agent v3 (R-0423) on; inodes_percent only on Linux for a filesystem with inodes.
  free_gb?: number | null;
  inodes_percent?: number | null;
  // A mount from ignore_mounts: listed with its usage, but not rated.
  ignored?: boolean;
}

export interface MonitorResourceTemp {
  sensor: string;
  temp_c: number;
  high: number;
  critical: number;
}

export interface MonitorResourceDetails {
  cpu?: number | null;
  memory?: number | null;
  memory_used_mb?: number;
  memory_total_mb?: number;
  // From agent v3 (R-0423) on, Linux and FreeBSD; swap_total_mb 0 is a host without a swap device.
  swap?: number | null;
  swap_total_mb?: number | null;
  swap_used_mb?: number | null;
  cpu_count?: number | null;
  load_per_cpu?: number | null;
  // false in a container, whose load_5m is the host's: the checker leaves the
  // load unrated. Missing on a host or a VM.
  load_rated?: boolean;
  // The checker's rating per metric (cpu, memory, swap, load, load_shed,
  // disk:<mount>, inode:<mount>, temp:<sensor>); a metric it does not name is ok.
  // load_shed is only ever 'warning': a host that sheds load is still measured in
  // its core. Details written before the per-metric hysteresis carry none.
  problems?: Record<string, 'warning' | 'critical'>;
  disks?: MonitorResourceDisk[];
  temperatures?: MonitorResourceTemp[];
}

export interface MonitorServiceDetails {
  mode?: 'auto' | 'list';
  failed?: string[];
  enabled_inactive?: string[];
  // Only with the agent's service counts; agents before R-0418 send none.
  active_count?: number;
  total?: number;
  // Details written before R-0418 carry running alone, without state.
  watched?: { name: string; state?: 'running' | 'down' | 'nodata'; running?: boolean }[];
}

export interface MonitorContainerDetails {
  // Details written before R-0419 carry neither. available false: the agent could
  // not read docker (error is the code), and containers is empty.
  available?: boolean;
  error?: string | null;
  containers?: {
    // id, reason, exit_code and restart_count also come with R-0419.
    id?: string | null;
    name: string;
    image?: string;
    state: string;
    // stopped: ended on purpose; the server counts it as ok.
    category: 'ok' | 'warning' | 'critical' | 'stopped';
    reason?: string | null;
    exit_code?: number | null;
    restart_count?: number | null;
  }[];
}

export interface MonitorBackupDetails {
  // Details written before R-0492 carry neither. available false: the agent could
  // not read Proxmox (error is the code), and vms is empty.
  available?: boolean;
  error?: string | null;
  vms?: {
    vmid: number;
    name: string;
    type?: string;
    backupStatus: 'ok' | 'outdated' | 'missing';
    ageHours?: number;
  }[];
}

export interface MonitorZfsDetails {
  // Details written before R-0419 carry neither. available false: the agent could
  // not read zpool (error is the code), and pools is empty.
  available?: boolean;
  error?: string | null;
  pools?: {
    name: string;
    health: string;
    capacityPercent: number;
  }[];
}

export interface MonitorSmartDetails {
  disks?: {
    device: string;
    kind?: string;
    protocol?: string;
    model?: string;
    category?: 'ok' | 'warning' | 'critical';
    temp_c?: number;
    temp_warn?: number;
    temp_crit?: number;
    power_on_hours?: number;
    available_spare_pct?: number;
    percentage_used?: number;
    reallocated_sectors?: number;
    pending_sectors?: number;
    critical_warning_bits?: string[];
    // The agent left the disk asleep (R-1569): the values are its last read state, from read_at.
    standby?: boolean;
    // When the values were read (RFC 3339 UTC); missing on a sleeping disk never read.
    read_at?: string;
  }[];
}

export interface MonitorForecastDetails {
  // Field names match the disk_forecast checker's _details verbatim.
  mounts?: {
    mount: string;
    percent?: number;
    rate_pp_per_hour?: number;
    hours_left?: number | null;
    note?: string;
  }[];
}

export interface MonitorSystemStateDetails {
  // Field names match the system_state checker's _details verbatim. null: the
  // agent could not determine the point; all null without the block (agent
  // before report version 3, Windows).
  reboot_required?: boolean | null;
  time_synchronized?: boolean | null;
  security_updates?: number | null;
  oom_kills?: number | null;
  // The checker's rating (reboot, time_sync, security_updates, oom): a point it
  // does not name is no problem, even with a bad value (switched off, or the
  // clock in the first 15 minutes of uptime).
  problems?: string[];
}

export type MonitorCheckDetails =
  | MonitorResourceDetails
  | MonitorServiceDetails
  | MonitorContainerDetails
  | MonitorBackupDetails
  | MonitorZfsDetails
  | MonitorSmartDetails
  | MonitorForecastDetails
  | MonitorSystemStateDetails
  | MonitorHttpDetails
  | MonitorProbeDetails
  | Record<string, unknown>;

export interface MonitorCheckState {
  checkId?: string;
  status?: MonStatus;
  message?: string | null;
  lastCheck?: string | null;
  since?: string | null;
  failCount?: number | null;
  notifiedStatus?: string | null;
  details?: MonitorCheckDetails | null;
}

export interface MonitorCheck {
  id: string;
  name: string;
  serverId?: string | null;
  checkType: MonitorCheckType;
  interval: MonitorInterval;
  severity: MonitorSeverity;
  consecutiveFails?: number | null;
  consecutiveOks?: number;
  description?: string | null;
  enabled: boolean | null;
  config?: MonitorCheckConfig;
  state?: MonitorCheckState | null;
  templateId?: string | null;
  templateDefId?: string | null;
  // Template fields the user changed, which the template sync keeps; named as in
  // the request body (snake_case, e.g. 'check_type'), not as the fields above.
  overriddenFields?: string[];
  moduleId?: string | null;
  moduleInstance?: string | null;
  /** The catalog check this module check came from (`MonitorCatalogCheck.key`). */
  moduleCheckKey?: string | null;
  silent?: boolean;
  /** Status answers only: why this check does not alert right now. */
  mutedReason?: MonitorMutedReason | null;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export type MonitorMutedReason = 'silent check' | 'maintenance window' | 'host down';

// ── Monitoring objects (R-1559, R-1560): GET /objects, /objects/history ──
/** The object vocabulary of the monitoring service (app.objects.SEVERITY), worst first. */
export type MonitorObjectStatus =
  'critical' | 'warning' | 'unknown' | 'info' | 'not_collected' | 'ok';

/** A value the object's check named for it at its last run: shown, not rated again. `below`:
 *  warn and crit are lower bounds. `status` is what the check rated the value, if it did. */
export interface MonitorObjectMetric {
  key: string;
  value: number | string;
  unit: string | null;
  warn: number | null;
  crit: number | null;
  below: boolean | null;
  status: MonitorObjectStatus | null;
}

export interface MonitorObjectAttribute {
  key: string;
  value: string;
}

/** What keeps an object out: a setting of its check (`setting` names it) or an exception
 *  (`id`, `scopeKind`, `reason`); the fields of the other source are null. */
export interface MonitorObjectException {
  source: 'setting' | 'exception';
  effect: 'skip' | 'no_rating' | 'no_notify';
  setting: string | null;
  id: string | null;
  scopeKind: MonitorExceptionScope | null;
  reason: string | null;
  /** Object exceptions only: the pattern names objects by a name another one can take. */
  unstable: boolean | null;
}

export interface MonitorObject {
  checkId: string;
  checkName: string;
  serverId: string | null;
  key: string;
  kind: string;
  name: string;
  status: MonitorObjectStatus;
  reason: string;
  since: string;
  badSince: string | null;
  stable: boolean;
  goneAt: string | null;
  lastCheck: string | null;
  exception: MonitorObjectException | null;
  /** Empty without values and while a skip keeps the check from running. */
  metrics: MonitorObjectMetric[];
  attributes: MonitorObjectAttribute[];
  /** The object exception pattern that names this object alone (its name, a disk's device
   *  or a guest's VMID, wildcards escaped); null for a kind no exception takes. */
  pattern: string | null;
}

// ── Monitoring exceptions (R-1885, R-1826): /exceptions ──
/** Where an exception applies (schemas.EXCEPTION_SCOPES). */
export type MonitorExceptionScope =
  'object' | 'rule' | 'check' | 'check_type' | 'server' | 'tag' | 'cluster' | 'all';
export type MonitorExceptionEffect = 'skip' | 'no_rating' | 'no_notify';
export type MonitorExceptionDuration = 'permanent' | 'once' | 'weekly';
/** active: it applies now; resting: it may apply again; ended: for good. */
export type MonitorExceptionState = 'active' | 'resting' | 'ended';
/** Why an exception does not apply now (exception_scope.exception_state). Ended: by a user
 *  (`ended`), by the system (`bound_changed`, `bound_missing`) or past its end (`expired`);
 *  resting: the rest. */
export type MonitorExceptionStateReason =
  | 'ended'
  | 'bound_changed'
  | 'bound_missing'
  | 'expired'
  | 'disabled'
  | 'not_started'
  | 'outside_window'
  | 'condition_unmet'
  | 'condition_no_data';
/** Why an exception is up for review: its condition's object is gone, taken over from a
 *  check setting, permanent for long, or no object it names is present. */
export type MonitorExceptionReviewReason =
  'condition_gone' | 'migrated' | 'permanent_old' | 'no_object';

/** The condition an exception applies under: `field` of the object `objectKey` of check
 *  `checkId`, on the exception's server, has `value`. */
export interface MonitorExceptionCondition {
  checkId: string | null;
  objectKey: string;
  field: string | null;
  value: string | null;
}

export interface MonitorException {
  id: string;
  scopeKind: MonitorExceptionScope;
  /** The check id (object, rule, check), the check type, the server id, the tag or the
   *  name of the cluster. */
  scopeValue: string | null;
  serverId: string | null;
  objectKind: string | null;
  objectPattern: string | null;
  unstable: boolean;
  effect: MonitorExceptionEffect;
  durationKind: MonitorExceptionDuration;
  startsAt: string | null;
  endsAt: string | null;
  weekdays: number[];
  startTime: string | null;
  durationMinutes: number | null;
  timezone: string;
  reason: string | null;
  enabled: boolean;
  /** `maintenance`: written through the /maintenance facade; `migration`: taken over from a
   *  check setting or a maintenance window, without createdBy. */
  origin: 'api' | 'maintenance' | 'migration';
  createdAt: string | null;
  createdBy: string | null;
  createdById: string | null;
  updatedAt: string | null;
  updatedBy: string | null;
  updatedById: string | null;
  endedAt: string | null;
  endedBy: string | null;
  endedById: string | null;
  ruleKey: string | null;
  tag: string | null;
  boundMetric: string | null;
  /** The value the binding holds; null for one that cannot be read. */
  boundValue: number | string | null;
  condition: MonitorExceptionCondition | null;
  reviewedAt: string | null;
  reviewedBy: string | null;
  reviewedById: string | null;
  state: MonitorExceptionState;
  stateReason: MonitorExceptionStateReason | null;
  /** The objects it takes in now. */
  affected: number;
  reviewReason: MonitorExceptionReviewReason | null;
}

export interface MonitorExceptionConditionInput {
  check_id: string;
  object_key: string;
  field: string;
  value: string;
}

/** Create and full update (PUT) of an exception. bound_value: the value the caller saw;
 *  another one reported now is a 409, null takes the one reported now. */
export interface MonitorExceptionInput {
  scope_kind: MonitorExceptionScope;
  scope_value: string | null;
  object_kind: string | null;
  object_pattern: string | null;
  effect: MonitorExceptionEffect;
  duration_kind: MonitorExceptionDuration;
  starts_at: string | null;
  ends_at: string | null;
  weekdays: number[];
  start_time: string | null;
  duration_minutes: number | null;
  timezone: string;
  reason: string | null;
  enabled: boolean;
  rule_key: string | null;
  tag: string | null;
  bound_metric: string | null;
  bound_value: number | string | null;
  condition: MonitorExceptionConditionInput | null;
}

export interface MonitorObjectHistoryEvent {
  at: string;
  oldStatus: string;
  newStatus: string;
}

export type MonitorRuleScalar = string | number | boolean;

/** A catalog rule of a module's probe check as it rates (free form on the wire,
 *  catalog.model.Rule): `key` names it in the overrides, else `<field>.<level>`; an option
 *  left unset is left out. */
export interface MonitorCheckRule {
  field: string;
  op: string;
  value: MonitorRuleScalar | MonitorRuleScalar[];
  level: string;
  /** The field missing from the result is ok, not unknown. */
  if_absent?: 'ok';
  /** The rule does not apply while this field of the same result has this value. */
  unless?: { field: string; value: MonitorRuleScalar };
  key?: string;
  clear?: number;
  /** The rule rates only while this condition holds (`check`: another probe check). */
  when?: {
    field: string;
    op: string;
    value: MonitorRuleScalar | MonitorRuleScalar[];
    check?: string;
    max_age?: number;
  };
}

/** The admin's parts of one catalog rule; a part left out is the catalog's. */
export interface MonitorRuleOverride {
  value?: MonitorRuleScalar | MonitorRuleScalar[];
  clear?: number | null;
  level?: string;
  enabled?: boolean;
}

/** Where the last catalog update met an override. */
export interface MonitorRuleConflict {
  key: string;
  kind: 'both_changed' | 'removed' | 'redefined' | 'clear_dropped';
  part: 'value' | 'clear' | 'level' | null;
  at: string;
}

/** GET /checks/{id}/rules. A frozen check keeps the rules from before the rule layer:
 *  `effective` only, no catalog, no overrides. */
export interface MonitorCheckRules {
  checkId: string;
  frozen: boolean;
  catalog: MonitorCheckRule[];
  overrides: Record<string, MonitorRuleOverride>;
  effective: MonitorCheckRule[];
  conflicts: MonitorRuleConflict[];
}

/** HTTP check over https with cert verification on: the first https hop's certificate. */
export interface MonitorCertDetails {
  /** Unix seconds, like `not_after` of the agent's `tls` and `certfile` sensors. */
  not_before: number;
  not_after: number;
  issuer: string | null;
  subject_cn: string | null;
}

export interface MonitorHttpDetails {
  cert?: MonitorCertDetails;
}

/** How the agent ran a probe, or why it did not (checkers/probe.py). */
export type MonitorProbeStatus =
  | 'ok'
  | 'error'
  | 'denied'
  | 'no_credential'
  | 'not_allowed'
  | 'unsupported'
  | 'ambiguous_target'
  | 'invalid';

export type MonitorProbeValue = number | string | boolean | null;

export interface MonitorProbeDetails {
  ts: number | null;
  /** A `MonitorProbeStatus`, any other text the agent sent, or null when it sent none. */
  status: string | null;
  error: string | null;
  measured_ts: number | null;
  values: Record<string, MonitorProbeValue>;
  baseline: Record<string, MonitorProbeValue> | null;
  problems: string[];
}

/** `GET /status/summary`; the two time fields feed the "no result" warning. */
export interface MonitoringStatusSummary {
  total: number;
  ok: number;
  warning: number;
  critical: number;
  unknown: number;
  pending: number;
  info: number;
  lastResultAt: string | null;
  minIntervalS: number | null;
}

/** One agent collector over the last hour; null where its series has no point. */
export interface MonitorCollectorCost {
  collector: string;
  durationMs: number | null;
  cpuMs: number | null;
  timeouts: number | null;
  factor: number | null;
  throttled: boolean | null;
}

export interface MonitorServerCosts {
  serverId: string;
  window: string;
  collectors: MonitorCollectorCost[];
}

/** One service of the agent's inventory as it sent it: text values only, and a field
 * the platform does not report is missing (sc query knows no restarts, rc(8) no result). */
export interface MonitorServiceEntry {
  unit: string;
  active_state?: string;
  enabled_state?: string;
  /** The target of an alias (enabled_state "alias"), which carries the state. */
  alias_of?: string;
  sub_state?: string;
  result?: string;
  /** "status=1" or "signal=SIGKILL". */
  exit?: string;
  /** ISO time with zone of the last state change. */
  since?: string;
  restarts?: string;
  memory_bytes?: string;
}

/** The redacted error lines of a failed service. */
export interface MonitorServiceLog {
  since: string | null;
  collectedAt: string | null;
  lines: string[];
}

export interface MonitorServiceInventory {
  serverId: string;
  /** null until the agent's first report with the inventory. */
  reportedAt: string | null;
  /** The switch for the error lines of this server. */
  logLines: boolean;
  services: MonitorServiceEntry[];
  /** By unit; empty while logLines is off. */
  logs: Record<string, MonitorServiceLog>;
}

export interface MonitorCatalogCredential {
  slot: string;
  use: string;
}

export interface MonitorCatalogCheck {
  key: string;
  name: string;
  sensor: string;
  /** Seconds. */
  interval: number;
  fields: string[];
  testObject: boolean;
  credential: MonitorCatalogCredential | null;
}

/** One figure on a module's card: `field` of the instance's check `checkKey`. */
export interface MonitorCatalogCardEntry {
  checkKey: string;
  field: string;
  label: string;
}

export interface MonitorCatalogModule {
  id: string;
  name: string;
  version: number;
  description: string;
  instance: string;
  checks: MonitorCatalogCheck[];
  card: MonitorCatalogCardEntry[];
}

export interface MonitorCatalog {
  version: string;
  modules: MonitorCatalogModule[];
}

export interface MonitorDiscovery {
  serverId: string;
  scannedAt: string | null;
  nextScanAt: string | null;
  scanRequestedAt: string | null;
  inventory: Record<string, unknown>;
  /** `<module>/<instance>/<slot>` the agent holds a secret for; never the values. */
  credentials: string[];
}

export type MonitorFindingKind = 'new' | 'changed' | 'gone';
export type MonitorFindingStatus = 'open' | 'adopted' | 'dismissed';

export interface MonitorFinding {
  id: string;
  serverId: string;
  moduleId: string;
  /** null once the catalog no longer has the module. */
  moduleName: string | null;
  instanceKey: string;
  kind: MonitorFindingKind;
  status: MonitorFindingStatus;
  summary: Record<string, unknown>;
  catalogVersion: string;
  firstSeen: string | null;
  lastSeen: string | null;
  decidedAt: string | null;
  /** Ids of the instance's checks that do not alert yet. */
  silentChecks: string[];
  /** Ids of the instance's checks whose catalog check is gone. */
  droppedChecks: string[];
  /** Ids of the instance's checks the catalog changed; adopting updates them. Absent
   * from a server before the catalog updates. */
  updatableChecks?: string[];
}

/** The container each compose service runs in (`summary.containers` of a compose finding). */
export type MonitorFindingContainers = Record<string, string>;

export interface MonitorAdoptResult {
  finding: MonitorFinding;
  enabledChecks: string[];
  disabledChecks: string[];
  skippedChecks: { key: string; reason: string }[];
  /** Ids of the checks adopting brought to the catalog's new definition. */
  updatedChecks?: string[];
}

export interface MonitorAdoptAllResult {
  adopted: MonitorAdoptResult[];
  failed: { findingId: string; reason: string }[];
}

export interface MonitorCheckInput {
  name: string;
  server_id: string | null;
  check_type: MonitorCheckType;
  interval: MonitorInterval;
  severity: MonitorSeverity;
  consecutive_fails: number;
  consecutive_oks: number;
  description: string | null;
  config: MonitorCheckConfig;
}

export interface MonitoringMetricSeries {
  metric?: { __name__?: string; mount?: string; sensor?: string; [k: string]: string | undefined };
  values: [number, string][];
}

export interface MaintenanceWindow {
  id: string;
  serverId?: string | null;
  note?: string | null;
  kind: 'once' | 'weekly';
  startsAt?: string | null;
  endsAt?: string | null;
  weekdays?: number[];
  startTime?: string | null;
  durationMinutes?: number | null;
  timezone: string;
  enabled: boolean | null;
  createdAt?: string | null;
}

export interface MaintenanceInput {
  server_id: string | null;
  note: string | null;
  kind: 'once' | 'weekly';
  starts_at: string | null;
  ends_at: string | null;
  weekdays: number[];
  start_time: string | null;
  duration_minutes: number | null;
  timezone: string;
  enabled: boolean;
}

export interface MonitoringMetricsResponse {
  checkId?: string;
  checkType?: string;
  period?: string;
  data?: MonitoringMetricSeries[];
  statusHistory?: MonitoringMetricSeries[];
}

/** [unix seconds, value]; value null where the history grid point has no sample. */
export type HistoryPoint = [number, number | null];

export interface HistorySeries {
  cpu: HistoryPoint[];
  ram: HistoryPoint[];
  swap: HistoryPoint[];
  loadPerCpu: HistoryPoint[];
  /** Mbit/s from the agent's byte counters; empty without network data. */
  netIn: HistoryPoint[];
  netOut: HistoryPoint[];
  disks: Record<string, HistoryPoint[]>;
}

/** One metric of every server with agent data on one grid (`GET /status/compare`). */
export interface ServerCompare {
  metric: string;
  period: string;
  step: number;
  start: number;
  end: number;
  servers: { serverId: string; points: HistoryPoint[] }[];
}

export interface ServerHistory {
  serverId: string;
  period: string;
  step: number;
  start: number;
  end: number;
  series: HistorySeries;
  previous: HistorySeries | null;
  thresholds: Record<string, { warn: number; crit: number }>;
  events: { at: number; checkId: string; checkName: string; status: string }[];
  maintenance: { start: number; end: number; note: string | null }[];
}

export interface AlertChannelConfig {
  url?: string;
  recipients?: string[];
  to?: string;
  smtp_host?: string;
  smtp_port?: number;
  [key: string]: unknown;
}

export interface AlertRule {
  id: string;
  name: string;
  channel: AlertChannel;
  matchSeverity?: MonitorSeverity | null;
  matchServerId?: string | null;
  cooldownMinutes: number | null;
  channelConfig?: AlertChannelConfig;
  enabled: boolean | null;
  templateId?: string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface AlertRuleInput {
  name: string;
  channel: AlertChannel;
  match_severity: MonitorSeverity | null;
  match_server_id: string | null;
  cooldown_minutes: number;
  channel_config: AlertChannelConfig;
}

export interface AlertLogEntry {
  id: number;
  sentAt: string;
  alertRuleId: string;
  checkId: string;
  oldStatus: MonStatus;
  newStatus: MonStatus;
  success: boolean;
  error?: string | null;
}

// ── Notifications (server-side notification hub) ─────────────────────────────

export type NotificationSeverity = 'info' | 'warning' | 'critical';
export type NotificationScopeType = 'all' | 'tag' | 'server';
export type IncidentState = 'open' | 'acked' | 'resolved';

// One bell-feed entry (mirrors the server's incidents.feed_rows). The incident fields are
// optional because a server before R-1079 sends none of them; they are null for a row without
// an incident and for one whose servers the reader no longer sees.
export interface NotificationItem {
  id: number;
  createdAt: string | null;
  severity: NotificationSeverity;
  category: string;
  eventType: string;
  title: string;
  body?: string | null;
  sourceType?: string | null;
  sourceId?: string | null;
  read: boolean;
  readAt?: string | null;
  incidentId?: number | null;
  state?: IncidentState | null;
  count?: number | null;
  ackedBy?: string | null;
  resolvedBy?: string | null;
  // The last ping of the row: a ping moves it up and sets it unread again.
  notifiedAt?: string | null;
  muted?: boolean;
  mutedUntil?: string | null;
  muteSource?: 'incident' | 'server' | null;
}

export type IncidentEntryKind =
  'triggered' | 'notified' | 'escalated' | 'acked' | 'resolved' | 'reopened' | 'note';

export interface IncidentEntry {
  id: number;
  at: string;
  kind: IncidentEntryKind;
  // The username; null: done by the hub itself, or a deleted user.
  actor: string | null;
  text: string | null;
  // 'ok' is written by the hub for a recovery entry.
  severity: NotificationSeverity | 'ok' | null;
  serverId: string | null;
}

export interface IncidentServer {
  id: string;
  name: string;
  // A bundle member's recovery; null while it is down, and for a single incident.
  recoveredAt: string | null;
}

// What one alert rule of the monitoring service did with the incident's last event.
export interface IncidentRule {
  name: string;
  channel: string;
  ok: boolean;
}

// An incident as its reader may see it: only the servers they see, the history without
// entries of the others.
export interface IncidentDetail {
  id: number;
  state: IncidentState;
  severity: NotificationSeverity;
  category: string;
  eventType: string;
  title: string;
  body: string | null;
  sourceType: string | null;
  sourceId: string | null;
  count: number;
  firstAt: string;
  lastAt: string;
  ackedBy: string | null;
  ackedAt: string | null;
  resolvedBy: string | null;
  resolvedAt: string | null;
  bundle: boolean;
  servers: IncidentServer[];
  // null: the sender reports no rules (only the monitoring service does).
  rules: IncidentRule[] | null;
  channels: ('bell' | 'email' | 'ntfy' | 'telegram' | 'webhook')[];
  history: IncidentEntry[];
  // The reader sees every server of it: acknowledge, resolve, reopen, note.
  canAct: boolean;
  row: NotificationItem;
}

export interface IncidentAckResult {
  updated: number;
  // Not acknowledged: not the caller's, not seen in full, or not open.
  skipped: number[];
}

export interface NotificationServerMute {
  serverId: string;
  until: string;
}

// One per-user subscription rule (mirrors NotificationSubscription.to_dict()). It decides what
// reaches the bell; which channels a ping goes to is the matrix of NotificationPrefs (R-1080).
export interface NotificationSubscription {
  id: number;
  userId: number;
  scopeType: NotificationScopeType;
  scopeRef?: string | null;
  minSeverity: NotificationSeverity;
  categories?: string | null; // JSON array string, or null = every category
  enabled: boolean;
}

export type NotificationChannel = 'desktop' | 'email' | 'ntfy' | 'telegram' | 'webhook';
// The row of the matrix: the severity of the ping, ok for the all-clear.
export type NotificationMatrixRow = NotificationSeverity | 'ok';
export type NotificationMatrix = Record<NotificationMatrixRow, NotificationChannel[]>;

// Which channels the server can deliver (e-mail only with SMTP, Telegram only with a bot token).
export interface NotificationAvailableChannels {
  desktop: boolean;
  email: boolean;
  ntfy: boolean;
  telegram: boolean;
  webhook: boolean;
}

// Quiet hours in the person's zone, across midnight when end is earlier (R-1081).
export interface NotificationQuiet {
  enabled: boolean;
  start: string; // HH:MM
  end: string; // HH:MM
  critical: boolean; // critical pings pass the quiet hours and do not disturb
}

export interface NotificationEscalation {
  enabled: boolean;
  minutes: 5 | 10 | 30;
  channel: NotificationTestChannel | null;
}

export type NotificationDigest = 'off' | 'daily' | 'weekly';

// The fields of R-1080 and R-1081 are optional: a server before them sends none of them.
export interface NotificationPrefs {
  email: string | null;
  telegramChatId: string | null;
  ntfyUrl?: string | null;
  webhookUrl?: string | null;
  matrix?: NotificationMatrix;
  disabledChannels?: NotificationChannel[];
  mutedCategories?: string[];
  available?: NotificationAvailableChannels;
  timezone?: string;
  quiet?: NotificationQuiet;
  escalation?: NotificationEscalation;
  digest?: NotificationDigest;
  soundCritical?: boolean;
  subscriptions: NotificationSubscription[];
}

// PUT payload (snake_case — the server schema). categories is a string array
// here; the server stores it as a JSON string.
export interface NotificationSubscriptionInput {
  scope_type: NotificationScopeType;
  scope_ref?: string | null;
  min_severity: NotificationSeverity;
  categories?: string[] | null;
  enabled: boolean;
}

// A field of the channel settings that is not sent keeps its stored value; a URL sent as
// null is cleared.
export interface NotificationPrefsUpdate {
  email?: string | null;
  telegram_chat_id?: string | null;
  ntfy_url?: string | null;
  webhook_url?: string | null;
  matrix?: NotificationMatrix;
  disabled_channels?: NotificationChannel[];
  muted_categories?: string[];
  timezone?: string;
  quiet?: NotificationQuiet;
  escalation?: NotificationEscalation;
  digest?: NotificationDigest;
  sound_critical?: boolean;
  subscriptions: NotificationSubscriptionInput[];
}

// The channels the server tests; the desktop tests itself.
export type NotificationTestChannel = Exclude<NotificationChannel, 'desktop'>;

export interface NotificationTestResult {
  channel: string;
}

export interface TemplateCheckDef {
  def_id?: string;
  name: string;
  check_type: MonitorCheckType;
  config: MonitorCheckConfig;
  interval: MonitorInterval;
  severity: MonitorSeverity;
  consecutive_fails?: number;
  consecutive_oks?: number;
}

export interface TemplateAlertDef {
  def_id?: string;
  name: string;
  channel: AlertChannel;
  channel_config: AlertChannelConfig;
  match_severity?: MonitorSeverity | null;
  cooldown_minutes: number;
  enabled?: boolean;
}

export interface MonitoringTemplateAssignment {
  id: string;
  templateId: string;
  serverId: string;
  serverName?: string;
  serverHostname?: string;
  source?: 'manual' | 'tag';
}

export interface MonitoringTemplateTagAssignment {
  id: string;
  templateId: string;
  tag: string;
}

export interface MonitoringTemplateFull {
  id: string;
  name: string;
  description?: string | null;
  // Set on shipped standard templates (seeded at monitoring startup).
  builtinSlug?: string | null;
  // Shipped version last rolled out to this standard template; null on user templates.
  builtinVersion?: number | null;
  // Definitions changed since that rollout: a newer shipped version is then only
  // offered (builtinUpdateAvailable), not taken automatically.
  builtinEdited?: boolean;
  builtinUpdateAvailable?: boolean;
  checkDefinitions?: TemplateCheckDef[];
  alertDefinitions?: TemplateAlertDef[];
  assignments?: MonitoringTemplateAssignment[] | null;
  tagAssignments?: MonitoringTemplateTagAssignment[] | null;
  createdAt?: string | null;
  updatedAt?: string | null;
}

// A definition as GET /templates/{id}/builtin-update shows it: every key at its
// schema default is left out (the form the server hashes), so two definitions are
// the same exactly when their keys and values are.
export type MonitoringBuiltinCheckDef = Pick<TemplateCheckDef, 'name' | 'check_type'> &
  Partial<TemplateCheckDef> & { enabled?: boolean; description?: string | null };
export type MonitoringBuiltinAlertDef = Pick<TemplateAlertDef, 'name' | 'channel'> &
  Partial<TemplateAlertDef>;

export interface MonitoringBuiltinDefinitions {
  checkDefinitions: MonitoringBuiltinCheckDef[];
  alertDefinitions: MonitoringBuiltinAlertDef[];
}

// Current definitions of a standard template next to those of its shipped version.
export interface MonitoringBuiltinUpdate {
  currentVersion: number | null;
  shippedVersion: number;
  current: MonitoringBuiltinDefinitions;
  shipped: MonitoringBuiltinDefinitions;
}

// A standard template the server's host facts suggest; `reason` is `os:<os>` or
// `subsystem:<name>`.
export interface TemplateSuggestion {
  slug: string;
  templateId: string;
  templateName: string;
  reason: string;
}

export interface MonitoringTemplateInput {
  name: string;
  description: string | null;
  check_definitions: TemplateCheckDef[];
  alert_definitions: TemplateAlertDef[];
}
