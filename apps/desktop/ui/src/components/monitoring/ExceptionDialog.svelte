<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // Create or change an exception from one object (R-1885, R-1826; docs/features/
  // arch-monitoring-neu-p2b.md): scope, effect, duration, a binding to the value of now and a
  // condition on another object of the server, then a step that says what will be saved and
  // how many objects it takes in. It offers only what the matrix allows (lib/models/
  // monitorExceptions.ts); what the service still refuses (409, 422) stays in the dialog.
  // "Only for me" is a hub server mute, not an exception.
  import { onDestroy, onMount, untrack } from 'svelte';
  import Button from '../ui/Button.svelte';
  import Callout from '../ui/Callout.svelte';
  import Checkbox from '../ui/Checkbox.svelte';
  import FormField from '../ui/FormField.svelte';
  import Input from '../ui/Input.svelte';
  import Modal from '../ui/Modal.svelte';
  import { discardGuard } from '../ui/discard';
  import RadioGroup from '../ui/RadioGroup.svelte';
  import Segmented from '../ui/Segmented.svelte';
  import Select from '../ui/Select.svelte';
  import { confirmDialog } from '../ui/ConfirmDialog.svelte';
  import { monitoringApi } from '$lib/api/monitoring';
  import type {
    MonitorException,
    MonitorExceptionDuration,
    MonitorExceptionScope,
    MonitorObject,
  } from '$lib/api/types';
  import { currentLocale, t } from '$lib/i18n';
  import {
    BINDABLE_KINDS,
    CONDITION_SCOPES,
    PATTERN_SCOPES,
    SCOPES,
    SCOPE_EFFECTS,
    clusterOf,
    coveredKeys,
    covers,
    defaultEffect,
    draftProblem,
    draftState,
    effectHint,
    effectLabel,
    objectRef,
    objectsText,
    reasonText,
    reportedValue,
    toInput,
    unmask,
    windowEnd,
    type CoverContext,
    type DialogEffect,
    type DraftDuration,
    type ExceptionDraft,
    type ScopeTarget,
  } from '$lib/models/monitorExceptions';
  import {
    STATUS_ORDER,
    formatValue,
    kindLabel,
    metricLabel,
    objectsCapped,
    statusLabel,
    leadMetric,
  } from '$lib/models/monitorObjects';
  import { monitorObjects, reloadObjects } from '$lib/stores/monitorObjects';
  import { loadMonitoring, monitoring, monitoringServers } from '$lib/stores/monitoring';
  import { muteServer } from '$lib/stores/notifications';
  import { currentSession } from '$lib/stores/session';
  import { showStatus } from '$lib/stores/statusBar';
  import { clientTimezone, localInputToUtcIso, utcIsoToLocalInput } from '$lib/utils/localTime';
  import { errMsg, isSessionExpired } from '$lib/utils/errors';

  interface Props {
    /** The object the dialog starts from. */
    anchor: MonitorObject;
    /** The rules of its check (key and the rule in words); empty for a check without. */
    rules?: readonly { key: string; text: string }[];
    /** The exception to change; none creates one. */
    existing?: MonitorException | null;
    now?: Date;
    onClose: () => void;
  }

  let { anchor, rules = [], existing = null, now, onClose }: Props = $props();

  const DAYS = [0, 1, 2, 3, 4, 5, 6];
  // A Select shows '' as its placeholder, so "every server" needs a value no tag can have.
  const ANY_SERVER = '\u0000';
  // The scopes within one check.
  const IN_CHECK: readonly MonitorExceptionScope[] = ['object', 'rule', 'check'];
  // The scopes that reach past the server of the page.
  const WIDE: readonly MonitorExceptionScope[] = ['check_type', 'tag', 'cluster', 'all'];

  const clock = $derived(now ?? new Date());
  const pageObjects = $derived($monitorObjects.objects);
  const check = $derived($monitoring.checks.find((c) => c.id === anchor.checkId));
  const server = $derived($monitoringServers.find((s) => s.id === anchor.serverId));
  function nameOf(id: string): string {
    const s = $monitoringServers.find((x) => x.id === id);
    return s ? s.name || s.hostname || s.id : id;
  }
  const serverName = $derived(anchor.serverId === null ? '' : nameOf(anchor.serverId));
  const serverTags = $derived(server?.tags ?? []);
  const checkType = $derived(
    check?.checkType ?? (existing?.scopeKind === 'check_type' ? existing.scopeValue : null),
  );
  // The anchor can be of another server than the page's (the tabs across the fleet).
  const anchorOnPage = $derived(pageObjects.some((o) => o.checkId === anchor.checkId));

  // The dialog reads only what the chosen scope needs (R-2083): the objects of the anchor's server,
  // those of every server once a scope is chosen that reaches past it. Until the former are here
  // those of the page stand in, which are old once its tab is closed; without any, a scope counts
  // nothing.
  let allObjects = $state<MonitorObject[] | null>(null);
  let ownObjects = $state<MonitorObject[] | null>(null);
  let allFailed = $state(false);
  let ownFailed = $state(false);
  // The server's own list comes first: the one of every server ends at the page limit and may
  // lack objects of this server.
  const nearObjects = $derived(ownObjects ?? allObjects ?? (anchorOnPage ? pageObjects : null));

  let gone = false;
  onDestroy(() => (gone = true));
  let allAsked = false;
  function loadAll(): void {
    const session = currentSession();
    if (allAsked || !session) return;
    allAsked = true;
    allFailed = false;
    monitoringApi.fetchObjects(session).then(
      (objects) => {
        if (!gone) allObjects = objects;
      },
      () => {
        // Choosing such a scope again asks again.
        allAsked = false;
        if (!gone) allFailed = true;
      },
    );
  }
  onMount(() => {
    // The service filters by a server, not by its absence.
    if (anchor.serverId === null) return loadAll();
    const session = currentSession();
    if (!session) return;
    monitoringApi.fetchObjects(session, anchor.serverId).then(
      (objects) => {
        if (!gone) ownObjects = objects;
      },
      () => {
        if (!gone) ownFailed = true;
      },
    );
  });

  // The objects a condition can read: present ones of the same server (condition_met). The page
  // may show another server than the anchor's (the list of hidden things).
  const others = $derived(
    (nearObjects ?? []).filter(
      (o) =>
        o.goneAt === null && o.serverId === anchor.serverId && objectRef(o) !== objectRef(anchor),
    ),
  );

  const ctx: CoverContext = {
    checkType: (id) => $monitoring.checks.find((c) => c.id === id)?.checkType,
    tags: (id) => $monitoringServers.find((s) => s.id === id)?.tags ?? [],
  };

  // The form starts from the exception being changed, else from the narrowest scope, and for a
  // guest of a cluster from the cluster: every node reports it, so an exception on one of them
  // would leave the others rating it (R-1535). It is read once, so a later change of the props
  // does not reset what the user typed.
  function start() {
    const e = existing;
    const scope: MonitorExceptionScope =
      e?.scopeKind ??
      (anchor.pattern === null ? 'check' : clusterOf(anchor) === null ? 'object' : 'cluster');
    const weekly = e?.durationKind === 'weekly' ? e : null;
    const first = others[0];
    return {
      scope,
      rule: e?.ruleKey ?? rules[0]?.key ?? '',
      tag: e?.scopeKind === 'tag' ? (e.scopeValue ?? '') : (serverTags[0] ?? ''),
      typeTag: e?.scopeKind === 'check_type' && e.tag ? e.tag : ANY_SERVER,
      effect: (e?.effect ?? defaultEffect(scope)) as DialogEffect,
      duration: e?.durationKind ?? ('permanent' as MonitorExceptionDuration),
      until: e?.durationKind === 'once' ? utcIsoToLocalInput(e.endsAt) : '',
      days: DAYS.map((d) => weekly?.weekdays.includes(d) ?? false),
      from: weekly?.startTime ?? '22:00',
      to:
        weekly?.startTime && weekly.durationMinutes
          ? windowEnd(weekly.startTime, weekly.durationMinutes)
          : '02:00',
      tz: weekly?.timezone ?? clientTimezone(),
      bind: !!e?.boundMetric,
      metric: e?.boundMetric ?? leadMetric(anchor)?.key ?? '',
      cond: !!e?.condition,
      condObject: e?.condition
        ? objectRef({ checkId: e.condition.checkId ?? '', key: e.condition.objectKey })
        : first
          ? objectRef(first)
          : '',
      condField: e?.condition?.field ?? 'status',
      condValue: e?.condition?.value ?? first?.status ?? '',
      reason: e?.reason ?? '',
    };
  }

  const form = $state(untrack(start));
  // What the form held on opening: backdrop and Escape with anything else ask first (R-2066).
  const discard = discardGuard();
  const snapshot = (): string => JSON.stringify(form);
  const pristine = untrack(snapshot);
  let step = $state<'edit' | 'confirm'>('edit');
  let busy = $state(false);
  let error = $state('');

  // A wildcard exception keeps its own pattern; a new one names the anchor alone.
  const patterned = $derived(
    existing && PATTERN_SCOPES.includes(existing.scopeKind) ? existing : null,
  );
  const objectKind = $derived(patterned ? patterned.objectKind : anchor.kind);
  const objectPattern = $derived(patterned ? patterned.objectPattern : anchor.pattern);
  const cluster = $derived(
    existing?.scopeKind === 'cluster' ? existing.scopeValue : clusterOf(anchor),
  );

  function targetOf(scope: MonitorExceptionScope): ScopeTarget {
    const none = { objectKind: null, objectPattern: null, tag: null };
    switch (scope) {
      case 'object':
        return {
          scopeKind: scope,
          scopeValue: anchor.checkId,
          objectKind,
          objectPattern,
          tag: null,
        };
      case 'cluster':
        return { scopeKind: scope, scopeValue: cluster, objectKind, objectPattern, tag: null };
      case 'rule':
      case 'check':
        return { ...none, scopeKind: scope, scopeValue: anchor.checkId };
      case 'check_type':
        return {
          ...none,
          scopeKind: scope,
          scopeValue: checkType,
          tag: form.typeTag === ANY_SERVER ? null : form.typeTag,
        };
      case 'server':
        return { ...none, scopeKind: scope, scopeValue: anchor.serverId };
      case 'tag':
        return { ...none, scopeKind: scope, scopeValue: form.tag || null };
      case 'all':
        return { ...none, scopeKind: scope, scopeValue: null };
    }
  }

  // A change keeps its effect (PUT refuses another), so only the scopes that take it are offered.
  // A skip or no_rating keeps what it names too: its check, as a whole or a part of it, or its
  // check type, server, tag or cluster (exceptions._anchor).
  const anchored = $derived(existing !== null && existing.effect !== 'no_notify');
  function offered(scope: MonitorExceptionScope): boolean {
    if (existing && !SCOPE_EFFECTS[scope].includes(existing.effect)) return false;
    const was = existing?.scopeKind === scope;
    if (existing && anchored && !was) {
      if (!IN_CHECK.includes(scope) || !IN_CHECK.includes(existing.scopeKind)) return false;
    }
    switch (scope) {
      case 'object':
        return anchor.pattern !== null || was;
      case 'cluster':
        return (anchor.pattern !== null && cluster !== null) || was;
      case 'rule':
        return rules.length > 0 || was;
      case 'check':
        return true;
      case 'check_type':
        return checkType !== null;
      case 'server':
        return anchor.serverId !== null;
      case 'tag':
        return serverTags.length > 0 || was;
      case 'all':
        return was;
    }
  }

  // An effect, not only onScope: the form can start with such a scope (a guest of a cluster).
  $effect(() => {
    if (WIDE.includes(form.scope)) untrack(loadAll);
  });

  /** The objects a scope takes in, or null while they are not here. */
  function countOf(scope: MonitorExceptionScope): number | null {
    const objects = WIDE.includes(scope) ? allObjects : nearObjects;
    return objects && coveredKeys(targetOf(scope), objects, ctx).size;
  }

  function countText(scope: MonitorExceptionScope): string {
    const n = countOf(scope);
    if (n !== null) return objectsText($t, n);
    return $t(
      (WIDE.includes(scope) || anchor.serverId === null ? allFailed : ownFailed)
        ? 'monitoring.exceptions.objects.unknown'
        : 'monitoring.exceptions.objects.loading',
    );
  }

  function scopeLabel(scope: MonitorExceptionScope): string {
    switch (scope) {
      case 'object':
        return objectPattern !== null && unmask(objectPattern) === null
          ? $t('monitoring.exceptions.scope.pattern', { pattern: objectPattern })
          : $t('monitoring.exceptions.scope.object');
      case 'cluster':
        return $t('monitoring.exceptions.scope.cluster', { cluster: cluster ?? '' });
      case 'rule':
        return $t('monitoring.exceptions.scope.rule');
      case 'check':
        return $t('monitoring.exceptions.scope.check', { name: anchor.checkName });
      case 'check_type':
        return $t('monitoring.exceptions.scope.checkType', { type: checkType ?? '' });
      case 'server':
        return $t('monitoring.exceptions.scope.server', { name: serverName });
      case 'tag':
        return $t('monitoring.exceptions.scope.tag');
      case 'all':
        return $t('monitoring.exceptions.scope.all');
    }
  }

  const SCOPE_HINT: Record<MonitorExceptionScope, string> = {
    object: 'monitoring.exceptions.scopeHint.object',
    cluster: 'monitoring.exceptions.scopeHint.cluster',
    rule: 'monitoring.exceptions.scopeHint.rule',
    check: 'monitoring.exceptions.scopeHint.check',
    check_type: 'monitoring.exceptions.scopeHint.checkType',
    server: 'monitoring.exceptions.scopeHint.server',
    tag: 'monitoring.exceptions.scopeHint.tag',
    all: 'monitoring.exceptions.scopeHint.all',
  };

  const scopeOptions = $derived(
    SCOPES.filter(offered).map((scope) => ({
      value: scope,
      label: scopeLabel(scope),
      // A scope across servers counts once it is chosen: only then are their objects read.
      description:
        WIDE.includes(scope) && scope !== form.scope && allObjects === null
          ? $t(SCOPE_HINT[scope])
          : `${$t(SCOPE_HINT[scope])} · ${$t('monitoring.exceptions.affects', {
              objects: countText(scope),
            })}`,
    })),
  );

  // "Only for me" is no exception to change.
  const effects = $derived<readonly DialogEffect[]>(
    existing ? [existing.effect] : SCOPE_EFFECTS[form.scope],
  );
  const effectOptions = $derived(
    effects.map((e) => ({ value: e, label: effectLabel($t, e), description: effectHint($t, e) })),
  );

  const DURATION_KEY: Record<MonitorExceptionDuration, string> = {
    permanent: 'monitoring.exceptions.duration.permanent',
    once: 'monitoring.exceptions.duration.once',
    weekly: 'monitoring.exceptions.duration.weekly',
  };
  // A mute runs to a point in time.
  const durations = $derived<MonitorExceptionDuration[]>(
    form.effect === 'mute_me' ? ['once'] : ['permanent', 'once', 'weekly'],
  );

  const canBind = $derived(
    form.scope === 'object' &&
      form.effect === 'no_rating' &&
      objectKind !== null &&
      BINDABLE_KINDS.includes(objectKind) &&
      objectPattern !== null &&
      unmask(objectPattern) !== null &&
      anchor.metrics.length > 0,
  );
  const canCondition = $derived(
    CONDITION_SCOPES.includes(form.scope) &&
      form.effect !== 'skip' &&
      form.effect !== 'mute_me' &&
      anchor.serverId !== null &&
      (others.length > 0 || !!existing?.condition),
  );

  // An effect the user picked goes along to a scope that takes it; without a pick a wider
  // scope starts with its own, the gentler one.
  let picked = untrack(() => existing !== null);
  function onScope(v: string): void {
    form.scope = v as MonitorExceptionScope;
    if (!picked || !effects.includes(form.effect)) setEffect(defaultEffect(form.scope));
  }

  function onEffect(v: string): void {
    picked = true;
    setEffect(v as DialogEffect);
  }

  function setEffect(effect: DialogEffect): void {
    form.effect = effect;
    if (!durations.includes(form.duration)) form.duration = durations[0];
  }

  const condTarget = $derived(others.find((o) => objectRef(o) === form.condObject));

  function onCondObject(): void {
    form.condField = 'status';
    form.condValue = condTarget?.status ?? '';
  }
  // From the list of hidden things the objects of the anchor's server arrive after the form
  // started without one: a condition switched on then starts from the first of them.
  function onCond(on: boolean): void {
    if (on && form.condObject === '' && others[0]) {
      form.condObject = objectRef(others[0]);
      onCondObject();
    }
  }
  function onCondField(): void {
    form.condValue = (condTarget && reportedValue(condTarget, form.condField)) ?? '';
  }

  const boundMetric = $derived(anchor.metrics.find((m) => m.key === form.metric));

  const duration = $derived.by((): DraftDuration => {
    if (form.duration === 'once') {
      return {
        kind: 'once',
        startsAt: existing?.durationKind === 'once' ? existing.startsAt : null,
        endsAt: localInputToUtcIso(form.until),
      };
    }
    if (form.duration === 'weekly') {
      return {
        kind: 'weekly',
        weekdays: DAYS.filter((d) => form.days[d]),
        from: form.from,
        to: form.to,
        timezone: form.tz,
      };
    }
    return { kind: 'permanent' };
  });

  const draft = $derived.by((): ExceptionDraft => {
    const [checkId = '', objectKey = ''] = form.condObject.split('\u0000');
    // The value bound when the exception was made holds while it stays bound to that metric.
    const value =
      existing?.scopeKind === 'object' && existing.boundMetric === form.metric
        ? existing.boundValue
        : (boundMetric?.value ?? null);
    return {
      ...targetOf(form.scope),
      effect: form.effect === 'mute_me' ? 'no_notify' : form.effect,
      ruleKey: form.scope === 'rule' ? form.rule || null : null,
      duration,
      bound: canBind && form.bind ? { metric: form.metric, value } : null,
      condition:
        canCondition && form.cond
          ? { checkId, objectKey, field: form.condField, value: form.condValue }
          : null,
      reason: form.effect === 'mute_me' ? '' : form.reason,
      enabled: existing?.enabled ?? true,
    };
  });

  const problem = $derived(draftProblem(draft, clock));
  const pool = $derived(nearObjects ?? []);
  const outlook = $derived(draftState(draft, pool, clock));
  const outlookText = $derived(
    outlook.state === 'active'
      ? $t('monitoring.exceptions.preview.active')
      : $t(
          outlook.state === 'resting'
            ? 'monitoring.exceptions.preview.resting'
            : 'monitoring.exceptions.preview.ended',
          { reason: reasonText($t, outlook.reason) },
        ),
  );
  // What a change leaves out; only counted when every object either scope takes in is here.
  const lost = $derived.by(() => {
    if (!existing) return 0;
    const wide = WIDE.includes(existing.scopeKind) || WIDE.includes(form.scope);
    if (wide && allObjects === null) return 0;
    const objects = wide ? (allObjects ?? []) : pool;
    const after = coveredKeys(draft, objects, ctx);
    return [...coveredKeys(existing, objects, ctx)].filter((k) => !after.has(k)).length;
  });

  function when(iso: string): string {
    return new Date(iso).toLocaleString(currentLocale(), {
      dateStyle: 'short',
      timeStyle: 'short',
    });
  }

  function durationText(d: DraftDuration): string {
    if (d.kind === 'once') return $t('monitoring.exceptions.summary.until', { at: when(d.endsAt) });
    if (d.kind === 'weekly') {
      return $t('monitoring.exceptions.summary.window', {
        days: d.weekdays.map((n) => $t(`monitoring.maint.day.${n}`)).join(', '),
        from: d.from,
        to: d.to,
        tz: d.timezone,
      });
    }
    return $t('monitoring.exceptions.duration.permanent');
  }

  function scopeSummary(): string {
    const label = scopeLabel(form.scope);
    if (form.scope === 'rule') {
      return `${label}: ${ruleOptions.find((r) => r.value === form.rule)?.label ?? form.rule}`;
    }
    if (form.scope === 'tag') return `${label}: ${form.tag}`;
    if (form.scope === 'check_type' && form.typeTag !== ANY_SERVER) {
      return `${label}, ${$t('monitoring.exceptions.summary.onTag', { tag: form.typeTag })}`;
    }
    return label;
  }

  // Two clusters can bear one name, and the service tells them apart by nothing else: the
  // servers are what shows it before the save. A list that was cut short says so.
  const clusterServers = $derived.by((): string | null => {
    if (allObjects === null) return null;
    const target = targetOf('cluster');
    const ids = allObjects
      .filter((o) => o.goneAt === null && covers(target, o, ctx))
      .map((o) => o.serverId);
    const servers = [...new Set(ids)]
      .filter((id) => id !== null)
      .map(nameOf)
      .sort((a, b) => a.localeCompare(b))
      .join(', ');
    return objectsCapped(allObjects)
      ? $t('monitoring.exceptions.summary.serversCapped', { servers })
      : servers;
  });
  const serversPending = $derived(form.scope === 'cluster' && allObjects === null && !allFailed);

  function fieldLabel(field: string): string {
    return field === 'status'
      ? $t('monitoring.exceptions.condition.status')
      : metricLabel($t, field);
  }

  const summary = $derived.by(() => {
    const rows: [string, string][] = [
      [$t('monitoring.exceptions.effect'), effectLabel($t, form.effect)],
      [$t('monitoring.exceptions.scope'), scopeSummary()],
      [$t('monitoring.exceptions.duration'), durationText(draft.duration)],
    ];
    if (form.scope === 'cluster') {
      rows.push([
        $t('monitoring.exceptions.summary.servers'),
        clusterServers ??
          $t(
            allFailed
              ? 'monitoring.exceptions.summary.serversUnknown'
              : 'monitoring.exceptions.summary.serversLoading',
          ),
      ]);
    }
    if (draft.bound && boundMetric) {
      const value = formatValue($t, { value: draft.bound.value ?? '', unit: boundMetric.unit });
      rows.push([
        $t('monitoring.exceptions.summary.bound'),
        $t('monitoring.exceptions.summary.boundText', {
          value: `${metricLabel($t, boundMetric.key)} ${value}`,
        }),
      ]);
    }
    const c = draft.condition;
    if (c) {
      rows.push([
        $t('monitoring.exceptions.summary.condition'),
        $t('monitoring.exceptions.summary.conditionText', {
          object: condTarget ? `${condTarget.checkName} · ${condTarget.name}` : c.objectKey,
          field: fieldLabel(c.field),
          value: c.field === 'status' ? statusLabel($t, c.value) : c.value,
        }),
      ]);
    }
    if (form.effect !== 'mute_me') {
      rows.push([
        $t('monitoring.exceptions.reason'),
        draft.reason.trim() || $t('monitoring.exceptions.summary.noReason'),
      ]);
      rows.push([
        $t('monitoring.exceptions.summary.affected'),
        `${countText(form.scope)}, ${outlookText}`,
      ]);
      if (lost > 0) {
        rows.push([
          $t('monitoring.exceptions.summary.lost'),
          $t('monitoring.exceptions.summary.lostText', { objects: objectsText($t, lost) }),
        ]);
      }
    }
    return rows;
  });

  const ruleOptions = $derived([
    ...rules.map((r) => ({ value: r.key, label: r.text })),
    ...(existing?.ruleKey && !rules.some((r) => r.key === existing?.ruleKey)
      ? [{ value: existing.ruleKey, label: existing.ruleKey }]
      : []),
  ]);
  const tagOptions = $derived([
    ...new Set([
      ...(anchored ? [] : serverTags),
      ...(existing?.scopeKind === 'tag' && existing.scopeValue ? [existing.scopeValue] : []),
    ]),
  ]);
  const typeTagOptions = $derived([
    { value: ANY_SERVER, label: $t('monitoring.exceptions.allServers') },
    ...[...new Set([...serverTags, ...(existing?.tag ? [existing.tag] : [])])].map((tag) => ({
      value: tag,
      label: tag,
    })),
  ]);
  const zones = $derived([...new Set([form.tz, clientTimezone(), 'UTC'])]);
  const fieldOptions = $derived([
    { value: 'status', label: $t('monitoring.exceptions.condition.status') },
    ...(condTarget?.metrics ?? []).map((m) => ({ value: m.key, label: metricLabel($t, m.key) })),
  ]);
  const statusOptions = $derived(
    STATUS_ORDER.map((s) => ({ value: s, label: statusLabel($t, s) })),
  );

  async function save(): Promise<void> {
    const session = currentSession();
    if (!session || busy) return;
    busy = true;
    error = '';
    try {
      if (form.effect === 'mute_me') {
        // The store reports a failure in the status bar; the dialog stays for another try.
        const until = draft.duration.kind === 'once' ? draft.duration.endsAt : '';
        if (!anchor.serverId || !(await muteServer(anchor.serverId, until))) return;
        showStatus($t('monitoring.exceptions.saved.mute', { name: serverName }));
      } else {
        const body = toInput(draft);
        if (existing) await monitoringApi.updateException(session, existing.id, body);
        else await monitoringApi.createException(session, body);
        showStatus(
          $t(
            existing
              ? 'monitoring.exceptions.saved.changed'
              : 'monitoring.exceptions.saved.created',
          ),
        );
        reloadAll();
      }
      onClose();
    } catch (err) {
      if (isSessionExpired(err)) onClose();
      else error = errMsg(err);
    } finally {
      busy = false;
    }
  }

  /** The checks too: an exception can stop or start them, and their switch flips what the
   *  service has, so with an old state it would do the opposite of what it says. */
  function reloadAll(): void {
    void reloadObjects();
    void loadMonitoring();
  }

  async function end(): Promise<void> {
    const session = currentSession();
    if (!existing || !session || busy) return;
    const yes = await confirmDialog($t('monitoring.exceptions.endConfirm'), {
      confirmLabel: $t('monitoring.exceptions.end'),
    });
    if (!yes) return;
    busy = true;
    error = '';
    try {
      await monitoringApi.endException(session, existing.id);
      showStatus($t('monitoring.exceptions.saved.ended'));
      reloadAll();
      onClose();
    } catch (err) {
      if (isSessionExpired(err)) onClose();
      else error = errMsg(err);
    } finally {
      busy = false;
    }
  }
</script>

<Modal
  open
  title={$t(existing ? 'monitoring.exceptions.titleChange' : 'monitoring.exceptions.titleNew')}
  description={$t('monitoring.exceptions.origin', {
    kind: kindLabel($t, anchor.kind),
    name: anchor.name,
    check: anchor.checkName,
  })}
  width="640px"
  {onClose}
  canDismiss={() => discard.confirm(snapshot() !== pristine)}
>
  {#if error}
    <div class="error">
      <Callout tone="danger" title={$t('monitoring.exceptions.failed')}>{error}</Callout>
    </div>
  {/if}
  {#if step === 'edit'}
    <div class="form">
      <FormField label={$t('monitoring.exceptions.scope')}>
        <RadioGroup name="scope" options={scopeOptions} value={form.scope} onChange={onScope} />
      </FormField>
      {#if form.scope === 'rule'}
        <FormField label={$t('monitoring.exceptions.rule')}>
          <Select bind:value={form.rule} options={ruleOptions} fullWidth />
        </FormField>
      {:else if form.scope === 'tag'}
        <FormField label={$t('monitoring.exceptions.tag')}>
          <Select bind:value={form.tag} options={tagOptions} />
        </FormField>
      {:else if form.scope === 'check_type'}
        <FormField label={$t('monitoring.exceptions.typeTag')}>
          <Select bind:value={form.typeTag} options={typeTagOptions} />
        </FormField>
      {/if}

      <FormField label={$t('monitoring.exceptions.effect')}>
        <RadioGroup name="effect" options={effectOptions} value={form.effect} onChange={onEffect} />
      </FormField>

      <FormField label={$t('monitoring.exceptions.duration')}>
        <Segmented
          options={durations.map((d) => ({ value: d, label: $t(DURATION_KEY[d]) }))}
          value={form.duration}
          label={$t('monitoring.exceptions.duration')}
          onChange={(v) => (form.duration = v as MonitorExceptionDuration)}
        />
      </FormField>
      {#if form.duration === 'once'}
        <FormField label={$t('monitoring.exceptions.until')}>
          <Input type="datetime-local" bind:value={form.until} />
        </FormField>
      {:else if form.duration === 'weekly'}
        <div class="days" role="group" aria-label={$t('monitoring.exceptions.days')}>
          {#each DAYS as d (d)}
            <Checkbox label={$t(`monitoring.maint.day.${d}`)} bind:checked={form.days[d]} />
          {/each}
        </div>
        <div class="row">
          <FormField label={$t('monitoring.exceptions.from')}>
            <Input type="time" bind:value={form.from} />
          </FormField>
          <FormField label={$t('monitoring.exceptions.to')}>
            <Input type="time" bind:value={form.to} />
          </FormField>
          <FormField label={$t('monitoring.exceptions.timezone')}>
            <Select bind:value={form.tz} options={zones} />
          </FormField>
        </div>
      {/if}
      {#if !existing}
        <p class="note">{$t('monitoring.exceptions.maintenanceHint')}</p>
      {/if}

      {#if canBind}
        <Checkbox
          label={$t('monitoring.exceptions.bind')}
          description={$t('monitoring.exceptions.bindHint')}
          bind:checked={form.bind}
        />
        {#if form.bind}
          <FormField label={$t('monitoring.exceptions.bindMetric')}>
            <Select
              bind:value={form.metric}
              options={anchor.metrics.map((m) => ({
                value: m.key,
                label: `${metricLabel($t, m.key)}: ${formatValue($t, m)}`,
              }))}
            />
          </FormField>
        {/if}
      {/if}

      {#if canCondition}
        <Checkbox
          label={$t('monitoring.exceptions.condition')}
          description={$t('monitoring.exceptions.conditionHint')}
          bind:checked={form.cond}
          onChange={onCond}
        />
        {#if form.cond}
          <div class="row">
            <FormField label={$t('monitoring.exceptions.condition.object')}>
              <Select
                bind:value={form.condObject}
                options={others.map((o) => ({
                  value: objectRef(o),
                  label: `${o.checkName} · ${o.name}`,
                }))}
                onChange={onCondObject}
              />
            </FormField>
            <FormField label={$t('monitoring.exceptions.condition.field')}>
              <Select bind:value={form.condField} options={fieldOptions} onChange={onCondField} />
            </FormField>
            <FormField label={$t('monitoring.exceptions.condition.value')}>
              {#if form.condField === 'status'}
                <Select bind:value={form.condValue} options={statusOptions} />
              {:else}
                <Input bind:value={form.condValue} />
              {/if}
            </FormField>
          </div>
        {/if}
      {/if}

      {#if form.effect !== 'mute_me'}
        <FormField
          label={$t('monitoring.exceptions.reason')}
          hint={$t('monitoring.exceptions.reasonHint')}
        >
          <Input
            name="reason"
            bind:value={form.reason}
            placeholder={$t('monitoring.exceptions.reasonPlaceholder')}
          />
        </FormField>
        <p class="preview" aria-live="polite">
          <strong>{$t('monitoring.exceptions.affects', { objects: countText(form.scope) })}</strong
          >,
          {outlookText}
        </p>
      {/if}
      {#if problem}<p class="problem">{$t(problem)}</p>{/if}
    </div>
  {:else}
    <dl class="summary">
      {#each summary as [key, value] (key)}
        <dt>{key}</dt>
        <dd>{value}</dd>
      {/each}
    </dl>
  {/if}

  {#snippet footer()}
    {#if step === 'edit'}
      {#if existing}
        <Button variant="danger" disabled={busy} onclick={() => void end()}>
          {$t('monitoring.exceptions.end')}
        </Button>
      {/if}
      <span class="grow"></span>
      <Button variant="ghost" onclick={onClose}>{$t('action.cancel')}</Button>
      <Button
        variant="primary"
        disabled={!!problem}
        onclick={() => {
          error = '';
          step = 'confirm';
        }}>{$t('monitoring.exceptions.next')}</Button
      >
    {:else}
      <Button variant="ghost" disabled={busy} onclick={() => (step = 'edit')}>
        {$t('monitoring.exceptions.back')}
      </Button>
      <Button variant="primary" disabled={busy || serversPending} onclick={() => void save()}>
        {$t(existing ? 'action.save' : 'monitoring.exceptions.create')}
      </Button>
    {/if}
  {/snippet}
</Modal>

<style>
  .form {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }
  .row,
  .days {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
  }
  .error {
    margin-bottom: var(--space-4);
  }
  .preview {
    margin: 0;
    padding: var(--space-3);
    border-radius: var(--radius-md);
    background: var(--surface-inset);
  }
  .note {
    margin: 0;
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  .problem {
    margin: 0;
    color: var(--warning);
    font-size: var(--text-sm);
  }
  .summary {
    display: grid;
    grid-template-columns: max-content 1fr;
    gap: var(--space-2) var(--space-4);
    margin: 0;
  }
  .summary dt {
    color: var(--text-muted);
  }
  .summary dd {
    margin: 0;
  }
  .grow {
    flex: 1;
  }
</style>
