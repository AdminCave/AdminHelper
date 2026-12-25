<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The exception of one object, one click from its row (R-1538): an admin adds one or ends the
  // one that holds. What a setting of the check or its template keeps out is no exception and
  // has nothing to end: the button names the setting and leads to where it is changed.
  import { confirmDialog } from '../../ui/ConfirmDialog.svelte';
  import Button from '../../ui/Button.svelte';
  import ExceptionDialog from '../ExceptionDialog.svelte';
  import { monitoringApi } from '$lib/api/monitoring';
  import type { MonitorCheck, MonitorObject, MonitorObjectException } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import { scopeText } from '$lib/models/monitorExceptions';
  import { reloadObjects } from '$lib/stores/monitorObjects';
  import { monitoring, openCheckEditor, setTab } from '$lib/stores/monitoring';
  import { currentSession } from '$lib/stores/session';
  import { reportError, showStatus } from '$lib/stores/statusBar';
  import { errMsg, isSessionExpired } from '$lib/utils/errors';

  interface Props {
    object: MonitorObject;
  }

  let { object }: Props = $props();

  // The session is the user's: the app makes a new page when it changes.
  const admin = currentSession()?.isAdmin ?? false;

  let dialogOpen = $state(false);
  let ending = $state(false);

  const check = $derived($monitoring.checks.find((c) => c.id === object.checkId));
  /** The config of a template check is the template's until the check overrides it. */
  const fromTemplate = $derived(
    !!check?.templateId && !(check.overriddenFields ?? []).includes('config'),
  );

  async function end(exception: MonitorObjectException): Promise<void> {
    const session = currentSession();
    if (!session || ending || exception.id === null) return;
    // From one row an exception can end that holds many objects: the question says so.
    const question =
      exception.scopeKind === null || exception.scopeKind === 'object'
        ? $t('monitoring.exceptions.endConfirm')
        : $t('monitoring.exceptions.endConfirmWide', {
            scope: scopeText($t, exception.scopeKind),
            name: object.name,
          });
    if (!(await confirmDialog(question, { confirmLabel: $t('monitoring.exceptions.end') }))) return;
    ending = true;
    try {
      await monitoringApi.endException(session, exception.id);
      showStatus($t('monitoring.exceptions.saved.ended'));
      void reloadObjects();
    } catch (err) {
      if (!isSessionExpired(err)) reportError(errMsg(err));
    } finally {
      ending = false;
    }
  }

  function openSetting(of: MonitorCheck): void {
    if (fromTemplate) setTab('templates');
    else openCheckEditor(of, of.serverId ?? '');
  }
</script>

{#if admin}
  <!-- A click here, also one in the dialog, is none on the row around it. -->
  <span class="exception-button" role="presentation" onclick={(e) => e.stopPropagation()}>
    {#if object.exception === null}
      <Button
        size="sm"
        variant="ghost"
        aria-label={$t('monitoring.exceptions.addFor', { name: object.name })}
        onclick={() => (dialogOpen = true)}
      >
        {$t('monitoring.exceptions.add')}
      </Button>
    {:else if object.exception.source === 'exception'}
      {@const exception = object.exception}
      <Button
        size="sm"
        variant="ghost"
        loading={ending}
        aria-label={$t('monitoring.exceptions.endFor', { name: object.name })}
        onclick={() => void end(exception)}
      >
        {$t('monitoring.exceptions.end')}
      </Button>
    {:else if check}
      {@const hint = {
        setting: object.exception.setting ?? '',
        check: check.name,
        name: object.name,
      }}
      {@const of = check}
      <Button
        size="sm"
        variant="ghost"
        title={fromTemplate
          ? $t('monitoring.exceptions.toTemplateHint', hint)
          : $t('monitoring.exceptions.toCheckHint', hint)}
        onclick={() => openSetting(of)}
      >
        {fromTemplate
          ? $t('monitoring.exceptions.toTemplate')
          : $t('monitoring.exceptions.toCheck')}
      </Button>
    {/if}
    {#if dialogOpen}
      <ExceptionDialog anchor={object} onClose={() => (dialogOpen = false)} />
    {/if}
  </span>
{/if}

<style>
  .exception-button {
    display: inline-flex;
  }
</style>
