<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { confirmDialog } from '../ui/ConfirmDialog.svelte';
  import { discardGuard } from '../ui/discard';
  import Modal from '../ui/Modal.svelte';
  import { errMsg } from '$lib/utils/errors';
  import type { FrpConfig, FrpProtocol, FrpTunnel, FrpTunnelType, Server } from '$lib/api/types';
  import {
    TUNNEL_TYPES,
    TUNNEL_PROTOCOLS,
    WEB_SCHEMES,
    asksWebTarget,
    effectiveScheme,
    type WebScheme,
    PROTOCOL_DEFAULT_PORT,
    emptyTunnelForm,
    tunnelToForm,
    parseTags,
    formToInput,
    validateTunnelForm,
    type TunnelForm,
  } from '$lib/models/frpTunnel';
  import { frpApi } from '$lib/api/frp';
  import { KIND_LABELS, shownName } from '$lib/models/connection';
  import { session } from '$lib/stores/session';
  import { reportError, showStatus } from '$lib/stores/statusBar';
  import { refreshNow } from '$lib/stores/tunnel';
  import { Eye, EyeOff } from '@lucide/svelte';
  import { t } from '$lib/i18n';
  import { isValidPort } from '$lib/models/portInterval';
  import FormField from '../ui/FormField.svelte';
  import Input from '../ui/Input.svelte';

  interface Props {
    editing: FrpTunnel | null;
    server: Pick<Server, 'id' | 'name'>;
    configs: FrpConfig[];
    onClose: () => void;
    onSaved: () => void;
  }
  let { editing, server, configs, onClose, onSaved }: Props = $props();

  // Read once: the caller mounts this dialog on each opening (R-0715).
  // svelte-ignore state_referenced_locally
  const base = editing
    ? tunnelToForm(editing)
    : // Preselect the only config so the common single-config setup is one click.
      emptyTunnelForm(server.id, configs.length === 1 ? configs[0].id : '');
  let form = $state<TunnelForm>(base);
  let tagsInput = $state((base.tags ?? []).join(', '));
  let saving = $state(false);
  // The STCP secret is masked like every other secret field; reveal on demand (3.63).
  let showSecret = $state(false);

  // What the form held on opening: a dismiss by backdrop or Escape with anything else asks
  // first (R-2066). Cancel and × stay a plain close.
  const fields = (): string => JSON.stringify([form, tagsInput]);
  const pristine = fields();
  const discard = discardGuard();

  let isNew = $derived(editing === null);
  let isStcp = $derived(form.tunnelType === 'stcp');

  function onProtocolChange(): void {
    if (form.localPort === null) {
      form = { ...form, localPort: PROTOCOL_DEFAULT_PORT[form.protocol] };
    }
  }

  // The desktop's own frpc takes a saved change now, not at the next 60 s tick. Not
  // awaited: behind a running reconciliation it takes two, and the save stands either way.
  function refreshTunnel(): void {
    void refreshNow().catch(() => {});
  }

  async function onDelete(): Promise<void> {
    const s = $session;
    if (!s || !editing) return;
    const confirmed = await confirmDialog(
      $t('infra.tun.deleteConfirm', {
        name: editing.name,
      }),
      {
        confirmLabel: $t('action.delete'),
      },
    );
    if (!confirmed) return;
    saving = true;
    try {
      await frpApi.removeTunnel(s, editing.id);
      showStatus($t('infra.tun.deleted'));
      refreshTunnel();
      onSaved();
      onClose();
    } catch (err) {
      reportError(errMsg(err));
    } finally {
      saving = false;
    }
  }

  const localPortError = $derived(
    form.localPort !== null && !isValidPort(form.localPort)
      ? $t('infra.validation.portRange')
      : undefined,
  );
  const visitorPortError = $derived(
    isStcp && form.visitorPort !== null && !isValidPort(form.visitorPort)
      ? $t('infra.tun.validation.visitorPortRange')
      : undefined,
  );

  async function onSave(): Promise<void> {
    const s = $session;
    if (!s) return;
    const next: TunnelForm = { ...form, tags: parseTags(tagsInput) };
    if (localPortError || visitorPortError) {
      reportError((localPortError ?? visitorPortError) as string);
      return;
    }
    const result = validateTunnelForm(next);
    if (!result.ok) {
      reportError(result.message ?? $t('infra.validation.failed'));
      return;
    }
    saving = true;
    try {
      const input = formToInput(next, server.name);
      if (next.id) {
        await frpApi.updateTunnel(s, next.id, input);
        showStatus($t('infra.tun.updated'));
      } else {
        await frpApi.createTunnel(s, input);
        showStatus($t('infra.tun.created'));
      }
      refreshTunnel();
      onSaved();
      onClose();
    } catch (err) {
      reportError(errMsg(err));
    } finally {
      saving = false;
    }
  }
</script>

<Modal
  open
  title={isNew ? $t('infra.tun.new') : form.name || $t('infra.tun.edit')}
  width="720px"
  {onClose}
  canDismiss={() => discard.confirm(fields() !== pristine)}
>
  <div class="form-grid">
    <label class="field span2">
      <span class="field-label">{$t('infra.tun.config')}</span>
      <select
        value={form.frpConfigId}
        onchange={(e) =>
          (form = { ...form, frpConfigId: (e.currentTarget as HTMLSelectElement).value })}
      >
        <option value="">{$t('infra.tun.selectConfig')}</option>
        {#each configs as cfg (cfg.id)}
          <option value={cfg.id}>{cfg.name}</option>
        {/each}
      </select>
    </label>

    <!-- The own text of the display name; frpc knows the tunnel by its ID (R-1210). -->
    <label class="field">
      <span class="field-label">{$t('infra.conn.label')}</span>
      <input
        type="text"
        name="name"
        bind:value={form.name}
        placeholder={KIND_LABELS[form.protocol]}
      />
      <span class="field-hint" data-testid="shown-as"
        >{$t('infra.conn.shownAs')}
        {shownName(server.name, form.name, form.protocol, true)}</span
      >
    </label>

    <label class="field">
      <span class="field-label">{$t('infra.tun.type')}</span>
      <select
        value={form.tunnelType}
        onchange={(e) =>
          (form = {
            ...form,
            tunnelType: (e.currentTarget as HTMLSelectElement).value as FrpTunnelType,
          })}
      >
        {#each TUNNEL_TYPES as type (type)}
          <option value={type}>{type.toUpperCase()}</option>
        {/each}
      </select>
    </label>

    <label class="field">
      <span class="field-label">{$t('infra.tun.protocol')}</span>
      <select
        value={form.protocol}
        onchange={(e) => {
          form = {
            ...form,
            protocol: (e.currentTarget as HTMLSelectElement).value as FrpProtocol,
          };
          onProtocolChange();
        }}
      >
        {#each TUNNEL_PROTOCOLS as proto (proto)}
          <option value={proto}>{proto.toUpperCase()}</option>
        {/each}
      </select>
    </label>

    <label class="field">
      <span class="field-label">{$t('infra.tun.localIp')}</span>
      <input type="text" bind:value={form.localIp} />
    </label>

    <FormField label={$t('infra.tun.localPort')} error={localPortError} required>
      <Input
        type="number"
        name="localPort"
        value={String(form.localPort ?? '')}
        oninput={(e) => {
          const v = (e.currentTarget as HTMLInputElement).value;
          form = { ...form, localPort: v === '' ? null : Number(v) };
        }}
      />
    </FormField>

    {#if isStcp}
      <label class="field span2">
        <span class="field-label">{$t('infra.tun.secretKey')}</span>
        <div class="secret-row">
          <input
            type={showSecret ? 'text' : 'password'}
            bind:value={form.secretKey}
            placeholder={editing?.tunnelType === 'stcp'
              ? $t('infra.tun.secretHintEdit')
              : $t('infra.tun.secretHint')}
          />
          <button
            type="button"
            class="reveal-btn"
            onclick={() => (showSecret = !showSecret)}
            aria-label={showSecret ? $t('infra.tun.secretHide') : $t('infra.tun.secretShow')}
          >
            {#if showSecret}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
          </button>
        </div>
      </label>
      <FormField label={$t('infra.tun.visitorPort')} error={visitorPortError}>
        <Input
          type="number"
          value={String(form.visitorPort ?? '')}
          oninput={(e) => {
            const v = (e.currentTarget as HTMLInputElement).value;
            form = { ...form, visitorPort: v === '' ? null : Number(v) };
          }}
        />
      </FormField>
    {:else}
      <label class="field span2">
        <span class="field-label">{$t('infra.tun.customDomains')}</span>
        <input type="text" bind:value={form.customDomains} placeholder="tunnel.example.net" />
      </label>
    {/if}

    <label class="field span2">
      <span class="field-label">{$t('infra.field.tags')}</span>
      <input type="text" bind:value={tagsInput} placeholder={$t('infra.field.tags.placeholder')} />
    </label>

    <label class="field checkbox span2">
      <input type="checkbox" bind:checked={form.autoCreateConnection} />
      <span>{$t('infra.tun.autoConnection')}</span>
    </label>

    {#if asksWebTarget(form)}
      <!-- An HTTPS tunnel's connection is always https://<domain>; only STCP asks. -->
      {#if isStcp}
        <label class="field">
          <span class="field-label">{$t('infra.tun.autoConnScheme')}</span>
          <select
            value={effectiveScheme(form)}
            onchange={(e) =>
              (form = {
                ...form,
                autoConnectionScheme: (e.currentTarget as HTMLSelectElement).value as WebScheme,
              })}
          >
            {#each WEB_SCHEMES as scheme (scheme)}
              <option value={scheme}>{scheme}</option>
            {/each}
          </select>
        </label>
      {/if}
      <label class="field">
        <span class="field-label">{$t('infra.tun.autoConnPath')}</span>
        <input type="text" bind:value={form.autoConnectionPath} placeholder="/" />
      </label>
    {:else if form.autoCreateConnection && form.protocol !== 'web'}
      <label class="field span2">
        <span class="field-label">{$t('infra.tun.autoConnUser')}</span>
        <input type="text" bind:value={form.autoConnectionUsername} />
      </label>
    {/if}
  </div>

  {#snippet footer()}
    {#if !isNew}
      <button class="btn danger" onclick={onDelete} disabled={saving}>
        {$t('action.delete')}
      </button>
    {/if}
    <div style="flex: 1;"></div>
    <button class="btn" onclick={onClose} disabled={saving}>{$t('action.cancel')}</button>
    <button class="btn primary" onclick={onSave} disabled={saving}>{$t('action.save')}</button>
  {/snippet}
</Modal>

<style>
  .form-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--sp-4);
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .field.span2 {
    grid-column: span 2;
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
  /* The global .field rule sets capitals for the old pages; the preview shows the name as typed. */
  .field-hint {
    text-transform: none;
    letter-spacing: normal;
  }
  .field input,
  .field select {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-2) var(--sp-3);
    font-size: 13px;
    font-family: inherit;
  }
  .field input:focus,
  .field select:focus {
    outline: 1px solid var(--accent);
  }
  .secret-row {
    display: flex;
    gap: var(--sp-2);
    align-items: stretch;
  }
  .secret-row input {
    flex: 1;
  }
  .reveal-btn {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-2) var(--sp-3);
    cursor: pointer;
    font-size: 14px;
    line-height: 1;
  }
  .reveal-btn:hover {
    border-color: var(--accent);
  }
  .reveal-btn:focus-visible {
    outline: 1px solid var(--accent);
  }
</style>
