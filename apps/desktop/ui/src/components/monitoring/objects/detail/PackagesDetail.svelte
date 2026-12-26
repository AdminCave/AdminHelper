<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // The packages behind a count: those with an open security update, or those that wait for the
  // reboot. The agent names at most 100. Display only: the check rates.
  import type { MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import { systemStateNames } from '$lib/models/checkDetails';
  import { statusLabel } from '$lib/models/monitorObjects';

  interface Props {
    object: MonitorObject;
    /** state.details of the object's check. */
    details: unknown;
  }

  let { object, details }: Props = $props();

  const names = $derived.by(() => {
    const d = systemStateNames(details);
    return (object.kind === 'reboot' ? d?.reboot_packages : d?.security_packages) ?? [];
  });
  /** How many the check counted, where it counts: a reboot says only yes or no. */
  const count = $derived(object.metrics.find((m) => m.key === 'security')?.value);
  const more = $derived(typeof count === 'number' ? count - names.length : 0);
  const none = $derived(
    count === 0 || object.metrics.some((m) => m.key === 'required' && m.value === 'no'),
  );
</script>

{#if none}
  <p class="muted">{$t('monitoring.objects.packages.none')}</p>
{:else if names.length === 0}
  <p class="muted">{statusLabel($t, 'not_collected')}</p>
{:else}
  <ul class="names">
    {#each names as name, i (i)}
      <li>{name}</li>
    {/each}
  </ul>
  {#if more > 0}
    <p class="muted after">{$t('monitoring.objects.packages.more', { count: more })}</p>
  {/if}
{/if}

<style>
  .muted {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-subtle);
  }
  .after {
    margin-top: var(--space-2);
  }
  .names {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-3);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }
</style>
