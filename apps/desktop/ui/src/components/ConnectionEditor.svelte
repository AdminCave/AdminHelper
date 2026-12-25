<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { backdropDismiss } from '$lib/utils/backdrop';
  import { discardGuard } from './ui/discard';
  import { errMsg } from '$lib/utils/errors';
  import type {
    Connection,
    ConnectionKind,
    RdpConnectionOptions,
    SshForward,
    SshOptions,
  } from '$lib/bridge/types';
  import {
    DEFAULT_PORTS,
    KIND_LABELS,
    emptyConnection,
    normalizeConnection,
    ownTextOf,
    parseTags,
    shownName,
    validateConnection,
  } from '$lib/models/connection';
  import { editorState, closeEditor } from '$lib/stores/editor';
  import { upsert, remove } from '$lib/stores/connections';
  import { reportError, showStatus } from '$lib/stores/statusBar';
  import { initiateConnect } from '$lib/stores/connectFlow';
  import * as bridge from '$lib/bridge';
  import { accelerateScroll, PANEL_FACTOR } from '$lib/utils/scrollAcceleration';
  import { t } from '$lib/i18n';
  import { confirmDialog } from './ui/ConfirmDialog.svelte';
  import Segmented from './ui/Segmented.svelte';
  import Tabs from './ui/Tabs.svelte';
  import { get } from 'svelte/store';
  import { settings, session } from '$lib/stores/session';
  import { infraServers, loadServers } from '$lib/stores/infra';

  type EditorTab = 'general' | 'auth' | 'options' | 'display';

  let form = $state<Connection>(emptyConnection());
  // The options of both kinds stay editable across a type switch; collect() keeps the ones of
  // the saved kind and drops what is left empty (R-1066).
  let ssh = $state<SshOptions & { forwards: SshForward[] }>({ forwards: [] });
  let rdp = $state<RdpConnectionOptions>({});
  let tagsInput = $state('');
  // A connection of a server shows a name the server derives from its own (R-1210); the editor
  // edits only the own text in it. Read from the server's list: the bridge brings no label.
  let opened = $state<Connection | null>(null);
  let ownInput = $state<string | null>(null);
  const editServer = $derived($infraServers.find((s) => s.id === form.serverId));
  const ownText = $derived(
    ownInput ??
      (opened?.serverId
        ? ownTextOf(
            opened,
            $infraServers.find((s) => s.id === opened?.serverId),
          )
        : form.name),
  );
  let isNew = $state(true);
  let tab = $state<EditorTab>('general');
  // Servers exist only behind a server session, and only an admin may list them (GET /api/servers)
  // or save a connection; anyone else would get a 403 on every opening.
  const assignServer = $derived($settings?.mode === 'server' && $session?.isAdmin === true);
  // A server connection shows the server's name field; until its server is in the list, the free
  // field would hold the display name and a rename would stack onto it (R-1358).
  const nameLocked = $derived(assignServer && !!form.serverId && !editServer);
  const tabs = $derived(
    form.kind === 'web'
      ? []
      : [
          { id: 'general', label: $t('editor.tab.general') },
          { id: 'auth', label: $t('editor.tab.auth') },
          form.kind === 'ssh'
            ? { id: 'options', label: $t('editor.tab.options') }
            : { id: 'display', label: $t('editor.tab.display') },
        ],
  );
  // One panel swaps its content per tab, so every tab controls the same element (R-2205).
  const PANEL_ID = 'editor-panel';
  const panels = $derived(Object.fromEntries(tabs.map((t) => [t.id, PANEL_ID])));
  // An id the list does not know (not loaded, failed, or stale) stays selectable, or saving would drop it.
  const unknownServer = $derived(
    !!form.serverId && !$infraServers.some((s) => s.id === form.serverId),
  );
  // The delete question sits in App's layer, outside this overlay, but the focus stays on
  // "Delete" in here: its Escape reaches the overlay's handler before the dialog's own and
  // would close the editor under the question. A count, as in SettingsModal: a second click
  // replaces the open question, and the first one's end must not lift the second one's guard.
  let asking = 0;
  // What the editor held on opening: a dismiss by backdrop or Escape with anything else asks
  // first (R-2066). Cancel and × stay a plain close. The raw fields, not collect(): its name
  // follows the server list, which may load only after the opening.
  let pristine = '';
  const discard = discardGuard();
  const snapshot = (...fields: unknown[]): string => JSON.stringify(fields);
  async function dismiss(): Promise<void> {
    if (asking || discard.busy) return;
    if (await discard.confirm(snapshot(form, tagsInput, ownInput, ssh, rdp) !== pristine)) {
      onClose();
    }
  }

  $effect(() => {
    const st = $editorState;
    if (!st.open) return;
    const base = st.target ? { ...st.target } : emptyConnection();
    form = base;
    opened = st.target ?? null;
    ownInput = null;
    const tags = (base.tags ?? []).join(', ');
    tagsInput = tags;
    const own = base.options ?? {};
    const nextSsh = { ...own.ssh, forwards: (own.ssh?.forwards ?? []).map((f) => ({ ...f })) };
    const nextRdp = { ...own.rdp };
    ssh = nextSsh;
    rdp = nextRdp;
    pristine = snapshot(base, tags, null, nextSsh, nextRdp);
    isNew = st.target === null;
    tab = 'general';
  });

  $effect(() => {
    // The servers load with the infrastructure page; an editor opened before needs them too.
    // Read untracked: loadServers writes the store the list derives from, and an empty answer
    // would start the effect again without end.
    if ($editorState.open && assignServer && get(infraServers).length === 0) void loadServers();
  });

  function collect(): Connection {
    // With a server the own text goes as the name, or the server's name without one: the server
    // stores no own text for a name that only repeats it (R-1210), and a server from before
    // takes it as the name it requires.
    const name = editServer ? ownText.trim() || editServer.name : form.name;
    return normalizeConnection({
      ...form,
      name,
      tags: parseTags(tagsInput),
      id: form.id,
      options: { ssh, rdp },
    });
  }

  // A select's "Global" option is the empty value: the field is left out and the global
  // setting holds.
  const tri = (v: boolean | null | undefined): string =>
    v === true ? 'on' : v === false ? 'off' : '';
  const fromTri = (v: string): boolean | undefined =>
    v === 'on' ? true : v === 'off' ? false : undefined;
  const picked = (e: Event): string => (e.currentTarget as HTMLSelectElement).value;

  function addForward(): void {
    ssh.forwards = [...ssh.forwards, { type: 'L', listen: '', target: '' }];
  }

  function removeForward(i: number): void {
    ssh.forwards = ssh.forwards.filter((_, j) => j !== i);
  }

  async function onSave(): Promise<void> {
    const conn = collect();
    const result = validateConnection(conn);
    if (!result.ok) {
      reportError(result.message ?? $t('editor.validation.failed'));
      return;
    }
    try {
      await upsert(conn);
      showStatus($t('editor.status.saved'));
      // Close on save (matches the hub modal). In server mode the saved item
      // gets a server-assigned id on reload, so keeping the editor open with the
      // old client id would create a duplicate on a second save.
      closeEditor();
    } catch (err) {
      reportError(errMsg(err));
    }
  }

  async function onDelete(): Promise<void> {
    if (isNew) return;
    const target = form;
    asking += 1;
    const ok = await confirmDialog(
      $t('editor.deleteConfirm', { name: target.name || target.host }),
      { confirmLabel: $t('action.delete') },
    );
    asking -= 1;
    if (!ok) return;
    try {
      await remove(target.id);
      if (target.kind === 'rdp') {
        try {
          await bridge.deletePassword(target);
        } catch {
          // non-fatal
        }
      }
      showStatus($t('editor.status.deleted'));
      closeEditor();
    } catch (err) {
      reportError(errMsg(err));
    }
  }

  async function onConnect(): Promise<void> {
    const conn = collect();
    const result = validateConnection(conn);
    if (!result.ok) {
      reportError(result.message ?? $t('editor.validation.failed'));
      return;
    }
    await initiateConnect(conn, true);
  }

  function onClose(): void {
    closeEditor();
  }

  function setKind(k: ConnectionKind): void {
    form = { ...form, kind: k };
    tab = 'general';
  }
</script>

{#if $editorState.open}
  <div
    class="editor-overlay"
    role="dialog"
    aria-modal="true"
    use:backdropDismiss={() => void dismiss()}
    onkeydown={(e) => {
      if (e.key === 'Escape') void dismiss();
    }}
    tabindex="-1"
  >
    <div class="editor-panel" use:accelerateScroll={PANEL_FACTOR}>
      <div class="panel-header">
        <h2 class="panel-title">
          {isNew ? $t('editor.title.new') : form.name || $t('editor.title.fallback')}
        </h2>
        <button class="btn ghost small" onclick={onClose} aria-label={$t('editor.close')}>×</button>
      </div>

      <div class="editor-head">
        <Segmented
          size="md"
          label={$t('editor.field.kind')}
          value={form.kind}
          onChange={(v) => setKind(v as ConnectionKind)}
          options={[
            { value: 'ssh', label: 'SSH' },
            { value: 'rdp', label: 'RDP' },
            { value: 'web', label: 'Web' },
          ]}
        />
        {#if tabs.length > 0}
          <Tabs
            {tabs}
            value={tab}
            label={$t('editor.tabs')}
            {panels}
            onChange={(id) => (tab = id as EditorTab)}
          />
        {/if}
      </div>

      {#if tab === 'general' || form.kind === 'web'}
        <div
          class="form-grid"
          id={tabs.length > 0 ? PANEL_ID : undefined}
          role={tabs.length > 0 ? 'tabpanel' : undefined}
        >
          {#if editServer}
            <label class="field">
              <span class="field-label">{$t('editor.field.label')}</span>
              <input
                type="text"
                name="name"
                value={ownText}
                oninput={(e) => (ownInput = (e.currentTarget as HTMLInputElement).value)}
                placeholder={KIND_LABELS[form.kind]}
              />
              <span class="field-hint" data-testid="shown-as"
                >{$t('editor.field.shownAs')}
                {shownName(
                  editServer.name,
                  ownText,
                  form.kind,
                  opened?.name.endsWith(' (FRP)') ?? false,
                )}</span
              >
            </label>
          {:else}
            <label class="field">
              <span class="field-label">{$t('editor.field.name')}</span>
              <input
                type="text"
                name="name"
                bind:value={form.name}
                placeholder={$t('editor.field.name.placeholder')}
                disabled={nameLocked}
                required
              />
            </label>
          {/if}

          {#if assignServer}
            <label class="field">
              <span class="field-label">{$t('editor.field.server')}</span>
              <select
                name="serverId"
                value={form.serverId ?? ''}
                onchange={(e) => {
                  const v = (e.currentTarget as HTMLSelectElement).value;
                  const chosen = $infraServers.find((s) => s.id === v);
                  // An empty host starts at the chosen server's address (R-1210).
                  const host = form.host?.trim() ? form.host : (chosen?.hostname ?? form.host);
                  form = { ...form, serverId: v === '' ? null : v, host };
                }}
              >
                <option value="">{$t('editor.field.server.none')}</option>
                {#each $infraServers as s (s.id)}
                  <option value={s.id}>{s.name}</option>
                {/each}
                {#if unknownServer}
                  <option value={form.serverId}>{$t('editor.field.server.unknown')}</option>
                {/if}
              </select>
              <span class="field-hint">{$t('editor.field.server.hint')}</span>
            </label>
          {:else}
            <div></div>
          {/if}

          {#if form.kind !== 'web'}
            <label class="field">
              <span class="field-label">{$t('editor.field.host')}</span>
              <input
                type="text"
                name="host"
                bind:value={form.host}
                placeholder={$t('editor.field.host.placeholder')}
              />
            </label>

            <label class="field">
              <span class="field-label">{$t('editor.field.port')}</span>
              <input
                type="number"
                value={form.port ?? ''}
                oninput={(e) => {
                  const v = (e.currentTarget as HTMLInputElement).value;
                  form = { ...form, port: v === '' ? null : Number(v) };
                }}
                placeholder={form.kind === 'ssh'
                  ? String(DEFAULT_PORTS.ssh)
                  : String(DEFAULT_PORTS.rdp)}
              />
            </label>

            <label class="field">
              <span class="field-label">{$t('editor.field.username')}</span>
              <input type="text" bind:value={form.username} />
            </label>

            {#if form.kind === 'rdp'}
              <label class="field">
                <span class="field-label">{$t('editor.field.domain')}</span>
                <input type="text" bind:value={form.domain} />
              </label>
            {/if}
          {:else}
            <label class="field" style="grid-column: span 2;">
              <span class="field-label">{$t('editor.field.url')}</span>
              <input
                type="url"
                bind:value={form.url}
                placeholder={$t('editor.field.url.placeholder')}
                required
              />
            </label>
          {/if}

          <label class="field" style="grid-column: span 2;">
            <span class="field-label">{$t('editor.field.tags')}</span>
            <input
              type="text"
              bind:value={tagsInput}
              placeholder={$t('editor.field.tags.placeholder')}
            />
          </label>

          <label class="field" style="grid-column: span 2;">
            <span class="field-label">{$t('editor.field.notes')}</span>
            <textarea rows="3" bind:value={form.notes}></textarea>
          </label>

          <div class="field" style="grid-column: span 2;">
            <span class="field-label">{$t('editor.field.lastUsed')}</span>
            <!-- A value inside .field, whose global rule styles labels: no caps, no spacing. -->
            <div
              data-testid="editor-last-used"
              style="color: var(--text-muted); text-transform: none; letter-spacing: normal;"
            >
              {form.lastUsed ? new Date(form.lastUsed).toLocaleString() : '-'}
            </div>
          </div>
        </div>
      {:else}
        <div class="form-grid" id={PANEL_ID} role="tabpanel">
          {#if tab === 'options'}
            <label class="field" style="grid-column: span 2;">
              <span class="field-label">{$t('editor.field.jumpHost')}</span>
              <input
                type="text"
                name="jumpHost"
                bind:value={ssh.jumpHost}
                placeholder={$t('editor.field.jumpHost.placeholder')}
              />
              <span class="field-hint">{$t('editor.field.jumpHost.hint')}</span>
            </label>

            <div class="field" style="grid-column: span 2;">
              <span class="field-label">{$t('editor.field.forwards')}</span>
              {#each ssh.forwards as fwd, i (i)}
                <div class="forward-row" data-testid="forward-row">
                  <select
                    name="forwardType"
                    aria-label={$t('editor.forward.type')}
                    bind:value={fwd.type}
                  >
                    <option value="L">{$t('editor.forward.L')}</option>
                    <option value="R">{$t('editor.forward.R')}</option>
                    <option value="D">{$t('editor.forward.D')}</option>
                  </select>
                  <input
                    type="text"
                    name="forwardListen"
                    aria-label={$t('editor.forward.listen')}
                    placeholder={$t('editor.forward.listen')}
                    bind:value={fwd.listen}
                  />
                  {#if fwd.type !== 'D'}
                    <input
                      type="text"
                      name="forwardTarget"
                      aria-label={$t('editor.forward.target')}
                      placeholder={$t('editor.forward.target')}
                      bind:value={fwd.target}
                    />
                  {:else}
                    <div></div>
                  {/if}
                  <button class="btn ghost small" onclick={() => removeForward(i)}>
                    {$t('editor.forward.remove')}
                  </button>
                </div>
              {/each}
              <div>
                <button class="btn small" data-testid="forward-add" onclick={addForward}>
                  {$t('editor.forward.add')}
                </button>
              </div>
            </div>

            <label class="field">
              <span class="field-label">{$t('editor.field.agentForwarding')}</span>
              <select
                name="agentForwarding"
                value={tri(ssh.agentForwarding)}
                onchange={(e) => (ssh.agentForwarding = fromTri(picked(e)))}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="on">{$t('editor.option.on')}</option>
                <option value="off">{$t('editor.option.off')}</option>
              </select>
            </label>

            <label class="field">
              <span class="field-label">{$t('editor.field.compression')}</span>
              <select
                name="compression"
                value={tri(ssh.compression)}
                onchange={(e) => (ssh.compression = fromTri(picked(e)))}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="on">{$t('editor.option.on')}</option>
                <option value="off">{$t('editor.option.off')}</option>
              </select>
            </label>

            <label class="field">
              <span class="field-label">{$t('editor.field.keepalive')}</span>
              <input
                type="number"
                name="keepalive"
                min="1"
                max="3600"
                value={ssh.keepalive ?? ''}
                placeholder={$t('editor.option.global')}
                oninput={(e) => {
                  const v = (e.currentTarget as HTMLInputElement).value;
                  ssh.keepalive = v === '' ? undefined : Number(v);
                }}
              />
            </label>
          {:else if tab === 'display'}
            <span class="field-hint" style="grid-column: span 2;">{$t('editor.display.hint')}</span>
            <label class="field">
              <span class="field-label">{$t('settings.rdp.scaling')}</span>
              <select
                name="scalingMode"
                value={rdp.scalingMode ?? ''}
                onchange={(e) =>
                  (rdp.scalingMode = (picked(e) ||
                    undefined) as RdpConnectionOptions['scalingMode'])}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="auto">{$t('settings.rdp.scaling.auto')}</option>
                <option value="normal">{$t('settings.rdp.scaling.normal')}</option>
                <option value="hdpi">{$t('settings.rdp.scaling.hdpi')}</option>
              </select>
            </label>

            <label class="field">
              <span class="field-label">{$t('settings.rdp.windowMode')}</span>
              <select
                name="windowMode"
                value={rdp.windowMode ?? ''}
                onchange={(e) =>
                  (rdp.windowMode = (picked(e) || undefined) as RdpConnectionOptions['windowMode'])}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="fit">{$t('settings.rdp.window.fit')}</option>
                <option value="fullscreen">{$t('settings.rdp.window.fullscreen')}</option>
                <option value="multimon">{$t('settings.rdp.window.multimon')}</option>
                <option value="custom">{$t('settings.rdp.window.custom')}</option>
              </select>
            </label>

            <label class="field">
              <span class="field-label">{$t('settings.rdp.customSize')}</span>
              <input
                type="text"
                name="customSize"
                bind:value={rdp.customSize}
                placeholder={$t('settings.rdp.customSize.placeholder')}
              />
            </label>

            <label class="field">
              <span class="field-label">{$t('settings.rdp.performance')}</span>
              <select
                name="performanceProfile"
                value={rdp.performanceProfile ?? ''}
                onchange={(e) =>
                  (rdp.performanceProfile = (picked(e) ||
                    undefined) as RdpConnectionOptions['performanceProfile'])}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="auto">{$t('settings.rdp.perf.auto')}</option>
                <option value="lan">{$t('settings.rdp.perf.lan')}</option>
                <option value="broadband">{$t('settings.rdp.perf.broadband')}</option>
                <option value="low">{$t('settings.rdp.perf.low')}</option>
              </select>
            </label>

            <label class="field">
              <span class="field-label">{$t('editor.field.drives')}</span>
              <select
                name="drives"
                value={tri(rdp.drives)}
                onchange={(e) => (rdp.drives = fromTri(picked(e)))}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="on">{$t('editor.option.on')}</option>
                <option value="off">{$t('editor.option.off')}</option>
              </select>
            </label>

            <label class="field">
              <span class="field-label">{$t('editor.field.audio')}</span>
              <select
                name="audio"
                value={rdp.audio ?? ''}
                onchange={(e) =>
                  (rdp.audio = (picked(e) || undefined) as RdpConnectionOptions['audio'])}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="local">{$t('editor.audio.local')}</option>
                <option value="remote">{$t('editor.audio.remote')}</option>
                <option value="off">{$t('editor.audio.off')}</option>
              </select>
            </label>

            <label class="field">
              <span class="field-label">{$t('editor.field.printers')}</span>
              <select
                name="printers"
                value={tri(rdp.printers)}
                onchange={(e) => (rdp.printers = fromTri(picked(e)))}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="on">{$t('editor.option.on')}</option>
                <option value="off">{$t('editor.option.off')}</option>
              </select>
            </label>

            <label class="field">
              <span class="field-label">{$t('editor.field.clipboard')}</span>
              <select
                name="clipboard"
                value={tri(rdp.clipboard)}
                onchange={(e) => (rdp.clipboard = fromTri(picked(e)))}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="on">{$t('editor.option.on')}</option>
                <option value="off">{$t('editor.option.off')}</option>
              </select>
            </label>

            <label class="field">
              <span class="field-label">{$t('editor.field.nla')}</span>
              <select
                name="nla"
                value={tri(rdp.nla)}
                onchange={(e) => (rdp.nla = fromTri(picked(e)))}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="on">{$t('editor.option.on')}</option>
                <option value="off">{$t('editor.option.off')}</option>
              </select>
            </label>

            <label class="field" style="grid-column: span 2;">
              <span class="field-label">{$t('editor.field.gateway')}</span>
              <input
                type="text"
                name="gateway"
                bind:value={rdp.gateway}
                placeholder={$t('editor.field.gateway.placeholder')}
              />
            </label>
          {:else if form.kind === 'ssh'}
            <label class="field">
              <span class="field-label">{$t('editor.field.authMethod')}</span>
              <select
                name="authMethod"
                value={ssh.authMethod ?? ''}
                onchange={(e) =>
                  (ssh.authMethod = (picked(e) || undefined) as SshOptions['authMethod'])}
              >
                <option value="">{$t('editor.option.global')}</option>
                <option value="key">{$t('editor.authMethod.key')}</option>
                <option value="agent">{$t('editor.authMethod.agent')}</option>
                <option value="password">{$t('editor.authMethod.password')}</option>
              </select>
            </label>
            <div></div>
            <label class="field" style="grid-column: span 2;">
              <span class="field-label">{$t('editor.field.keyPath')}</span>
              <input
                type="text"
                bind:value={form.keyPath}
                placeholder={$t('editor.field.keyPath.placeholder')}
              />
            </label>
          {:else}
            <label class="field checkbox" style="grid-column: span 2;">
              <input type="checkbox" bind:checked={form.trustCert} />
              <span>{$t('editor.field.trustCert')}</span>
            </label>
          {/if}
        </div>
      {/if}

      <div class="panel-actions">
        {#if !isNew}
          <button class="btn danger" onclick={onDelete}>{$t('action.delete')}</button>
        {/if}
        <div style="flex: 1;"></div>
        <button class="btn" onclick={onClose}>{$t('action.cancel')}</button>
        <button class="btn save" onclick={onSave}>{$t('action.save')}</button>
        <button class="btn primary" onclick={onConnect}>{$t('action.connect')}</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .editor-overlay {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.55);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: var(--z-dialog);
    padding: var(--sp-4);
  }
  .editor-panel {
    background: var(--bg-panel);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    width: 100%;
    max-width: 720px;
    max-height: 90vh;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
  }
  .panel-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--sp-4) var(--sp-5);
    border-bottom: 1px solid var(--border);
  }
  .panel-title {
    margin: 0;
    font-size: 16px;
    font-weight: 600;
  }
  .editor-head {
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
    padding: var(--sp-4) var(--sp-5) 0;
  }
  .field-hint {
    font-size: 12px;
    color: var(--text-subtle, var(--text-muted));
  }
  .form-grid {
    padding: var(--sp-5);
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--sp-4);
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .field.checkbox {
    flex-direction: row;
    align-items: center;
    gap: var(--sp-2);
  }
  .field-label {
    font-size: 12px;
    color: var(--text-muted);
  }
  .field input,
  .field select,
  .field textarea {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-2) var(--sp-3);
    font-size: 13px;
    font-family: inherit;
  }
  .field input:focus,
  .field select:focus,
  .field textarea:focus {
    outline: 1px solid var(--accent);
  }
  .forward-row {
    display: grid;
    grid-template-columns: 9rem 1fr 1fr auto;
    gap: var(--sp-2);
    align-items: center;
  }
  .panel-actions {
    display: flex;
    gap: var(--sp-2);
    padding: var(--sp-4) var(--sp-5);
    border-top: 1px solid var(--border);
    align-items: center;
  }
</style>
