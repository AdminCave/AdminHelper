<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // What an admin does with the check of an object, in its drawer: run, edit, switch off,
  // take the template's values again, store the credentials a module check misses, delete.
  import Button from '../../ui/Button.svelte';
  import { confirmDialog } from '../../ui/ConfirmDialog.svelte';
  import { credentialRefOf } from '../card/CredentialDialog.svelte';
  import { monitoringApi } from '$lib/api/monitoring';
  import type { MonitorCheck } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import { probeDetails } from '$lib/models/checkDetails';
  import { canRunManually, isPushOnlyCheck } from '$lib/models/monitoring';
  import { reloadObjects } from '$lib/stores/monitorObjects';
  import {
    loadMonitoring,
    openCheckEditor,
    resetCheck,
    runCheck,
    toggleCheck,
  } from '$lib/stores/monitoring';
  import { reportError, showStatus } from '$lib/stores/statusBar';
  import { currentSession } from '$lib/stores/session';
  import { errMsg } from '$lib/utils/errors';

  interface Props {
    check: MonitorCheck;
    /** The server of the page, for a check that names none. */
    serverId: string;
    /** What to say while an exception the switch does not end keeps the check from running;
     *  null when the switch works. */
    stoppedBy?: string | null;
    /** Opens the dialog for the credentials the check reads. */
    onCredential: (ref: string) => void;
    onDeleted: () => void;
  }
  let { check, serverId, stoppedBy = null, onCredential, onDeleted }: Props = $props();

  // The editor's words for the template fields a user can change; overriddenFields names
  // them as the request body does.
  const FIELD_LABELS = new Map<string, string>([
    ['name', 'infra.field.name'],
    ['description', 'monitoring.checkEdit.description'],
    ['check_type', 'monitoring.checkEdit.type'],
    ['config', 'monitoring.check.field.config'],
    ['enabled', 'monitoring.check.field.enabled'],
    ['interval', 'monitoring.checkEdit.interval'],
    ['severity', 'monitoring.checkEdit.severity'],
    ['consecutive_fails', 'monitoring.checkEdit.consecutiveFails'],
    ['consecutive_oks', 'monitoring.checkEdit.consecutiveOks'],
  ]);

  // The service answers 409 to a run of a push-evaluated or disabled check.
  const runnable = $derived(canRunManually(check));
  const runBlocked = $derived(
    isPushOnlyCheck(check.checkType)
      ? $t('monitoring.check.runPushOnly')
      : (stoppedBy ?? $t('monitoring.check.runDisabled')),
  );

  // Only a template check can differ from its template. A field this UI does not know yet
  // shows by its raw name.
  const overridden = $derived(
    (check.templateId ? (check.overriddenFields ?? []) : [])
      .map((field) => {
        const key = FIELD_LABELS.get(field);
        return key ? $t(key) : field;
      })
      .join(', '),
  );

  // The credentials are missing on the machine, or were refused.
  const credentialRef = $derived.by(() => {
    const status = probeDetails(check.state?.details)?.status;
    return status === 'no_credential' || status === 'denied' ? credentialRefOf(check) : null;
  });

  // Locked until the service answered (R-2078): a second click before that would switch the
  // check back.
  let toggling = $state(false);
  async function toggle(): Promise<void> {
    if (toggling) return;
    toggling = true;
    try {
      await toggleCheck(check.id);
      void reloadObjects();
    } finally {
      toggling = false;
    }
  }

  async function reset(): Promise<void> {
    const id = check.id;
    const ok = await confirmDialog($t('monitoring.check.resetConfirm', { fields: overridden }), {
      confirmLabel: $t('monitoring.check.resetToTemplate'),
    });
    if (!ok) return;
    await resetCheck(id);
    void reloadObjects();
  }

  let deleting = $state(false);
  async function remove(): Promise<void> {
    const session = currentSession();
    const id = check.id;
    if (!session) return;
    const ok = await confirmDialog($t('monitoring.checkEdit.deleteConfirm'), {
      confirmLabel: $t('action.delete'),
    });
    if (!ok) return;
    deleting = true;
    try {
      await monitoringApi.removeCheck(session, id);
      showStatus($t('monitoring.checkEdit.deleted'));
      void loadMonitoring();
      void reloadObjects();
      onDeleted();
    } catch (err) {
      reportError(errMsg(err));
    } finally {
      deleting = false;
    }
  }
</script>

{#if overridden}
  <p class="note">{$t('monitoring.check.overriddenHint', { fields: overridden })}</p>
{/if}
{#if stoppedBy}
  <p class="note">{stoppedBy}</p>
{/if}
<div class="check-actions">
  <Button
    size="sm"
    variant="secondary"
    disabled={!runnable}
    title={runnable ? undefined : runBlocked}
    onclick={() => void runCheck(check.id)}>{$t('monitoring.check.runNow')}</Button
  >
  <Button
    size="sm"
    variant="secondary"
    onclick={() => openCheckEditor(check, check.serverId ?? serverId)}>{$t('action.edit')}</Button
  >
  {#if !stoppedBy}
    <Button size="sm" variant="secondary" loading={toggling} onclick={() => void toggle()}
      >{$t(check.enabled ? 'monitoring.check.disable' : 'monitoring.check.enable')}</Button
    >
  {/if}
  {#if overridden}
    <Button size="sm" variant="secondary" onclick={() => void reset()}
      >{$t('monitoring.check.resetToTemplate')}</Button
    >
  {/if}
  {#if credentialRef}
    <Button size="sm" variant="secondary" onclick={() => onCredential(credentialRef)}
      >{$t('monitoring.credential.action')}</Button
    >
  {/if}
  <Button size="sm" variant="danger" loading={deleting} onclick={() => void remove()}
    >{$t('action.delete')}</Button
  >
</div>

<style>
  .check-actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
  .note {
    margin: 0 0 var(--space-2);
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
</style>
