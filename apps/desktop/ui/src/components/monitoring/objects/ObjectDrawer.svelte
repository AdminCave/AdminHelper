<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The drawer of one object on the server page (ADR 0004 §2 level 3, R-1560): what the
  // service knows of it, read only; an admin opens the exception dialog from here (R-1885) and
  // acts on the object's check (CheckActions); editing rules comes with P2d.
  // History and rules come by their own requests, each section with its own loading and error
  // state. The page mounts one drawer per object, so a late answer only has to be dropped
  // once the drawer is gone.
  import { onMount, untrack, type Component } from 'svelte';
  import X from '@lucide/svelte/icons/x';
  import Button from '../../ui/Button.svelte';
  import Callout from '../../ui/Callout.svelte';
  import Dot from '../../ui/Dot.svelte';
  import IconButton from '../../ui/IconButton.svelte';
  import MetaList from '../../ui/MetaList.svelte';
  import Skeleton from '../../ui/Skeleton.svelte';
  import CheckActions from './CheckActions.svelte';
  import Meter from './Meter.svelte';
  import StatusBadge from './StatusBadge.svelte';
  import BackupDetail from './detail/BackupDetail.svelte';
  import ContainerDetail from './detail/ContainerDetail.svelte';
  import ForecastDetail from './detail/ForecastDetail.svelte';
  import PackagesDetail from './detail/PackagesDetail.svelte';
  import PoolDetail from './detail/PoolDetail.svelte';
  import ProcessDetail from './detail/ProcessDetail.svelte';
  import RulesDetail, { type RuleRow } from './detail/RulesDetail.svelte';
  import SmartDetail from './detail/SmartDetail.svelte';
  import ExpandChart from '../section/ExpandChart.svelte';
  import CredentialDialog from '../card/CredentialDialog.svelte';
  import ExceptionDialog from '../ExceptionDialog.svelte';
  import { monitoringApi } from '$lib/api/monitoring';
  import type {
    MonitorCheckRules,
    MonitorException,
    MonitorObject,
    MonitorObjectException,
    MonitorObjectHistoryEvent,
  } from '$lib/api/types';
  import type { AuthSession } from '$lib/bridge/types';
  import { t } from '$lib/i18n';
  import { systemStateNames } from '$lib/models/checkDetails';
  import { formatCheckTime } from '$lib/models/monitoring';
  import { mutedReasonText } from '$lib/models/monitoringText';
  import {
    STATUS_ORDER,
    attributeLabel,
    badSinceText,
    exceptionMark,
    formatValue,
    isSkipped,
    isUnchecked,
    kindLabel,
    metricLabel,
    ruleKey,
    ruleText,
    sinceText,
    statusLabel,
    statusRank,
    thresholdText,
  } from '$lib/models/monitorObjects';
  import { holderOf, holderText, scopeText } from '$lib/models/monitorExceptions';
  import { connections } from '$lib/stores/connections';
  import { reloadObjects } from '$lib/stores/monitorObjects';
  import { monitoring, monitoringServers } from '$lib/stores/monitoring';
  import { currentSession } from '$lib/stores/session';
  import { errMsg, isSessionExpired } from '$lib/utils/errors';

  interface Props {
    object: MonitorObject;
    /** All objects of the page around the drawer, the hidden ones too. */
    objects?: readonly MonitorObject[];
    now: Date;
    /** A module's probe check: its rules come from the catalog (GET /checks/{id}/rules). */
    catalogRules: boolean;
    /** Names the server where the page around the drawer does not. */
    serverName?: string;
    onClose: () => void;
  }

  let { object, objects = [], now, catalogRules, serverName, onClose }: Props = $props();

  const uid = $props.id();
  let panel: HTMLElement | undefined = $state();

  interface Section<T> {
    loading: boolean;
    error: string | null;
    data: T | null;
  }
  const loading = <T,>(): Section<T> => ({ loading: true, error: null, data: null });
  let history = $state<Section<MonitorObjectHistoryEvent[]>>(loading());
  let rules = $state<Section<MonitorCheckRules>>(loading());
  // The exceptions, for the rules one keeps out of the rating or mutes (R-1826, R-1903) and for
  // the one that keeps the check from running. Not a Section: a reload
  // after the dialog keeps the marks until the answer, rather than blinking.
  let exceptions = $state<MonitorException[]>([]);
  let exceptionsError = $state<string | null>(null);
  let alive = true;

  async function fill<T>(
    set: (s: Section<T>) => void,
    request: (session: AuthSession) => Promise<T>,
  ): Promise<void> {
    const session = currentSession();
    if (!session) return;
    set(loading());
    try {
      const data = await request(session);
      if (alive) set({ loading: false, error: null, data });
    } catch (err) {
      // An expired session sends the app to the login; the section has nothing to say then.
      if (alive)
        set({ loading: false, error: isSessionExpired(err) ? null : errMsg(err), data: null });
    }
  }

  function loadHistory(): Promise<void> {
    return fill<MonitorObjectHistoryEvent[]>(
      (s) => (history = s),
      (session) => monitoringApi.fetchObjectHistory(session, object.checkId, object.key),
    );
  }

  function loadRules(): Promise<void> {
    return fill<MonitorCheckRules>(
      (s) => (rules = s),
      (session) => monitoringApi.fetchCheckRules(session, object.checkId),
    );
  }

  // The newest request wins: an answer that comes in after a later one started is dropped.
  let exceptionsSeq = 0;

  async function loadExceptions(): Promise<void> {
    const session = currentSession();
    if (!session) return;
    const mine = ++exceptionsSeq;
    try {
      const data = await monitoringApi.fetchExceptions(session);
      if (!alive || mine !== exceptionsSeq) return;
      exceptions = data;
      exceptionsError = null;
    } catch (err) {
      if (!alive || mine !== exceptionsSeq) return;
      exceptions = [];
      exceptionsError = isSessionExpired(err) ? null : errMsg(err);
    }
  }

  onMount(() => {
    panel?.focus();
    void loadHistory();
    return () => {
      alive = false;
    };
  });

  const admin = currentSession()?.isAdmin ?? false;

  // The checks of the overview may come in after the drawer opened.
  let rulesAsked = false;
  $effect(() => {
    if (!catalogRules || rulesAsked) return;
    rulesAsked = true;
    untrack(() => void loadRules());
  });
  // Without rules only a check that an exception stopped needs them, for its switch.
  const needsExceptions = $derived(catalogRules || (admin && isSkipped(object)));
  $effect(() => {
    if (needsExceptions) untrack(() => void loadExceptions());
  });

  function onKeydown(e: KeyboardEvent): void {
    if (e.key !== 'Escape' || e.defaultPrevented) return;
    e.preventDefault();
    onClose();
  }

  const look = (s: string) => STATUS_ORDER[statusRank(s)];
  const badSince = $derived(badSinceText($t, object, now));
  const thresholds = $derived(object.metrics.filter((m) => m.warn !== null || m.crit !== null));

  /** The catalog's rules in its order, each as the check rates with it and where that comes
   *  from; a frozen check has only its own rules. A rule whose level the admin changed keeps
   *  the key of its catalog rule in `effective` (rule_layer.effective). */
  function ruleRows(d: MonitorCheckRules): RuleRow[] {
    if (d.frozen) return d.effective.map((rule) => ({ rule, origin: 'own' }));
    const effective = new Map(d.effective.map((r) => [ruleKey(r), r]));
    return d.catalog.map((c) => {
      const key = ruleKey(c);
      const override = d.overrides[key];
      if (override?.enabled === false) return { rule: c, origin: 'off' };
      const changed = override !== undefined && Object.keys(override).length > 0;
      return { rule: effective.get(key) ?? c, origin: changed ? 'changed' : 'catalog' };
    });
  }

  function exceptionRows(
    e: MonitorObjectException,
  ): { key: string; value: string; mono?: boolean }[] {
    if (e.source === 'setting')
      return e.setting ? [{ key: $t('monitoring.objects.drawer.setting'), value: e.setting }] : [];
    return e.scopeKind
      ? [
          {
            key: $t('monitoring.objects.drawer.scope'),
            value: scopeText($t, e.scopeKind),
            mono: false,
          },
        ]
      : [];
  }

  const ownException = $derived(
    object.exception?.source === 'exception' ? object.exception.id : null,
  );
  // The exception dialog: open with the exception to change, or none to create one.
  let dialog = $state<{ existing: MonitorException | null } | null>(null);
  let opening = $state(false);
  let exceptionError = $state<string | null>(null);

  /** The object names its exception by id only; the dialog needs all of it. */
  async function openException(): Promise<void> {
    exceptionError = null;
    const id = ownException;
    if (id === null) {
      dialog = { existing: null };
      return;
    }
    const session = currentSession();
    if (!session) return;
    opening = true;
    try {
      const existing = (await monitoringApi.fetchExceptions(session)).find((e) => e.id === id);
      if (!alive) return;
      if (existing) {
        dialog = { existing };
      } else {
        // Ended since the page loaded: the next load shows the object without it.
        exceptionError = $t('monitoring.objects.drawer.exceptionGone');
        void reloadObjects();
      }
    } catch (err) {
      if (alive && !isSessionExpired(err)) {
        exceptionError = $t('monitoring.objects.drawer.exceptionError', { message: errMsg(err) });
      }
    } finally {
      opening = false;
    }
  }

  // The object's check, as the overview loaded it: without it there is nothing to act on.
  const check = $derived($monitoring.checks.find((c) => c.id === object.checkId));
  const held = $derived(mutedReasonText($t, check?.mutedReason));
  // What the check knows of an object of this kind beyond its metrics.
  interface DetailProps {
    object: MonitorObject;
    objects: readonly MonitorObject[];
    details: unknown;
  }
  const PROCESSES = { title: 'monitoring.objects.drawer.processes', View: ProcessDetail };
  const PACKAGES = { title: 'monitoring.objects.drawer.packages', View: PackagesDetail };
  const DETAIL = new Map<string, { title: string; View: Component<DetailProps> }>([
    ['cpu', PROCESSES],
    ['memory', PROCESSES],
    ['mount', { title: 'monitoring.cross.col.forecast', View: ForecastDetail }],
    ['disk', { title: 'monitoring.objects.drawer.smart', View: SmartDetail }],
    ['pool', { title: 'monitoring.objects.drawer.pool', View: PoolDetail }],
    ['updates', PACKAGES],
    ['reboot', PACKAGES],
    ['container', { title: 'monitoring.objects.drawer.container', View: ContainerDetail }],
    ['guest-backup', { title: 'monitoring.objects.drawer.backup', View: BackupDetail }],
  ]);
  const detail = $derived(DETAIL.get(object.kind));
  // An object that is not checked comes without its values, but the check keeps the details of
  // its last run: nothing here may show them as current.
  const current = $derived(isUnchecked(object) ? null : check?.state?.details);
  // The processes the kernel ended for lack of memory: no object of system_state stands for
  // them, only the check itself.
  const killed = $derived(
    object.kind === 'check' ? (systemStateNames(current)?.oom_processes ?? []) : [],
  );
  // Only once open: the chart loads its values as soon as it is there.
  let chartOpen = $state(false);
  // The credential ref whose dialog is open.
  let credential = $state<string | null>(null);
  const host = $derived($monitoringServers.find((s) => s.id === object.serverId));
  const sshConnections = $derived(
    object.serverId
      ? $connections.filter((c) => c.kind === 'ssh' && c.serverId === object.serverId)
      : [],
  );

  /** The rules an exception of this check with one of the effects takes now: only an active one
   *  counts (load_part_exceptions), so a resting one marks none. */
  const rulesUnder = (effect: MonitorException['effect']) =>
    exceptions
      .filter(
        (e) =>
          e.scopeKind === 'rule' &&
          e.scopeValue === object.checkId &&
          e.state === 'active' &&
          e.effect === effect,
      )
      .map((e) => e.ruleKey);
  const exceptedRules = $derived(new Set(rulesUnder('no_rating')));
  // One that is not rated has nothing to report either.
  const mutedRules = $derived(
    new Set(rulesUnder('no_notify').filter((key) => !exceptedRules.has(key))),
  );

  /** What to say in place of the check's switch while an exception it does not end holds it. */
  const stoppedBy = $derived.by((): string | null => {
    const holder =
      check &&
      holderOf(check, object, exceptions, {
        checkType: () => check.checkType,
        tags: (id) => $monitoringServers.find((s) => s.id === id)?.tags ?? [],
      });
    return holder ? holderText($t, holder) : null;
  });

  function closeDialog(): void {
    dialog = null;
    // A saved or ended exception changes the marks.
    if (needsExceptions) void loadExceptions();
  }

  const dialogRules = $derived(
    (rules.data?.effective ?? []).map((r) => ({ key: ruleKey(r), text: ruleText($t, r) })),
  );
</script>

<svelte:window onkeydown={onKeydown} />

<div
  class="drawer"
  role="dialog"
  aria-modal="false"
  aria-labelledby="{uid}-title"
  tabindex="-1"
  bind:this={panel}
>
  <header class="head">
    <div class="title">
      <StatusBadge {object} />
      <h2 id="{uid}-title">{object.name}</h2>
      <IconButton icon={X} size="sm" label={$t('action.close')} onclick={onClose} />
    </div>
    <p class="identity">
      {[kindLabel($t, object.kind), object.checkName, serverName].filter(Boolean).join(' · ')}
    </p>
    <p class="reason">
      {object.reason}
      <span class="since"
        >{sinceText($t, object.since, now)}{#if badSince}{` · ${badSince}`}{/if}</span
      >
    </p>
    {#if held}<p class="held">{held}</p>{/if}
  </header>

  <section class="metrics" aria-labelledby="{uid}-metrics">
    <h3 id="{uid}-metrics">{$t('monitoring.objects.drawer.metrics')}</h3>
    {#if object.metrics.length === 0}
      <p class="muted">{$t('monitoring.objects.drawer.noMetrics')}</p>
    {:else}
      <table class="tbl">
        <tbody>
          {#each object.metrics as m (m.key)}
            <tr data-metric={m.key}>
              <th scope="row">{metricLabel($t, m.key)}</th>
              <td class="value">
                {#if m.status}<Dot
                    st={look(m.status)}
                    size={6}
                    label={statusLabel($t, m.status)}
                  />{/if}
                {formatValue($t, m)}
              </td>
              <td class="meter"><Meter metric={m} width={96} /></td>
              <td class="threshold"
                >{thresholdText($t, m) || $t('monitoring.objects.drawer.noThreshold')}</td
              >
            </tr>
          {/each}
        </tbody>
      </table>
    {/if}
  </section>

  {#if object.attributes.length > 0}
    <section class="attributes" aria-labelledby="{uid}-attributes">
      <h3 id="{uid}-attributes">{$t('monitoring.objects.drawer.attributes')}</h3>
      <MetaList
        rows={object.attributes.map((a) => ({
          key: attributeLabel($t, a.key),
          value: a.value,
          mono: false,
        }))}
      />
    </section>
  {/if}

  {#if check && detail}
    <section class="detail" aria-labelledby="{uid}-detail">
      <h3 id="{uid}-detail">{$t(detail.title)}</h3>
      <detail.View {object} {objects} details={current} />
    </section>
  {/if}

  {#if killed.length > 0}
    <section class="killed" aria-labelledby="{uid}-killed">
      <h3 id="{uid}-killed">{$t('monitoring.objects.drawer.killed')}</h3>
      <ul>
        {#each killed as p, i (i)}
          <li>{p.name} (PID {p.pid})</li>
        {/each}
      </ul>
    </section>
  {/if}

  {#if check}
    <section class="chart" aria-labelledby="{uid}-chart">
      <h3 id="{uid}-chart">{$t('monitoring.objects.drawer.chart')}</h3>
      <Button
        size="sm"
        variant="secondary"
        aria-expanded={chartOpen}
        onclick={() => (chartOpen = !chartOpen)}
        >{$t(
          chartOpen ? 'monitoring.objects.drawer.chartHide' : 'monitoring.objects.drawer.chartShow',
        )}</Button
      >
      {#if chartOpen}<ExpandChart {check} />{/if}
    </section>
  {/if}

  <section class="history-block" aria-labelledby="{uid}-history" aria-busy={history.loading}>
    <h3 id="{uid}-history">{$t('monitoring.objects.drawer.history')}</h3>
    {#if history.loading}
      <Skeleton height={18} count={3} gap={6} />
    {:else if history.error}
      <Callout tone="danger">
        {$t('monitoring.objects.drawer.historyError', { message: history.error })}
        {#snippet action()}
          <Button size="sm" variant="secondary" onclick={() => void loadHistory()}
            >{$t('action.retry')}</Button
          >
        {/snippet}
      </Callout>
    {:else if history.data && history.data.length === 0}
      <p class="muted">{$t('monitoring.objects.drawer.noHistory')}</p>
    {:else if history.data}
      <ol class="history">
        {#each history.data as e, i (i)}
          <li data-status={look(e.newStatus)}>
            <Dot st={look(e.newStatus)} size={8} />
            <time datetime={e.at}>{formatCheckTime(e.at)}</time>
            <span class="change"
              >{statusLabel($t, e.oldStatus)} → {statusLabel($t, e.newStatus)}</span
            >
          </li>
        {/each}
      </ol>
    {/if}
  </section>

  <section class="rules" aria-labelledby="{uid}-rules" aria-busy={catalogRules && rules.loading}>
    <h3 id="{uid}-rules">{$t('monitoring.objects.drawer.rules')}</h3>
    {#if !catalogRules}
      {#if thresholds.length === 0}
        <p class="muted">{$t('monitoring.objects.drawer.noThresholds')}</p>
      {:else}
        <p class="note">{$t('monitoring.objects.drawer.builtin')}</p>
        <table class="tbl">
          <tbody>
            {#each thresholds as m (m.key)}
              <tr data-metric={m.key}>
                <th scope="row">{metricLabel($t, m.key)}</th>
                <td>{thresholdText($t, m)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    {:else if rules.loading}
      <Skeleton height={18} count={3} gap={6} />
    {:else if rules.error}
      <Callout tone="danger">
        {$t('monitoring.objects.drawer.rulesError', { message: rules.error })}
        {#snippet action()}
          <Button size="sm" variant="secondary" onclick={() => void loadRules()}
            >{$t('action.retry')}</Button
          >
        {/snippet}
      </Callout>
    {:else if rules.data}
      {@const rows = ruleRows(rules.data)}
      {#if rules.data.frozen}
        <p class="note">{$t('monitoring.objects.drawer.rulesFrozen')}</p>
      {/if}
      {#if rows.length === 0}
        <p class="muted">{$t('monitoring.objects.drawer.noRules')}</p>
      {:else}
        <RulesDetail
          {object}
          {check}
          {rows}
          excepted={exceptedRules}
          muted={mutedRules}
          details={current}
        />
      {/if}
      {#if exceptionsError}
        <p class="note">
          {$t('monitoring.objects.drawer.exceptedError', { message: exceptionsError })}
        </p>
      {/if}
    {/if}
  </section>

  <section class="exception" aria-labelledby="{uid}-exception">
    <h3 id="{uid}-exception">{$t('monitoring.objects.drawer.exception')}</h3>
    {#if object.exception}
      <p class="mark">{exceptionMark($t, object.exception)}</p>
      <MetaList rows={exceptionRows(object.exception)} />
      {#if object.exception.unstable}
        <p class="note">{$t('monitoring.objects.drawer.unstable')}</p>
      {/if}
    {:else if exceptedRules.size + mutedRules.size > 0}
      <!-- R-1909: the object itself is not excepted, but the rules section marks rules. -->
      {#if exceptedRules.size > 0}
        <p class="mark">
          {$t('monitoring.objects.drawer.ruleExceptions', { count: exceptedRules.size })}
        </p>
      {/if}
      {#if mutedRules.size > 0}
        <p class="mark">
          {$t('monitoring.objects.drawer.ruleMutes', { count: mutedRules.size })}
        </p>
      {/if}
    {:else}
      <p class="muted">{$t('monitoring.objects.drawer.noException')}</p>
    {/if}
    {#if exceptionError}
      <Callout tone="danger">{exceptionError}</Callout>
    {/if}
    {#if admin}
      <div>
        <Button
          size="sm"
          variant="secondary"
          loading={opening}
          onclick={() => void openException()}
        >
          {$t(
            ownException
              ? 'monitoring.objects.drawer.exceptionChange'
              : 'monitoring.objects.drawer.exceptionNew',
          )}
        </Button>
      </div>
    {/if}
  </section>

  {#if admin && check}
    <section class="check" aria-labelledby="{uid}-check">
      <h3 id="{uid}-check">{$t('monitoring.objects.drawer.checkActions')}</h3>
      <CheckActions
        {check}
        serverId={object.serverId ?? ''}
        {stoppedBy}
        onCredential={(ref) => (credential = ref)}
        onDeleted={onClose}
      />
    </section>
  {/if}

  <section class="raw" aria-labelledby="{uid}-raw">
    <h3 id="{uid}-raw">{$t('monitoring.objects.drawer.raw')}</h3>
    <MetaList
      rows={[
        { key: $t('monitoring.objects.drawer.key'), value: object.key },
        {
          key: $t('monitoring.objects.drawer.check'),
          value: `${object.checkName} (${object.checkId})`,
        },
        {
          key: $t('monitoring.objects.drawer.lastCheck'),
          value: formatCheckTime(object.lastCheck),
          mono: false,
        },
      ]}
    />
  </section>
</div>

{#if dialog}
  <ExceptionDialog
    anchor={object}
    rules={dialogRules}
    existing={dialog.existing}
    {now}
    onClose={closeDialog}
  />
{/if}
{#if credential && check}
  <CredentialDialog
    open
    checkName={check.name}
    credentialRef={credential}
    connections={sshConnections}
    windows={host?.osType === 'windows'}
    onClose={() => (credential = null)}
  />
{/if}

<style>
  .drawer {
    position: fixed;
    top: 0;
    right: 0;
    bottom: 0;
    width: min(520px, 100vw);
    overflow-y: auto;
    padding: var(--space-5);
    border-left: 1px solid var(--border);
    background: var(--surface-raised);
    box-shadow: var(--shadow-lg);
    display: flex;
    flex-direction: column;
    gap: var(--space-5);
    /* Above the page, below the dialogs (50). */
    z-index: 40;
    animation: drawer-in 320ms var(--ease-out);
  }
  .drawer:focus {
    outline: none;
  }
  @keyframes drawer-in {
    from {
      opacity: 0.4;
      transform: translateX(48px);
    }
  }
  .title {
    display: flex;
    align-items: center;
    gap: var(--space-3);
  }
  h2 {
    flex: 1;
    min-width: 0;
    margin: 0;
    overflow-wrap: anywhere;
    font-size: var(--text-lg);
    color: var(--text-strong);
  }
  h3 {
    margin: 0 0 var(--space-2);
    font-size: var(--text-sm);
    font-weight: 600;
    color: var(--text-muted);
  }
  .head p {
    margin: var(--space-1) 0 0;
  }
  .identity,
  .since,
  .muted {
    color: var(--text-subtle);
  }
  .identity {
    font-size: var(--text-sm);
  }
  .killed ul {
    margin: 0;
    padding: 0;
    list-style: none;
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }
  .reason {
    color: var(--text);
  }
  .muted,
  .note,
  .held,
  .mark {
    margin: 0;
    font-size: var(--text-sm);
  }
  .note {
    margin-bottom: var(--space-2);
    color: var(--text-muted);
  }
  .held {
    color: var(--text-muted);
  }
  .mark {
    margin-bottom: var(--space-2);
    color: var(--text);
  }
  .tbl {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--text-sm);
  }
  .tbl th,
  .tbl td {
    padding: var(--space-1) var(--space-2) var(--space-1) 0;
    border-bottom: 1px solid var(--border-faint);
    text-align: left;
    vertical-align: middle;
  }
  .tbl th {
    font-weight: 500;
    color: var(--text-muted);
  }
  .value {
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .threshold {
    color: var(--text-subtle);
  }
  .history {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    font-size: var(--text-sm);
  }
  .history li {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }
  .history time {
    color: var(--text-subtle);
    font-variant-numeric: tabular-nums;
  }
  /* Phone: the drawer takes the screen, the metric bar gives way to the numbers. */
  @media (max-width: 760px) {
    .drawer {
      padding: var(--space-4);
      gap: var(--space-4);
    }
    .meter {
      display: none;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .drawer {
      animation: none;
    }
  }
</style>
