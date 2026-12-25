<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // Level 1 of an object (ADR 0004 §3): its status, or that an exception hides it.
  import Badge from '../../ui/Badge.svelte';
  import type { MonitorObject } from '$lib/api/types';
  import { t } from '$lib/i18n';
  import { STATUS_ORDER, isHidden, statusLabel, statusRank } from '$lib/models/monitorObjects';

  type Tone = 'neutral' | 'success' | 'warning' | 'danger' | 'info';
  const TONE: Record<string, Tone> = {
    critical: 'danger',
    warning: 'warning',
    info: 'info',
    ok: 'success',
  };

  let { object }: { object: MonitorObject } = $props();

  // A status this client does not know looks like the one it ranks as.
  const tone = $derived(TONE[STATUS_ORDER[statusRank(object.status)]] ?? 'neutral');
</script>

{#if isHidden(object)}
  <Badge>{$t('monitoring.objects.hidden')}</Badge>
{:else}
  <Badge {tone} dot>{statusLabel($t, object.status)}</Badge>
{/if}
