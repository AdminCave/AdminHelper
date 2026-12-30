<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The server page (ADR 0004 §3.1, R-1560): who the server is, a bar of its objects by state
  // and what is watched, its vital objects as tiles, its open problems, then every object
  // grouped by kind. It shows the objects of the server selected in the overview; the store
  // reloads them with the overview's refresh while the page is mounted. The checks without a
  // server have the same page, less what needs a machine.
  import { onMount, tick } from 'svelte';
  import { Cog, ListChecks, Plus, RefreshCw, TriangleAlert, Wrench, X } from '@lucide/svelte';
  import FindingsInbox from '../card/FindingsInbox.svelte';
  import MonCard from '../card/MonCard.svelte';
  import MonCosts from '../card/MonCosts.svelte';
  import HistoryPanel from '../HistoryPanel.svelte';
  import MaintenanceModal from '../MaintenanceModal.svelte';
  import MonHeartbeatBar from '../MonHeartbeatBar.svelte';
  import MonitorCheckModal from '../MonitorCheckModal.svelte';
  import ServiceList from '../section/ServiceList.svelte';
  import Button from '../../ui/Button.svelte';
  import Callout from '../../ui/Callout.svelte';
  import Dot from '../../ui/Dot.svelte';
  import EmptyState from '../../ui/EmptyState.svelte';
  import IconButton from '../../ui/IconButton.svelte';
  import Modal from '../../ui/Modal.svelte';
  import Segmented from '../../ui/Segmented.svelte';
  import Skeleton from '../../ui/Skeleton.svelte';
  import KindGroups from './KindGroups.svelte';
  import Meter from './Meter.svelte';
  import ObjectDrawer from './ObjectDrawer.svelte';
  import ServerConnect from './ServerConnect.svelte';
  import ObjectRow from './ObjectRow.svelte';
  import StatusBar from './StatusBar.svelte';
  import { t } from '$lib/i18n';
  import {
    STATUS_ORDER,
    coverage,
    formatValue,
    kindLabel,
    leadMetric,
    metricLabel,
    objectId,
    problems,
    statusCounts,
    statusLabel,
    statusRank,
    tiles,
    type ObjectOrder,
  } from '$lib/models/monitorObjects';
  import {
    activateObjects,
    deactivateObjects,
    monitorObjects,
    objectsChoice,
    reloadObjects,
    setObjectsChoice,
  } from '$lib/stores/monitorObjects';
  import { NO_SERVER } from '$lib/stores/monitorFleet';
  import {
    adoptAllFindings,
    adoptFinding,
    checkAll,
    checkEditor,
    closeCheckEditor,
    dismissFinding,
    loadMaintenanceWindows,
    loadMonitoring,
    monitoring,
    monitoringCatalog,
    monitoringDiscovery,
    monitoringFindings,
    monitoringFindingsError,
    monitoringServers,
    openCheckEditor,
    requestScan,
    runCheck,
    toggleCheck,
  } from '$lib/stores/monitoring';
  import { canRunManually } from '$lib/models/monitoring';
  import { adoptNoteLines, ageText, cardNote } from '$lib/models/monitoringText';
  import { holderOf, holderText } from '$lib/models/monitorExceptions';
  import { monitoringApi } from '$lib/api/monitoring';
  import { currentSession } from '$lib/stores/session';
  import type { MonitorCheckType, MonitorException, MonitorFinding } from '$lib/api/types';

  interface Props {
    /** The time "seit" counts from; by default the moment the objects came in. */
    now?: Date;
  }

  let { now }: Props = $props();

  onMount(() => {
    activateObjects();
    return deactivateObjects;
  });

  const st = $derived($monitorObjects);
  const objects = $derived(st.objects);
  // The machine of the page: none for the checks without a server. The store emits with every
  // poll; a derived only passes a changed id on, so a poll neither loads the open history again
  // nor closes it.
  const machine = $derived(st.serverId === NO_SERVER ? null : st.serverId);
  const server = $derived($monitoringServers.find((s) => s.id === machine));
  const name = $derived.by(() => {
    if (st.serverId === NO_SERVER) return $t('monitoring.server.noServer');
    return server ? server.name || server.hostname || server.id : (st.serverId ?? '');
  });
  // Until the host object of P2e, who the server is comes from the server's own data.
  const identity = $derived(
    [
      server && server.hostname !== name ? server.hostname : '',
      server?.osType ? $t(`infra.prov.platform.${server.osType}`) : '',
    ]
      .filter(Boolean)
      .join(' · '),
  );
  const clock = $derived.by(() => {
    void objects;
    return now ?? new Date();
  });
  const summary = $derived(statusCounts(objects));
  const worst = $derived(STATUS_ORDER.find((s) => summary.counts[s] > 0) ?? 'ok');
  const cover = $derived(coverage(objects));
  const vitals = $derived(tiles(objects));
  const issues = $derived(problems(objects));

  const checks = $derived(
    $monitoring.checks.filter((c) => (c.serverId || NO_SERVER) === st.serverId),
  );
  const held = $derived(cardNote($t, checks));
  // The agent's heartbeat: the first plain agent_ping check.
  const heartbeat = $derived(checks.find((c) => c.checkType === 'agent_ping' && !c.moduleId));
  let maintOpen = $state(false);

  // The history has the values of agent_resources; the network checks add their latency.
  const checksOf = (...types: MonitorCheckType[]) =>
    checks.filter((c) => types.includes(c.checkType));
  const hasHistory = $derived(checksOf('agent_resources').length > 0);
  const latencyChecks = $derived(checksOf('ping', 'tcp', 'http'));

  const hasServices = $derived(checksOf('service_process').length > 0);
  // The list loads when its dialog opens. It holds for the server it was opened on.
  let servicesFor = $state<string | null>(null);
  const seen = $derived(new Map(objects.map((o) => [o.checkId, o])));
  const off = $derived(checks.filter((c) => c.enabled === false));
  // Which exception holds a check is only in the exceptions (admins only): read once there is a
  // check that does not run, and again when others stop or start. Without them the objects tell
  // all but a window of the check's own; its switch then answers with the service's reason.
  let exceptions = $state<MonitorException[]>([]);
  const offIds = $derived(off.map((c) => c.id).join());
  $effect(() => {
    const session = currentSession();
    if (!offIds || !session?.isAdmin) return;
    let stale = false;
    monitoringApi.fetchExceptions(session).then(
      (list) => {
        if (!stale) exceptions = list;
      },
      () => {},
    );
    return () => {
      stale = true;
    };
  });
  // Only this block keeps a switched-off check in reach (R-1924), and so it is with one that has
  // no result yet. One an exception holds is in the list with its objects, each marked; without
  // any it stands here and says so in place of its switch. A failed or cut-off read says nothing
  // about a check without a result.
  const switchedOff = $derived(
    off
      .map((check) => {
        const holder = holderOf(check, seen.get(check.id), exceptions, {
          checkType: () => check.checkType,
          tags: () => server?.tags ?? [],
        });
        return { check, heldBy: holder && holderText($t, holder) };
      })
      .filter((row) => row.heldBy === null || !seen.has(row.check.id)),
  );
  const waiting = $derived(
    !st.loaded || st.error || st.truncated
      ? []
      : checks.filter((c) => c.enabled !== false && !seen.has(c.id)),
  );

  // toggleCheck flips the check, so a second click before the reload would switch it off again.
  let switching = $state<string | null>(null);

  async function switchOn(id: string): Promise<void> {
    if (switching) return;
    switching = id;
    try {
      await toggleCheck(id);
      await reloadObjects();
    } finally {
      switching = null;
    }
  }

  let selected = $state<string | null>(null);
  // "Alle aufklappen" holds for the server it was pressed on.
  let allOpenFor = $state<string | null>(null);
  const allOpen = $derived(allOpenFor !== null && allOpenFor === st.serverId);

  function select(id: string): void {
    selected = id;
  }

  // The drawer shows the selected object while the server has it.
  const opened = $derived(
    selected === null ? undefined : objects.find((o) => objectId(o) === selected),
  );
  // An object that left the server must not reopen the drawer when it comes back.
  $effect(() => {
    if (selected !== null && !opened) selected = null;
  });
  const catalogRules = $derived.by(() => {
    const check = opened && $monitoring.checks.find((c) => c.id === opened.checkId);
    return !!check?.moduleId && check.checkType === 'probe';
  });

  // A row hands only its id to the page; the click tells which element opened the drawer,
  // so the focus can go back to it.
  let root: HTMLElement | undefined = $state();
  let opener: HTMLElement | null = null;
  function remember(e: MouseEvent): void {
    const el = (e.target as Element | null)?.closest<HTMLElement>('[data-key]');
    if (el) opener = el;
  }
  $effect(() => {
    const el = root;
    if (!el) return;
    el.addEventListener('click', remember, true);
    return () => el.removeEventListener('click', remember, true);
  });

  async function close(): Promise<void> {
    selected = null;
    await tick();
    if (opener?.isConnected) opener.focus();
    opener = null;
  }

  const look = (s: string) => STATUS_ORDER[statusRank(s)];

  // New findings, scan and "check everything now" (R-1919, R-1920); the monitoring page loads
  // findings and discovery with its own refresh.
  const findings = $derived($monitoringFindings.filter((f) => f.serverId === st.serverId));
  // A failed load keeps the old list, so the block stays and says it is not current; without any
  // list it says the findings cannot be loaded, never that nothing was found.
  const findingsError = $derived(machine ? $monitoringFindingsError : null);
  const discovery = $derived(machine ? $monitoringDiscovery[machine] : undefined);
  const scanInfo = $derived(
    discovery
      ? discovery.scannedAt
        ? $t('monitoring.scan.last', { age: ageText($t, discovery.scannedAt) })
        : $t('monitoring.scan.never')
      : null,
  );
  // Requested and not yet run: the agent picks it up with its next report.
  const scanRequested = $derived(!!discovery?.scanRequestedAt);
  let busy = $state<'scan' | 'all' | null>(null);

  async function scanNow(): Promise<void> {
    const id = st.serverId;
    if (!id || busy) return;
    busy = 'scan';
    try {
      await requestScan(id);
    } finally {
      busy = null;
    }
  }

  async function checkEverything(): Promise<void> {
    const id = st.serverId;
    if (!id || busy) return;
    busy = 'all';
    try {
      if (await checkAll(id)) await reloadObjects();
    } finally {
      busy = null;
    }
  }

  // What adopting left out stays visible until closed or the next adopt.
  let adoptNote = $state<{ serverId: string; lines: string[] } | null>(null);
  const adoptLines = $derived(adoptNote?.serverId === st.serverId ? adoptNote.lines : []);

  function showAdoptNote(serverId: string, lines: string[]): void {
    adoptNote = lines.length > 0 ? { serverId, lines } : null;
  }
  async function adopt(f: MonitorFinding): Promise<void> {
    adoptNote = null;
    const result = await adoptFinding(f.id);
    if (result) showAdoptNote(f.serverId, adoptNoteLines($t, [result], [], $monitoringCatalog));
  }
  async function dismiss(f: MonitorFinding): Promise<void> {
    await dismissFinding(f.id);
  }
  async function adoptAll(): Promise<void> {
    const serverId = st.serverId;
    if (!serverId) return;
    adoptNote = null;
    const before = findings;
    const result = await adoptAllFindings(serverId);
    if (!result) return;
    showAdoptNote(
      serverId,
      adoptNoteLines($t, result.adopted, result.failed, $monitoringCatalog, before),
    );
  }
</script>

<div class="page-objects" bind:this={root}>
  <header class="head" data-worst={st.loaded && objects.length ? worst : undefined}>
    <div class="title">
      {#if st.loaded && objects.length}
        <Dot st={worst} size={12} ring label={statusLabel($t, worst)} />
      {/if}
      <h2>{name}</h2>
    </div>
    {#if identity}<p class="identity">{identity}</p>{/if}
    {#if st.loaded && objects.length}
      <div class="sv-bar">
        <StatusBar counts={summary.counts} hidden={summary.hidden} height={8} grow />
      </div>
      <p class="coverage" data-testid="coverage">
        {$t('monitoring.objects.coverage', {
          watched: cover.watched,
          hidden: cover.hidden,
          notCollected: cover.notCollected,
        })}
      </p>
    {/if}
    {#if held}<p class="held">{held}</p>{/if}
    {#if st.serverId}
      {#if scanInfo}<p class="scan-info">{scanInfo}</p>{/if}
      <div class="actions">
        {#if server}
          {#key server.id}<ServerConnect {server} />{/key}
        {/if}
        {#if machine}
          <Button
            variant="ghost"
            size="sm"
            iconLeft={RefreshCw}
            data-action="scan-now"
            loading={busy === 'scan'}
            disabled={busy !== null || scanRequested}
            onclick={() => void scanNow()}
            >{scanRequested ? $t('monitoring.scan.requested') : $t('monitoring.scan.now')}</Button
          >
          <Button
            variant="secondary"
            size="sm"
            iconLeft={ListChecks}
            data-action="check-all"
            title={$t('monitoring.checkAll.hint')}
            loading={busy === 'all'}
            disabled={busy !== null}
            onclick={() => void checkEverything()}>{$t('monitoring.checkAll')}</Button
          >
          {#if hasServices}
            <Button
              variant="ghost"
              size="sm"
              iconLeft={Cog}
              data-action="services-all"
              onclick={() => (servicesFor = machine)}>{$t('monitoring.services.list.title')}</Button
            >
          {/if}
          <Button
            variant="ghost"
            size="sm"
            iconLeft={Wrench}
            data-action="maintenance-new"
            onclick={() => (maintOpen = true)}>{$t('monitoring.maint.title')}</Button
          >
        {/if}
        <Button
          size="sm"
          iconLeft={Plus}
          data-action="check-new"
          onclick={() => openCheckEditor(null, machine ?? '')}
          >{$t('monitoring.checkEdit.add')}</Button
        >
      </div>
    {/if}
    {#if heartbeat}
      <MonHeartbeatBar checkId={heartbeat.id} />
    {/if}
  </header>

  {#if adoptLines.length > 0}
    <div class="adopt-note" role="status">
      <Callout tone="warning" icon={TriangleAlert} title={$t('monitoring.findings.partial')}>
        <ul class="adopt-note-list">
          {#each adoptLines as line, i (i)}
            <li>{line}</li>
          {/each}
        </ul>
        {#snippet action()}
          <IconButton
            icon={X}
            size="sm"
            label={$t('action.close')}
            onclick={() => (adoptNote = null)}
          />
        {/snippet}
      </Callout>
    </div>
  {/if}

  {#if findings.length > 0 || findingsError}
    <section class="block" aria-labelledby="objects-findings">
      <h3 id="objects-findings">{$t('monitoring.card.findings', { count: findings.length })}</h3>
      {#if findingsError}
        <p class="none" role="status">
          {findings.length > 0
            ? $t('monitoring.findings.stale', { error: findingsError })
            : $t('monitoring.findings.unavailable')}
        </p>
      {/if}
      {#if findings.length > 0}
        <FindingsInbox {findings} onAdopt={adopt} onDismiss={dismiss} onAdoptAll={adoptAll} />
      {/if}
    </section>
  {/if}

  {#if switchedOff.length > 0}
    <section class="block" aria-labelledby="objects-off">
      <h3 id="objects-off">{$t('monitoring.objects.off', { count: switchedOff.length })}</h3>
      <ul class="list-box off-list">
        {#each switchedOff as { check: c, heldBy } (c.id)}
          <li class="off-row">
            <span class="off-name">{c.name}</span>
            <span class="off-type">{c.checkType}</span>
            {#if heldBy}<span class="off-held">{heldBy}</span>{/if}
            <Button size="sm" variant="ghost" onclick={() => openCheckEditor(c, c.serverId ?? '')}
              >{$t('action.edit')}</Button
            >
            {#if !heldBy}
              <Button
                size="sm"
                variant="secondary"
                loading={switching === c.id}
                disabled={switching !== null}
                onclick={() => void switchOn(c.id)}>{$t('monitoring.objects.switchOn')}</Button
              >
            {/if}
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  {#if waiting.length > 0}
    <section class="block" aria-labelledby="objects-waiting">
      <h3 id="objects-waiting">{$t('monitoring.objects.waiting', { count: waiting.length })}</h3>
      <ul class="list-box off-list">
        {#each waiting as c (c.id)}
          <li class="off-row">
            <span class="off-name">{c.name}</span>
            <span class="off-type">{c.checkType}</span>
            <Button size="sm" variant="ghost" onclick={() => openCheckEditor(c, c.serverId ?? '')}
              >{$t('action.edit')}</Button
            >
            {#if canRunManually(c)}
              <Button size="sm" variant="secondary" onclick={() => void runCheck(c.id)}
                >{$t('monitoring.check.runNow')}</Button
              >
            {/if}
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  {#if st.error}
    <div role="alert">
      <Callout tone="danger">
        {$t('monitoring.objects.loadError', { message: st.error })}
        {#snippet action()}
          <Button
            size="sm"
            variant="secondary"
            loading={st.loading}
            onclick={() => void reloadObjects()}>{$t('action.retry')}</Button
          >
        {/snippet}
      </Callout>
    </div>
  {/if}
  {#if st.truncated}
    <Callout tone="warning">{$t('monitoring.objects.truncated')}</Callout>
  {/if}
  {#if !st.loaded}
    <div class="loading" aria-busy="true">
      <span class="sr-only">{$t('monitoring.objects.loading')}</span>
      <div class="loading-tiles">
        {#each [0, 1, 2, 3] as i (i)}<Skeleton height={84} radius="var(--radius-lg)" />{/each}
      </div>
      <Skeleton height={36} count={5} gap={6} />
    </div>
  {:else if objects.length === 0}
    {#if !st.error && waiting.length === 0}
      <EmptyState description={$t('monitoring.objects.empty')} />
    {/if}
  {:else}
    {#if vitals.length > 0}
      <div class="vitals" role="group" aria-label={$t('monitoring.objects.vitals')}>
        {#each vitals as v, i (objectId(v))}
          {@const m = leadMetric(v)}
          <button
            type="button"
            class="vital"
            data-status={look(v.status)}
            data-vital={v.kind}
            data-key={v.key}
            style:--i={i}
            class:selected={selected === objectId(v)}
            aria-haspopup="dialog"
            onclick={() => select(objectId(v))}
          >
            <span class="v-head">
              <Dot st={look(v.status)} size={6} label={statusLabel($t, v.status)} />
              {kindLabel($t, v.kind)}
            </span>
            {#if m}
              <span class="v-value">{formatValue($t, m)}</span>
              <span class="v-meta">
                <span class="v-label">{metricLabel($t, m.key)}</span>
                <Meter metric={m} width={72} />
              </span>
            {:else}
              <span class="v-value">{statusLabel($t, v.status)}</span>
            {/if}
            <span class="v-reason" title={v.reason}>{v.reason}</span>
          </button>
        {/each}
      </div>
    {/if}

    <section class="block" aria-labelledby="objects-problems">
      <h3 id="objects-problems">
        {$t('monitoring.objects.problems')} <span class="count">{issues.length}</span>
      </h3>
      {#if issues.length === 0}
        <p class="none">{$t('monitoring.objects.noProblems')}</p>
      {:else}
        <div class="list-box">
          {#each issues as o (objectId(o))}
            <ObjectRow object={o} now={clock} selected={selected === objectId(o)} onOpen={select} />
          {/each}
        </div>
      {/if}
    </section>

    <section class="block" aria-labelledby="objects-all">
      <div class="objects-head">
        <h3 id="objects-all">
          {$t('monitoring.objects.objects')} <span class="count">{objects.length}</span>
        </h3>
        <Segmented
          options={[
            { value: 'state', label: $t('monitoring.objects.order.state') },
            { value: 'name', label: $t('monitoring.objects.order.name') },
          ]}
          value={$objectsChoice.groups}
          label={$t('monitoring.objects.order')}
          onChange={(v) => setObjectsChoice({ groups: v as ObjectOrder })}
        />
        <button
          type="button"
          class="toggle"
          aria-pressed={allOpen}
          onclick={() => (allOpenFor = allOpen ? null : st.serverId)}
          >{allOpen ? $t('monitoring.objects.closeAll') : $t('monitoring.objects.openAll')}</button
        >
      </div>
      {#key st.serverId}
        <KindGroups
          {objects}
          now={clock}
          order={$objectsChoice.groups}
          {selected}
          open={allOpen}
          onOpen={select}
        />
      {/key}
    </section>
  {/if}

  {#if machine && hasHistory}
    {#key machine}
      <div class="block">
        <MonCard title={$t('monitoring.history.title')} status={null} defaultOpen={false}>
          <HistoryPanel serverId={machine} serverName={name} {latencyChecks} refresh={objects} />
        </MonCard>
      </div>
    {/key}
  {/if}

  {#if machine}
    <MonCosts serverId={machine} />
  {/if}
</div>

{#if machine}
  <Modal
    open={servicesFor === machine}
    title={$t('monitoring.services.list.title')}
    width="1040px"
    onClose={() => (servicesFor = null)}
  >
    <ServiceList
      serverId={machine}
      platform={server?.osType ?? null}
      onJournal={() => (servicesFor = null)}
    />
  </Modal>
{/if}

{#if $checkEditor.open}
  <MonitorCheckModal
    target={$checkEditor.target}
    serverId={$checkEditor.serverId}
    onClose={closeCheckEditor}
    onSaved={() => void loadMonitoring()}
  />
{/if}

{#if machine && maintOpen}
  <MaintenanceModal
    editing={null}
    serverId={machine}
    onClose={() => (maintOpen = false)}
    onSaved={() => void loadMaintenanceWindows()}
  />
{/if}

{#if opened}
  {#key objectId(opened)}
    <ObjectDrawer
      object={opened}
      objects={$monitorObjects.objects}
      now={clock}
      {catalogRules}
      onClose={() => void close()}
    />
  {/key}
{/if}

<style>
  .head {
    margin-bottom: var(--space-5);
    padding: var(--space-4) var(--space-5);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
  }
  .head[data-worst='critical'] {
    border-color: var(--danger-border);
    box-shadow: inset 0 3px 0 var(--danger);
  }
  .head[data-worst='warning'] {
    border-color: var(--warning-border);
    box-shadow: inset 0 3px 0 var(--warning);
  }
  .title {
    display: flex;
    align-items: center;
    gap: var(--space-3);
  }
  h2 {
    margin: 0;
    font-size: var(--text-2xl);
    color: var(--text-strong);
  }
  .identity,
  .coverage,
  .held,
  .scan-info {
    margin: var(--space-1) 0 0;
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .coverage,
  .scan-info {
    color: var(--text-subtle);
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    gap: var(--space-2);
    margin-top: var(--space-3);
  }
  .adopt-note {
    margin-bottom: var(--space-4);
  }
  .adopt-note-list {
    margin: 0;
    padding-left: var(--space-5);
  }
  .sv-bar {
    max-width: 480px;
    margin-top: var(--space-3);
  }
  .loading {
    display: flex;
    flex-direction: column;
    gap: var(--space-5);
  }
  .loading-tiles {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: var(--space-3);
  }
  .vitals {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: var(--space-3);
    margin-bottom: var(--space-6);
  }
  .vital {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
    color: var(--text);
    font: inherit;
    text-align: left;
    cursor: pointer;
    animation: rise 380ms var(--ease-out) backwards;
    animation-delay: calc(80ms + var(--i) * 60ms);
    transition:
      border-color var(--dur-fast) var(--ease-standard),
      box-shadow var(--dur-base) var(--ease-out),
      transform var(--dur-base) var(--ease-out);
  }
  .vital:hover {
    border-color: var(--border-hover);
    box-shadow: var(--shadow-md);
    transform: translateY(-2px);
  }
  .vital.selected {
    background: var(--surface-active);
  }
  .vital[data-status='critical'] {
    border-color: var(--danger-border);
    background: var(--danger-bg);
  }
  .vital[data-status='warning'] {
    border-color: var(--warning-border);
    background: var(--warning-bg);
  }
  .v-head {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .v-value {
    font-size: var(--text-2xl);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--text-strong);
  }
  .v-meta {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-xs);
    color: var(--text-subtle);
  }
  .v-reason {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: var(--text-xs);
    color: var(--text-subtle);
  }
  .block {
    margin-bottom: var(--space-6);
  }
  h3 {
    margin: 0 0 var(--space-2);
    font-size: var(--text-base);
    color: var(--text-strong);
  }
  .count {
    color: var(--text-subtle);
    font-weight: 400;
  }
  .none {
    margin: 0;
    color: var(--text-muted);
  }
  .list-box {
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
    overflow: hidden;
  }
  .off-list {
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .off-row {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-2) var(--space-3);
    border-bottom: 1px solid var(--border);
  }
  .off-row:last-child {
    border-bottom: 0;
  }
  .off-name {
    flex: 1;
    color: var(--text-strong);
  }
  .off-type,
  .off-held {
    font-size: var(--text-xs);
    color: var(--text-subtle);
  }
  .list-box :global(.row:last-child) {
    border-bottom: 0;
  }
  .objects-head {
    display: flex;
    align-items: baseline;
    gap: var(--space-3);
    margin-bottom: var(--space-2);
  }
  .objects-head h3 {
    flex: 1;
    margin: 0;
  }
  .toggle {
    padding: 0;
    border: 0;
    background: none;
    font: inherit;
    font-size: var(--text-sm);
    color: var(--accent);
    cursor: pointer;
  }
  @keyframes rise {
    from {
      opacity: 0;
      transform: translateY(10px);
    }
  }
  /* Phone: two tiles per line, the order switch wraps under the heading. */
  @media (max-width: 760px) {
    .head {
      padding: var(--space-3) var(--space-4);
    }
    .title {
      flex-wrap: wrap;
      row-gap: var(--space-1);
    }
    h2 {
      font-size: var(--text-xl);
    }
    .vitals {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: var(--space-2);
    }
    .objects-head {
      flex-wrap: wrap;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .vital {
      animation: none;
    }
  }
</style>
