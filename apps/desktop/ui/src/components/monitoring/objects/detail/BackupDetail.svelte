<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // What Proxmox says of the backups of a guest (R-1536): when the newest one ran, how large it is
  // and where it lies, its verification, the jobs that cover the guest and the last failed run.
  import MetaList from '../../../ui/MetaList.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import { guestOf, type BackupGuest } from '$lib/models/checkDetails';
  import { formatCheckTime } from '$lib/models/monitoring';
  import { statusLabel } from '$lib/models/monitorObjects';
  import {
    backupErrorText,
    backupJobText,
    backupVerifyText,
    bytesText,
    epochAgeText,
  } from '$lib/models/monitoringText';

  interface Props {
    object: MonitorObject;
    /** state.details of the object's check. */
    details: unknown;
  }

  let { object, details }: Props = $props();

  const guest = $derived(guestOf(object, details));
  const error = $derived(guest ? backupErrorText($t, guest) : null);
  const unknown = $derived(statusLabel($t, 'not_collected'));

  function last(ts: number): string {
    const age = epochAgeText($t, ts);
    // No age: a number no date can hold.
    return age === null
      ? unknown
      : `${formatCheckTime(new Date(ts * 1000).toISOString())} (${age})`;
  }

  function jobs(g: BackupGuest): string {
    if (g.backupJobs === undefined) return unknown;
    if (g.backupJobs.length === 0) return $t('monitoring.proxmox.noJob');
    return g.backupJobs.map(backupJobText).join(' · ');
  }

  function rowsOf(g: BackupGuest): { key: string; value: string; mono: false }[] {
    const rows: [string, string][] = [];
    const ts = g.lastBackupTs;
    if (ts === null) {
      rows.push([$t('monitoring.backups.col.last'), $t('monitoring.backups.never')]);
    } else {
      rows.push(
        [$t('monitoring.backups.col.last'), ts === undefined ? unknown : last(ts)],
        [
          $t('monitoring.backups.size'),
          g.backupSize === undefined ? unknown : bytesText(g.backupSize),
        ],
        [$t('monitoring.backups.col.storage'), g.backupStorage ?? unknown],
        [
          $t('monitoring.backups.col.verify'),
          g.backupVerify === undefined ? unknown : backupVerifyText($t, g.backupVerify),
        ],
      );
    }
    rows.push([$t('monitoring.proxmox.jobs'), jobs(g)]);
    return rows.map(([key, value]) => ({ key, value, mono: false }));
  }
</script>

{#if !guest}
  <p class="muted">{unknown}</p>
{:else}
  <MetaList rows={rowsOf(guest)} />
  {#if error}<p class="error">{error}</p>{/if}
{/if}

<style>
  .muted,
  .error {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-subtle);
  }
  .error {
    margin-top: var(--space-3);
    color: var(--text);
    overflow-wrap: anywhere;
  }
</style>
