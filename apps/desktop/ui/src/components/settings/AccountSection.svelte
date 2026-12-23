<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { t, tNow } from '$lib/i18n';
  import { changePassword } from '$lib/bridge';
  import { logoutAndReload } from '$lib/stores/settings';
  import { errMsg, IpcError } from '$lib/utils/errors';

  let current = $state('');
  let next = $state('');
  let repeat = $state('');
  let busy = $state(false);
  let msg = $state('');

  async function onSubmit(e: SubmitEvent): Promise<void> {
    e.preventDefault();
    if (next.length < 8) {
      msg = $t('settings.account.tooShort');
      return;
    }
    if (next !== repeat) {
      msg = $t('settings.account.mismatch');
      return;
    }
    busy = true;
    msg = '';
    try {
      await changePassword(current, next);
    } catch (err) {
      msg =
        err instanceof IpcError && err.status === 400
          ? $t('settings.account.wrongCurrent')
          : errMsg(err);
      busy = false;
      return;
    }
    // The server ended every session of the account, this one too: out as through the
    // logout button, and the login screen says why.
    await logoutAndReload(tNow('settings.account.changed'));
  }
</script>

<form class="sm-section" data-section="account" onsubmit={onSubmit}>
  <div class="sm-section-title">{$t('settings.account.title')}</div>
  <span class="field-label">{$t('settings.account.hint')}</span>
  <label class="field-label" for="acc-current">{$t('settings.account.current')}</label>
  <input
    id="acc-current"
    type="password"
    autocomplete="current-password"
    bind:value={current}
    required
  />
  <label class="field-label" for="acc-new">{$t('settings.account.new')}</label>
  <input id="acc-new" type="password" autocomplete="new-password" bind:value={next} required />
  <label class="field-label" for="acc-repeat">{$t('settings.account.repeat')}</label>
  <input id="acc-repeat" type="password" autocomplete="new-password" bind:value={repeat} required />
  <div>
    <button class="btn ghost small" type="submit" data-action="account-submit" disabled={busy}>
      {busy ? $t('settings.account.working') : $t('settings.account.submit')}
    </button>
  </div>
  {#if msg}<span class="sm-account-msg" role="alert">{msg}</span>{/if}
</form>

<style>
  .sm-account-msg {
    font-size: var(--text-xs);
    color: var(--danger);
  }
</style>
