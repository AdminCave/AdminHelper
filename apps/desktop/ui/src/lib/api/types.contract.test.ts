// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/// <reference types="node" />

/**
 * The hand-written interfaces of types.ts vs. the OpenAPI snapshots of the server and
 * the monitoring service (R-0687).
 *
 * types.ts describes both APIs a second time, and nothing compared them: the desktop
 * reaches them through the Rust proxy as untyped JSON, so a field the service sends
 * as null or not at all passed the compiler unnoticed. This test reads types.ts with
 * the TypeScript compiler API and holds each mapped interface against its schema.
 * The helper is the one of apps/web/src/lib/api/types.contract.test.ts (spec
 * api-contracts, trade-off 3: no shared module outside the two frontends).
 *
 * Compared are keys, optionality, nullability and the kind of primitive fields
 * (spec api-contracts, rules for the client contract test), not the depth of free
 * form fields. A response type may be wider than its schema (optional or nullable
 * where the schema is not); a request type may not ask for less than the schema
 * requires, nor send null where the schema forbids it.
 */

import { describe, it, expect } from 'vitest';
import { readFileSync, readdirSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';
import ts from 'typescript';

const HERE = dirname(fileURLToPath(import.meta.url));
// apps/desktop/ui/src/lib/api -> the repo root
const ROOT = join(HERE, '..', '..', '..', '..', '..', '..');
const SNAPSHOTS = {
  server: join(ROOT, 'apps', 'server', 'tests', 'openapi.snapshot.json'),
  monitoring: join(ROOT, 'apps', 'monitoring', 'tests', 'openapi.snapshot.json'),
};
const TYPES = join(HERE, 'types.ts');

interface Schema {
  $ref?: string;
  type?: string | string[];
  enum?: unknown[];
  items?: Schema;
  properties?: Record<string, Schema>;
  required?: string[];
  additionalProperties?: boolean | Schema;
  anyOf?: Schema[];
  allOf?: Schema[];
}

type Schemas = Record<string, Schema>;
type Kind = 'string' | 'number' | 'boolean' | 'array' | 'other';
type Direction = 'response' | 'request';
type Snapshot = keyof typeof SNAPSHOTS;

interface Mapping {
  ts: string;
  snapshot: Snapshot;
  // More than one schema: the interface stands for several answers (fields
  // required only where every schema requires them).
  schema: string | string[];
  direction: Direction;
  omit?: Record<string, string>;
}

const MAPPINGS: Mapping[] = [
  { ts: 'Connection', snapshot: 'server', schema: 'ConnectionOut', direction: 'response' },
  // `options` of a connection (R-1066): sent with every save, so held as a request.
  {
    ts: 'ConnectionOptions',
    snapshot: 'server',
    schema: 'ConnectionOptions',
    direction: 'request',
  },
  { ts: 'SshOptions', snapshot: 'server', schema: 'SshOptions', direction: 'request' },
  { ts: 'SshForward', snapshot: 'server', schema: 'SshForward', direction: 'request' },
  {
    ts: 'RdpConnectionOptions',
    snapshot: 'server',
    schema: 'RdpOptions',
    direction: 'request',
  },
  { ts: 'Server', snapshot: 'server', schema: 'ServerOut', direction: 'response' },
  { ts: 'Playbook', snapshot: 'server', schema: 'PlaybookOut', direction: 'response' },
  {
    ts: 'PlaybookContent',
    snapshot: 'server',
    schema: 'PlaybookContentOut',
    direction: 'response',
  },
  {
    ts: 'FrpConfig',
    snapshot: 'server',
    schema: 'FrpServerConfigOut',
    direction: 'response',
    omit: { extraConfig: 'free form frps settings; no client reads or edits them' },
  },
  {
    ts: 'FrpTunnel',
    snapshot: 'server',
    schema: 'FrpTunnelOut',
    direction: 'response',
    omit: { extraConfig: 'free form frpc settings; no client reads or edits them' },
  },
  {
    ts: 'FrpStatusProxy',
    snapshot: 'server',
    schema: 'FrpStatusProxy',
    direction: 'response',
  },
  { ts: 'FrpStatus', snapshot: 'server', schema: 'FrpStatus', direction: 'response' },
  {
    ts: 'FrpProvisionToken',
    snapshot: 'server',
    schema: 'ProvisionTokenOut',
    direction: 'response',
  },
  {
    ts: 'FrpProvisionTokenCreateResult',
    snapshot: 'server',
    schema: 'ProvisionTokenCreatedOut',
    direction: 'response',
  },
  {
    ts: 'ProvisionCommandArg',
    snapshot: 'server',
    schema: 'ProvisionCommandArgOut',
    direction: 'response',
  },
  {
    ts: 'ProvisionCommandSpec',
    snapshot: 'server',
    schema: 'ProvisionCommandOut',
    direction: 'response',
  },
  { ts: 'ProvisionPort', snapshot: 'server', schema: 'ProvisionPortOut', direction: 'response' },
  {
    ts: 'ProvisionPlatform',
    snapshot: 'server',
    schema: 'ProvisionPlatformOut',
    direction: 'response',
  },
  {
    ts: 'ProvisionPlatformsResponse',
    snapshot: 'server',
    schema: 'ProvisionPlatformsOut',
    direction: 'response',
  },
  {
    ts: 'ProvisionHostFacts',
    snapshot: 'server',
    schema: 'ProgressHostFactsOut',
    direction: 'response',
  },
  {
    ts: 'ProvisionProgress',
    snapshot: 'server',
    schema: 'ProvisionProgressOut',
    direction: 'response',
  },
  { ts: 'NotificationItem', snapshot: 'server', schema: 'NotificationOut', direction: 'response' },
  { ts: 'IncidentEntry', snapshot: 'server', schema: 'IncidentEntryOut', direction: 'response' },
  { ts: 'IncidentServer', snapshot: 'server', schema: 'IncidentServerOut', direction: 'response' },
  { ts: 'IncidentRule', snapshot: 'server', schema: 'IncidentRuleOut', direction: 'response' },
  { ts: 'IncidentDetail', snapshot: 'server', schema: 'IncidentDetailOut', direction: 'response' },
  { ts: 'IncidentAckResult', snapshot: 'server', schema: 'AckOut', direction: 'response' },
  {
    ts: 'NotificationServerMute',
    snapshot: 'server',
    schema: 'ServerMuteOut',
    direction: 'response',
  },
  {
    ts: 'NotificationSubscription',
    snapshot: 'server',
    schema: 'NotificationSubscriptionOut',
    direction: 'response',
  },
  {
    ts: 'NotificationPrefs',
    snapshot: 'server',
    schema: 'NotificationPrefsOut',
    direction: 'response',
  },
  {
    ts: 'NotificationAvailableChannels',
    snapshot: 'server',
    schema: 'AvailableChannelsOut',
    direction: 'response',
  },
  { ts: 'NotificationQuiet', snapshot: 'server', schema: 'QuietOut', direction: 'response' },
  {
    ts: 'NotificationEscalation',
    snapshot: 'server',
    schema: 'EscalationOut',
    direction: 'response',
  },
  {
    ts: 'NotificationTestResult',
    snapshot: 'server',
    schema: 'NotificationTestOut',
    direction: 'response',
  },
  { ts: 'ServerInput', snapshot: 'server', schema: 'ServerCreate', direction: 'request' },
  { ts: 'PlaybookInput', snapshot: 'server', schema: 'PlaybookCreate', direction: 'request' },
  { ts: 'FrpTunnelInput', snapshot: 'server', schema: 'FrpTunnelCreate', direction: 'request' },
  {
    ts: 'NotificationSubscriptionInput',
    snapshot: 'server',
    schema: 'SubscriptionInput',
    direction: 'request',
  },
  // The check API and the status routes answer with the same interface; only the
  // status routes say why a check is muted (mutedReason).
  {
    ts: 'MonitorCheck',
    snapshot: 'monitoring',
    schema: ['MonitorCheckOut', 'MonitorCheckStatusOut'],
    direction: 'response',
  },
  {
    ts: 'MonitorCheckState',
    snapshot: 'monitoring',
    schema: 'MonitorStateOut',
    direction: 'response',
  },
  {
    ts: 'MonitoringMetricsResponse',
    snapshot: 'monitoring',
    schema: 'CheckMetricsOut',
    direction: 'response',
  },
  { ts: 'AlertRule', snapshot: 'monitoring', schema: 'AlertRuleOut', direction: 'response' },
  { ts: 'AlertLogEntry', snapshot: 'monitoring', schema: 'AlertLogOut', direction: 'response' },
  {
    ts: 'MaintenanceWindow',
    snapshot: 'monitoring',
    schema: 'MaintenanceOut',
    direction: 'response',
  },
  { ts: 'MonitorCheckInput', snapshot: 'monitoring', schema: 'CheckCreate', direction: 'request' },
  { ts: 'AlertRuleInput', snapshot: 'monitoring', schema: 'AlertRuleCreate', direction: 'request' },
  {
    ts: 'MaintenanceInput',
    snapshot: 'monitoring',
    schema: 'MaintenanceInput',
    direction: 'request',
  },
  {
    ts: 'NotificationPrefsUpdate',
    snapshot: 'server',
    schema: 'NotificationPrefsUpdate',
    direction: 'request',
  },
  {
    ts: 'MonitoringTemplateFull',
    snapshot: 'monitoring',
    schema: 'TemplateOut',
    direction: 'response',
    omit: { syncResult: 'the rollout counts of a PUT; no client reads them' },
  },
  {
    ts: 'MonitoringTemplateAssignment',
    snapshot: 'monitoring',
    schema: 'TemplateAssignmentOut',
    direction: 'response',
  },
  {
    ts: 'MonitoringTemplateTagAssignment',
    snapshot: 'monitoring',
    schema: 'TagAssignmentOut',
    direction: 'response',
  },
  {
    ts: 'TemplateAssignment',
    snapshot: 'monitoring',
    schema: 'ServerAssignmentOut',
    direction: 'response',
  },
  {
    ts: 'MonitoringBuiltinUpdate',
    snapshot: 'monitoring',
    schema: 'BuiltinUpdateOut',
    direction: 'response',
  },
  {
    ts: 'MonitoringBuiltinDefinitions',
    snapshot: 'monitoring',
    schema: 'TemplateDefinitionsOut',
    direction: 'response',
  },
  {
    ts: 'TemplateSuggestion',
    snapshot: 'monitoring',
    schema: 'TemplateSuggestionOut',
    direction: 'response',
  },
  {
    ts: 'TemplateCheckDef',
    snapshot: 'monitoring',
    schema: 'TemplateCheckDef',
    direction: 'request',
  },
  {
    ts: 'TemplateAlertDef',
    snapshot: 'monitoring',
    schema: 'TemplateAlertDef',
    direction: 'request',
  },
  {
    ts: 'MonitoringTemplateInput',
    snapshot: 'monitoring',
    // POST and PUT send the same body; TemplateCreate is the stricter schema
    // (TemplateUpdate requires nothing and allows null everywhere).
    schema: 'TemplateCreate',
    direction: 'request',
  },
  {
    ts: 'HistorySeries',
    snapshot: 'monitoring',
    schema: 'HistorySeriesOut',
    direction: 'response',
  },
  {
    ts: 'ServerHistory',
    snapshot: 'monitoring',
    schema: 'ServerHistoryOut',
    direction: 'response',
  },
  {
    ts: 'ServerCompare',
    snapshot: 'monitoring',
    schema: 'ServerCompareOut',
    direction: 'response',
  },
  {
    ts: 'MonitoringStatusSummary',
    snapshot: 'monitoring',
    schema: 'StatusSummaryOut',
    direction: 'response',
  },
  {
    ts: 'MonitorServerCosts',
    snapshot: 'monitoring',
    schema: 'ServerCostsOut',
    direction: 'response',
  },
  {
    ts: 'MonitorCollectorCost',
    snapshot: 'monitoring',
    schema: 'CollectorCostOut',
    direction: 'response',
  },
  {
    ts: 'MonitorServiceInventory',
    snapshot: 'monitoring',
    schema: 'ServiceInventoryOut',
    direction: 'response',
  },
  {
    ts: 'MonitorServiceLog',
    snapshot: 'monitoring',
    schema: 'ServiceLogOut',
    direction: 'response',
  },
  { ts: 'MonitorCatalog', snapshot: 'monitoring', schema: 'CatalogOut', direction: 'response' },
  {
    ts: 'MonitorCatalogModule',
    snapshot: 'monitoring',
    schema: 'CatalogModuleOut',
    direction: 'response',
  },
  {
    ts: 'MonitorCatalogCheck',
    snapshot: 'monitoring',
    schema: 'CatalogCheckOut',
    direction: 'response',
  },
  {
    ts: 'MonitorCatalogCredential',
    snapshot: 'monitoring',
    schema: 'CatalogCredentialOut',
    direction: 'response',
  },
  {
    ts: 'MonitorCatalogCardEntry',
    snapshot: 'monitoring',
    schema: 'CatalogCardOut',
    direction: 'response',
  },
  { ts: 'MonitorDiscovery', snapshot: 'monitoring', schema: 'DiscoveryOut', direction: 'response' },
  { ts: 'MonitorFinding', snapshot: 'monitoring', schema: 'FindingOut', direction: 'response' },
  { ts: 'MonitorAdoptResult', snapshot: 'monitoring', schema: 'AdoptOut', direction: 'response' },
  {
    ts: 'MonitorAdoptAllResult',
    snapshot: 'monitoring',
    schema: 'AdoptAllOut',
    direction: 'response',
  },
  // The objects of the checks (R-1559, R-1560).
  {
    ts: 'MonitorObject',
    snapshot: 'monitoring',
    schema: 'MonitorObjectOut',
    direction: 'response',
  },
  {
    ts: 'MonitorObjectMetric',
    snapshot: 'monitoring',
    schema: 'ObjectMetricOut',
    direction: 'response',
  },
  {
    ts: 'MonitorObjectAttribute',
    snapshot: 'monitoring',
    schema: 'ObjectAttributeOut',
    direction: 'response',
  },
  {
    ts: 'MonitorObjectException',
    snapshot: 'monitoring',
    schema: 'ObjectExceptionOut',
    direction: 'response',
  },
  // The exceptions (R-1885, R-1826).
  { ts: 'MonitorException', snapshot: 'monitoring', schema: 'ExceptionOut', direction: 'response' },
  {
    ts: 'MonitorExceptionCondition',
    snapshot: 'monitoring',
    schema: 'ExceptionConditionOut',
    direction: 'response',
  },
  {
    ts: 'MonitorExceptionInput',
    snapshot: 'monitoring',
    schema: 'ExceptionInput',
    direction: 'request',
  },
  {
    ts: 'MonitorExceptionConditionInput',
    snapshot: 'monitoring',
    schema: 'ExceptionCondition',
    direction: 'request',
  },
  {
    ts: 'MonitorObjectHistoryEvent',
    snapshot: 'monitoring',
    schema: 'ObjectHistoryOut',
    direction: 'response',
  },
  {
    ts: 'MonitorCheckRules',
    snapshot: 'monitoring',
    schema: 'CheckRulesOut',
    direction: 'response',
  },
  {
    ts: 'MonitorRuleConflict',
    snapshot: 'monitoring',
    schema: 'RuleConflict',
    direction: 'response',
  },
];

// Interfaces of types.ts that describe no schema of their own.
const EXEMPT: Record<string, string> = {
  MonCheckSummary: 'the slice of MonitorCheck that computeSummary reads',
  MonitorCheckConfig: 'the free form config of a check, its keys depend on the check type',
  AlertChannelConfig: 'the free form channel config of an alert rule',
  MonitoringMetricSeries: 'one VictoriaMetrics series inside the free form metrics data',
  ...Object.fromEntries(
    [
      'MonitorBackupDetails',
      'MonitorContainerDetails',
      'MonitorForecastDetails',
      'MonitorProbeDetails',
      'MonitorResourceDetails',
      'MonitorResourceDisk',
      'MonitorResourceTemp',
      'MonitorServiceDetails',
      'MonitorSmartDetails',
      'MonitorSystemStateDetails',
      'MonitorZfsDetails',
    ].map((n) => [n, 'free form state.details of a checker, narrowed in models/checkDetails.ts']),
  ),
  MonitorHttpDetails: 'free form state.details of the http checker',
  MonitorServiceEntry: "one entry of the free form services list, the agent's fields as sent",
  MonitorCertDetails: 'the certificate inside the free form state.details of the http checker',
  MonitorCheckRule: 'one free form catalog rule of GET /checks/{id}/rules (catalog.model.Rule)',
  MonitorRuleOverride: 'one free form override of GET /checks/{id}/rules, by rule key',
};

// ── TypeScript side ─────────────────────────────────────────────────────

interface TsField {
  optional: boolean;
  nullable: boolean;
  kinds: Set<Kind>;
  // The string literals of a field typed as a union of them (null and undefined aside); null for
  // any other type.
  literals: string[] | null;
}

function tsLiterals(node: ts.TypeNode, aliases: Map<string, ts.TypeNode>): string[] | null {
  if (ts.isParenthesizedTypeNode(node)) return tsLiterals(node.type, aliases);
  if (ts.isUnionTypeNode(node)) {
    const out: string[] = [];
    for (const t of node.types) {
      if (t.kind === ts.SyntaxKind.UndefinedKeyword) continue;
      if (ts.isLiteralTypeNode(t) && t.literal.kind === ts.SyntaxKind.NullKeyword) continue;
      const part = tsLiterals(t, aliases);
      if (!part) return null;
      out.push(...part);
    }
    return out.length ? out : null;
  }
  if (ts.isLiteralTypeNode(node) && ts.isStringLiteral(node.literal)) return [node.literal.text];
  if (ts.isTypeReferenceNode(node) && ts.isIdentifier(node.typeName)) {
    const alias = aliases.get(node.typeName.text);
    return alias ? tsLiterals(alias, aliases) : null;
  }
  return null;
}

function tsKinds(
  node: ts.TypeNode,
  aliases: Map<string, ts.TypeNode>,
  out: { kinds: Set<Kind>; nullable: boolean },
): void {
  if (ts.isUnionTypeNode(node)) {
    for (const t of node.types) tsKinds(t, aliases, out);
    return;
  }
  if (ts.isParenthesizedTypeNode(node)) return tsKinds(node.type, aliases, out);
  if (ts.isLiteralTypeNode(node)) {
    if (node.literal.kind === ts.SyntaxKind.NullKeyword) out.nullable = true;
    else if (ts.isStringLiteral(node.literal)) out.kinds.add('string');
    else if (ts.isNumericLiteral(node.literal)) out.kinds.add('number');
    else out.kinds.add('boolean');
    return;
  }
  switch (node.kind) {
    case ts.SyntaxKind.StringKeyword:
      out.kinds.add('string');
      return;
    case ts.SyntaxKind.NumberKeyword:
      out.kinds.add('number');
      return;
    case ts.SyntaxKind.BooleanKeyword:
      out.kinds.add('boolean');
      return;
    case ts.SyntaxKind.UndefinedKeyword:
      return;
  }
  if (ts.isArrayTypeNode(node)) {
    out.kinds.add('array');
    return;
  }
  if (ts.isTypeReferenceNode(node) && ts.isIdentifier(node.typeName)) {
    const alias = aliases.get(node.typeName.text);
    if (alias) return tsKinds(alias, aliases, out);
  }
  out.kinds.add('other');
}

/** Every interface of a source text with its fields, `extends` resolved. */
function readInterfaces(source: string): Map<string, Map<string, TsField>> {
  const file = ts.createSourceFile('types.ts', source, ts.ScriptTarget.Latest, true);
  const decls = new Map<string, ts.InterfaceDeclaration>();
  const aliases = new Map<string, ts.TypeNode>();
  for (const st of file.statements) {
    if (ts.isInterfaceDeclaration(st)) decls.set(st.name.text, st);
    if (ts.isTypeAliasDeclaration(st)) aliases.set(st.name.text, st.type);
  }

  const resolved = new Map<string, Map<string, TsField>>();
  function resolve(name: string): Map<string, TsField> {
    const done = resolved.get(name);
    if (done) return done;
    const decl = decls.get(name);
    if (!decl) throw new Error(`interface ${name} not found`);
    const fields = new Map<string, TsField>();
    for (const clause of decl.heritageClauses ?? []) {
      for (const base of clause.types) {
        if (!ts.isIdentifier(base.expression)) throw new Error(`${name}: unreadable extends`);
        for (const [k, v] of resolve(base.expression.text)) fields.set(k, v);
      }
    }
    for (const m of decl.members) {
      if (!ts.isPropertySignature(m) || !m.type) continue;
      const out = { kinds: new Set<Kind>(), nullable: false };
      tsKinds(m.type, aliases, out);
      fields.set(m.name.getText(file), {
        optional: m.questionToken !== undefined,
        nullable: out.nullable,
        kinds: out.kinds,
        literals: tsLiterals(m.type, aliases),
      });
    }
    resolved.set(name, fields);
    return fields;
  }
  for (const name of decls.keys()) resolve(name);
  return resolved;
}

// ── Schema side ─────────────────────────────────────────────────────────

interface SchemaField {
  required: boolean;
  nullable: boolean;
  kinds: Set<Kind>;
  // The allowed string values (`enum` or `const`, null branches aside); null where the schema
  // does not limit the field to values.
  enumValues: string[] | null;
}

function schemaEnum(schemas: Schemas, raw: Schema): string[] | null {
  const s = deref(schemas, raw);
  if (s.anyOf || s.allOf) {
    const out: string[] = [];
    for (const branch of [...(s.anyOf ?? []), ...(s.allOf ?? [])]) {
      if (deref(schemas, branch).type === 'null') continue;
      const part = schemaEnum(schemas, branch);
      if (!part) return null;
      out.push(...part);
    }
    return out.length ? out : null;
  }
  const one = (s as { const?: unknown }).const;
  if (typeof one === 'string') return [one];
  return s.enum?.every((v) => typeof v === 'string') ? (s.enum as string[]) : null;
}

interface SchemaShape {
  fields: Map<string, SchemaField>;
  open: boolean;
}

function deref(schemas: Schemas, s: Schema): Schema {
  let cur = s;
  const seen = new Set<string>();
  while (cur.$ref) {
    const name = cur.$ref.replace('#/components/schemas/', '');
    if (seen.has(name)) break;
    seen.add(name);
    const next = schemas[name];
    if (!next) throw new Error(`unknown schema ${name}`);
    cur = next;
  }
  return cur;
}

function schemaKinds(
  schemas: Schemas,
  raw: Schema,
  out: { kinds: Set<Kind>; nullable: boolean },
): void {
  const s = deref(schemas, raw);
  for (const branch of [...(s.anyOf ?? []), ...(s.allOf ?? [])]) schemaKinds(schemas, branch, out);
  if (s.anyOf || s.allOf) return;
  const types = Array.isArray(s.type) ? s.type : s.type ? [s.type] : [];
  if (types.length === 0) out.kinds.add('other');
  for (const t of types) {
    if (t === 'null') out.nullable = true;
    else if (t === 'string') out.kinds.add('string');
    else if (t === 'integer' || t === 'number') out.kinds.add('number');
    else if (t === 'boolean') out.kinds.add('boolean');
    else if (t === 'array') out.kinds.add('array');
    else out.kinds.add('other');
  }
}

const mergeEnums = (a: string[] | null, b: string[] | null): string[] | null =>
  a && b ? [...new Set([...a, ...b])] : null;

/** One or several component schemas merged into one shape. */
function schemaShape(schemas: Schemas, names: string[]): SchemaShape {
  const fields = new Map<string, SchemaField>();
  let open = false;
  const parts = names.map((n) => {
    const s = schemas[n];
    if (!s) throw new Error(`unknown schema ${n}`);
    return s;
  });
  for (const s of parts) {
    if (s.additionalProperties === true || (s.type === 'object' && !s.properties)) open = true;
    const required = new Set(s.required ?? []);
    for (const [key, prop] of Object.entries(s.properties ?? {})) {
      const out = { kinds: new Set<Kind>(), nullable: false };
      schemaKinds(schemas, prop, out);
      const prev = fields.get(key);
      fields.set(key, {
        required: (prev?.required ?? true) && required.has(key),
        nullable: (prev?.nullable ?? false) || out.nullable,
        kinds: new Set([...(prev?.kinds ?? []), ...out.kinds]),
        // Merged schemas allow what either allows; one without a value list limits nothing.
        enumValues: prev
          ? mergeEnums(prev.enumValues, schemaEnum(schemas, prop))
          : schemaEnum(schemas, prop),
      });
    }
  }
  // A field that one of the merged schemas lacks is not always sent.
  for (const [key, f] of fields) {
    if (parts.some((s) => !(key in (s.properties ?? {})))) f.required = false;
  }
  return { fields, open };
}

// ── The rules ───────────────────────────────────────────────────────────

const PRIMITIVE: Kind[] = ['string', 'number', 'boolean', 'array'];

function primitiveOnly(kinds: Set<Kind>): boolean {
  return kinds.size > 0 && [...kinds].every((k) => PRIMITIVE.includes(k));
}

/** Rule violations of one interface against its schema shape, as readable lines. */
function compare(
  tsFields: Map<string, TsField>,
  shape: SchemaShape,
  direction: Direction,
  omit: Record<string, string> = {},
): string[] {
  const problems: string[] = [];
  for (const [key, f] of tsFields) {
    const s = shape.fields.get(key);
    if (!s) {
      if (!shape.open) problems.push(`${key}: not a schema field`);
      continue;
    }
    if (key in omit) problems.push(`${key}: in omit but described`);
    if (direction === 'response') {
      if (!s.required && !f.optional) problems.push(`${key}: not required, needs ?`);
      if (s.nullable && !f.nullable) problems.push(`${key}: nullable, needs | null`);
    } else {
      if (s.required && f.optional) problems.push(`${key}: required, must not have ?`);
      if (f.nullable && !s.nullable) problems.push(`${key}: not nullable, must not allow null`);
    }
    if (primitiveOnly(f.kinds) && primitiveOnly(s.kinds)) {
      const a = [...f.kinds].sort().join('|');
      const b = [...s.kinds].sort().join('|');
      if (a !== b) problems.push(`${key}: kind ${a}, schema ${b}`);
    }
    if (f.literals && s.enumValues) {
      // A response has to know every value the server sends; a request may only send values it accepts.
      const unknown = f.literals.filter((v) => !s.enumValues?.includes(v));
      const lacking = s.enumValues.filter((v) => !f.literals?.includes(v));
      if (unknown.length) problems.push(`${key}: values the schema lacks: ${unknown.join(', ')}`);
      if (direction === 'response' && lacking.length)
        problems.push(`${key}: schema values the type lacks: ${lacking.join(', ')}`);
    }
  }
  for (const [key, s] of shape.fields) {
    if (tsFields.has(key) || key in omit) continue;
    if (direction === 'response') problems.push(`${key}: schema field missing`);
    else if (s.required) problems.push(`${key}: required schema field missing`);
  }
  for (const key of Object.keys(omit)) {
    if (!shape.fields.has(key)) problems.push(`${key}: in omit but not a schema field`);
  }
  return problems;
}

// ── The test ────────────────────────────────────────────────────────────

function readSchemas(path: string): Schemas {
  const spec = JSON.parse(readFileSync(path, 'utf-8')) as { components?: { schemas?: Schemas } };
  return spec.components?.schemas ?? {};
}

const SCHEMAS: Record<Snapshot, Schemas> = {
  server: readSchemas(SNAPSHOTS.server),
  monitoring: readSchemas(SNAPSHOTS.monitoring),
};
const INTERFACES = readInterfaces(readFileSync(TYPES, 'utf-8'));

const names = (m: Mapping) => (Array.isArray(m.schema) ? m.schema : [m.schema]);

describe('types.ts vs. the OpenAPI snapshots', () => {
  it('maps every interface, and every mapping names what exists', () => {
    // Pinned at the real number: a mapping quietly dropped is a failure, not a smaller green.
    expect(MAPPINGS.length).toBe(86);
    expect(MAPPINGS.filter((m) => !INTERFACES.has(m.ts)).map((m) => m.ts)).toEqual([]);
    expect(MAPPINGS.flatMap((m) => names(m).filter((n) => !SCHEMAS[m.snapshot][n]))).toEqual([]);
    const classified = new Set([...MAPPINGS.map((m) => m.ts), ...Object.keys(EXEMPT)]);
    expect([...INTERFACES.keys()].filter((n) => !classified.has(n)).sort()).toEqual([]);
    expect(Object.keys(EXEMPT).filter((n) => !INTERFACES.has(n))).toEqual([]);
  });

  it('describes each mapped schema as the rules ask', () => {
    const drift: Record<string, string[]> = {};
    for (const m of MAPPINGS) {
      const fields = INTERFACES.get(m.ts);
      if (!fields) continue; // reported by the guard above
      const shape = schemaShape(SCHEMAS[m.snapshot], names(m));
      const problems = compare(fields, shape, m.direction, m.omit);
      if (problems.length) drift[m.ts] = problems;
    }
    expect(drift).toEqual({});
  });
});

describe('the contract rules catch each kind of drift', () => {
  const schemas: Schemas = {
    Out: {
      type: 'object',
      properties: {
        id: { type: 'integer' },
        name: { type: 'string' },
        note: { anyOf: [{ type: 'string' }, { type: 'null' }] },
        tags: { type: 'array', items: { type: 'string' } },
        extra: { type: 'object' },
      },
      required: ['id', 'name', 'note'],
    },
    In: {
      type: 'object',
      properties: {
        name: { type: 'string' },
        size: { type: 'integer' },
      },
      required: ['name'],
    },
    Other: {
      type: 'object',
      properties: { id: { type: 'integer' }, flag: { type: 'boolean' } },
      required: ['id', 'flag'],
    },
  };
  const good = `
    type Label = 'a' | 'b';
    interface Base { id: number; }
    export interface Out extends Base { name: Label; note: string | null; tags?: string[]; extra?: unknown; }
    export interface In { name: string; size?: number; }
  `;

  function check(source: string, name: string, schema: string[], dir: Direction, omit = {}) {
    const fields = readInterfaces(source).get(name);
    if (!fields) throw new Error(`no ${name}`);
    return compare(fields, schemaShape(schemas, schema), dir, omit);
  }

  it('passes a matching pair, with extends and an alias resolved', () => {
    expect(check(good, 'Out', ['Out'], 'response')).toEqual([]);
    expect(check(good, 'In', ['In'], 'request')).toEqual([]);
  });

  it('flags a field the schema does not declare', () => {
    const src = good.replace('extra?: unknown;', 'extra?: unknown; ghost: string;');
    expect(check(src, 'Out', ['Out'], 'response')).toEqual(['ghost: not a schema field']);
  });

  it('flags a schema field the response type leaves out, unless omitted', () => {
    const src = good.replace(' extra?: unknown;', '');
    expect(check(src, 'Out', ['Out'], 'response')).toEqual(['extra: schema field missing']);
    expect(check(src, 'Out', ['Out'], 'response', { extra: 'why' })).toEqual([]);
    expect(check(good, 'Out', ['Out'], 'response', { extra: 'why' })).toEqual([
      'extra: in omit but described',
    ]);
    expect(check(src, 'Out', ['Out'], 'response', { extra: 'why', gone: 'why' })).toEqual([
      'gone: in omit but not a schema field',
    ]);
  });

  it('flags a response field without ? that the schema does not require', () => {
    const src = good.replace('tags?: string[]', 'tags: string[]');
    expect(check(src, 'Out', ['Out'], 'response')).toEqual(['tags: not required, needs ?']);
  });

  it('flags a nullable schema field the response type gives no null', () => {
    const src = good.replace('note: string | null', 'note: string');
    expect(check(src, 'Out', ['Out'], 'response')).toEqual(['note: nullable, needs | null']);
  });

  it('flags a primitive of the wrong kind', () => {
    const src = good.replace('interface Base { id: number; }', 'interface Base { id: string; }');
    expect(check(src, 'Out', ['Out'], 'response')).toEqual(['id: kind string, schema number']);
  });

  it('flags a request that leaves out a required field or sends a forbidden null', () => {
    const optional = good.replace('In { name: string;', 'In { name?: string;');
    expect(check(optional, 'In', ['In'], 'request')).toEqual(['name: required, must not have ?']);
    const nulled = good.replace('size?: number;', 'size?: number | null;');
    expect(check(nulled, 'In', ['In'], 'request')).toEqual([
      'size: not nullable, must not allow null',
    ]);
  });

  it('flags a required schema field the request type leaves out, unless omitted', () => {
    const src = good.replace('In { name: string; size?: number; }', 'In { size?: number; }');
    expect(check(src, 'In', ['In'], 'request')).toEqual(['name: required schema field missing']);
    expect(check(src, 'In', ['In'], 'request', { name: 'why' })).toEqual([]);
    // An optional schema field a request does not send is fine.
    const noSize = good.replace('In { name: string; size?: number; }', 'In { name: string; }');
    expect(check(noSize, 'In', ['In'], 'request')).toEqual([]);
  });

  it('requires a field of merged schemas only where every schema requires it', () => {
    const src =
      'export interface Both { id: number; name: string; note: string | null; flag: boolean; }';
    expect(check(src, 'Both', ['Out', 'Other'], 'response', { tags: 'x', extra: 'x' })).toEqual([
      'name: not required, needs ?',
      'note: not required, needs ?',
      'flag: not required, needs ?',
    ]);
  });
});

// ── Endpoints of the wrappers ───────────────────────────────────────────

type ApiPaths = Record<string, Record<string, unknown>>;

/** `{x}` and `${expr}` both stand for one path segment, the query is not part of the path. */
export const normalizePath = (path: string): string =>
  path
    // A placeholder glued to the last word is an optional suffix such as a query, not a segment.
    .replace(/([^/])\$\{[^}]*\}$/, '$1')
    .replace(/\$\{[^}]*\}|\{[^}]*\}/g, '{}')
    .split('?')[0];

/** Top-level comma split of a call's argument text. */
function splitArgs(text: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let quote = '';
  let piece = '';
  for (const c of text) {
    if (quote) {
      if (c === quote) quote = '';
    } else if (c === "'" || c === '"' || c === '`') quote = c;
    else if ('([{'.includes(c)) depth++;
    else if (')]}'.includes(c)) depth--;
    if (c === ',' && depth === 0 && !quote) {
      out.push(piece.trim());
      piece = '';
    } else piece += c;
  }
  if (piece.trim()) out.push(piece.trim());
  return out;
}

/** The path a helper like `const incident = (id, action = '') => `/api/…/${id}${action}`` builds. */
function helperPath(src: string, name: string, args: string[]): string | null {
  const def = new RegExp(`const ${name} = \\(([^)]*)\\)[^=]*=>\\s*\`([^\`]*)\``).exec(src);
  if (!def) return null;
  const params = splitArgs(def[1]).map((p) => /^(\w+)/.exec(p)?.[1] ?? '');
  const literal = (expr: string): string | null => {
    const i = params.indexOf(expr);
    if (i < 0) return null;
    const given = args[i];
    if (given !== undefined) return /^'([^']*)'$/.exec(given)?.[1] ?? null;
    return /=\s*''/.test(splitArgs(def[1])[i]) ? '' : null;
  };
  return def[2].replace(/\$\{([^}]*)\}/g, (all, expr: string) => literal(expr.trim()) ?? all);
}

export interface WrapperCall {
  method: string;
  path: string | null;
}

/** Every `apiRequest(session, 'METHOD', path, …)` of a wrapper file; a path it cannot read is null. */
export function wrapperCalls(src: string): WrapperCall[] {
  const out: WrapperCall[] = [];
  const re = /apiRequest\s*(?:<[^(]*>)?\(\s*\w+,\s*'(GET|POST|PUT|PATCH|DELETE)',\s*/g;
  for (const m of src.matchAll(re)) {
    const rest = src.slice(m.index + m[0].length);
    const literal = /^(['"`])((?:\\.|(?!\1)[^\\])*)\1/.exec(rest);
    if (literal) {
      out.push({ method: m[1], path: literal[2] });
      continue;
    }
    const helper = /^(\w+)\(/.exec(rest);
    let path: string | null = null;
    if (helper) {
      let depth = 0;
      let end = helper[0].length - 1;
      for (; end < rest.length; end++) {
        if (rest[end] === '(') depth++;
        if (rest[end] === ')' && --depth === 0) break;
      }
      path = helperPath(src, helper[1], splitArgs(rest.slice(helper[0].length, end)));
    }
    out.push({ method: m[1], path });
  }
  return out;
}

/** `METHOD /path` of every operation of a snapshot, paths normalized, behind `prefix`. */
export function operations(paths: ApiPaths, prefix = ''): Set<string> {
  const out = new Set<string>();
  for (const [path, item] of Object.entries(paths))
    for (const method of Object.keys(item))
      out.add(`${method.toUpperCase()} ${normalizePath(prefix + path)}`);
  return out;
}

const readPaths = (path: string): ApiPaths =>
  (JSON.parse(readFileSync(path, 'utf-8')) as { paths: ApiPaths }).paths;

/** The wrapper files and how many calls each has to hold: a count that drops is a lost scan. */
const WRAPPER_FILES = [
  'ansible',
  'connections',
  'frp',
  'monitoring',
  'notifications',
  'provisioning',
  'servers',
];

describe('the wrappers of lib/api call endpoints the snapshots have', () => {
  const server = readPaths(SNAPSHOTS.server);
  const monitoring = readPaths(SNAPSHOTS.monitoring);
  // The server forwards /api/monitoring/{path} to the service; the catch-all is no evidence for a path.
  const known = new Set([
    ...operations(
      Object.fromEntries(Object.entries(server).filter(([p]) => p !== '/api/monitoring/{path}')),
    ),
    ...operations(monitoring, '/api/monitoring'),
  ]);

  it('sends every call to a method and path of a snapshot', () => {
    const calls = WRAPPER_FILES.flatMap((f) =>
      wrapperCalls(readFileSync(join(HERE, `${f}.ts`), 'utf-8')).map((c) => ({ ...c, file: f })),
    );
    expect(
      readdirSync(HERE)
        .filter((f) => /^[a-z]+\.ts$/.test(f) && !['types.ts', 'request.ts'].includes(f))
        .map((f) => f.replace('.ts', ''))
        .sort(),
    ).toEqual([...WRAPPER_FILES].sort());
    expect(calls.length).toBeGreaterThanOrEqual(100);
    const unreadable = calls.filter((c) => c.path === null).map((c) => `${c.file}: ${c.method}`);
    expect(unreadable).toEqual([]);
    const unknown = calls
      .filter((c) => c.path !== null && !known.has(`${c.method} ${normalizePath(c.path)}`))
      .map((c) => `${c.file}: ${c.method} ${c.path}`);
    expect(unknown).toEqual([]);
  });

  it('reads paths, helpers and methods the way the wrappers write them (scanner self-test)', () => {
    const src = [
      "const inc = (id: number, action = '') => `/api/n/i/${id}${action}`;",
      "apiRequest<A>(session, 'GET', '/api/a');",
      "apiRequest<B>(session, 'POST', `/api/b/${encodeURIComponent(id)}/x?limit=${n}`, body);",
      "apiRequest<C>(session, 'PUT', inc(id, '/mute'), { until });",
      "apiRequest<D>(session, 'DELETE', inc(id));",
      "apiRequest<E>(session, 'GET', somethingElse);",
    ].join('\n');
    expect(wrapperCalls(src)).toEqual([
      { method: 'GET', path: '/api/a' },
      { method: 'POST', path: '/api/b/${encodeURIComponent(id)}/x?limit=${n}' },
      { method: 'PUT', path: '/api/n/i/${id}/mute' },
      { method: 'DELETE', path: '/api/n/i/${id}' },
      { method: 'GET', path: null },
    ]);
    expect(normalizePath('/api/b/${encodeURIComponent(id)}/x?limit=${n}')).toBe('/api/b/{}/x');
    expect(normalizePath("/api/e${ended ? '?e=1' : ''}")).toBe('/api/e');
    expect([...operations({ '/c/{id}': { get: {}, delete: {} } }, '/api')].sort()).toEqual([
      'DELETE /api/c/{}',
      'GET /api/c/{}',
    ]);
  });
});

describe('literal unions are held against the enum of the schema', () => {
  const schemas: Schemas = {
    Out: {
      type: 'object',
      properties: {
        kind: { type: 'string', enum: ['a', 'b'] },
        mode: { anyOf: [{ type: 'string', enum: ['x', 'y'] }, { type: 'null' }] },
        free: { type: 'string' },
      },
      required: ['kind', 'mode', 'free'],
    },
  };
  const check = (source: string, dir: Direction): string[] => {
    const fields = readInterfaces(source).get('Out');
    if (!fields) throw new Error('no Out');
    return compare(fields, schemaShape(schemas, ['Out']), dir);
  };
  const out = (kind: string, mode: string, free = 'string'): string =>
    `type Kind = ${kind}; export interface Out { kind: Kind; mode: ${mode}; free: ${free}; }`;

  it('passes the same values, an alias, null and a free string', () => {
    expect(check(out("'a' | 'b'", "'x' | 'y' | null"), 'response')).toEqual([]);
    expect(check(out("'a' | 'b'", "'x' | 'y' | null", "'p' | 'q'"), 'response')).toEqual([]);
  });

  it('flags a value the type lacks, or has extra', () => {
    expect(check(out("'a'", "'x' | 'y' | null"), 'response')).toEqual([
      'kind: schema values the type lacks: b',
    ]);
    expect(check(out("'a' | 'b' | 'c'", "'x' | 'y' | null"), 'response')).toEqual([
      'kind: values the schema lacks: c',
    ]);
    expect(check(out("'a' | 'b'", "'x' | null"), 'response')).toEqual([
      'mode: schema values the type lacks: y',
    ]);
  });

  it('lets a request send fewer values than the schema takes, not more', () => {
    expect(check(out("'a'", "'x' | 'y' | null"), 'request')).toEqual([]);
    expect(check(out("'a' | 'z'", "'x' | 'y' | null"), 'request')).toEqual([
      'kind: values the schema lacks: z',
    ]);
  });
});
