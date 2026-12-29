<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<!-- The fields a check and a template's check definition share. -->
<script lang="ts">
  import type { Snippet } from 'svelte';
  import type {
    MonitorCheck,
    MonitorCheckConfig,
    MonitorCheckType,
    MonitorInterval,
    MonitorSeverity,
  } from '$lib/api/types';
  import {
    CENTRAL_SENSORS,
    FAILS_RANGE,
    OKS_RANGE,
    SEVERITIES,
    centralConfigFor,
    failsAfterTypeChange,
    intervalsFor,
  } from '$lib/models/monitorCheck';
  import { t } from '$lib/i18n';
  import CheckConfigFields from './CheckConfigFields.svelte';
  import DialogField from './DialogField.svelte';
  import NumberField from './NumberField.svelte';

  interface Props {
    // CHECK_TYPES, or with `central` for a check of a server.
    types: MonitorCheckType[];
    name: string;
    checkType: MonitorCheckType;
    interval: MonitorInterval;
    severity: MonitorSeverity;
    fails: number | null;
    oks: number | null;
    config: MonitorCheckConfig;
    nameError?: string;
    hostError?: string;
    serverChecks?: MonitorCheck[];
    // Between the shared fields and those of the type.
    children?: Snippet;
  }
  let {
    types,
    name = $bindable(),
    checkType = $bindable(),
    interval = $bindable(),
    severity = $bindable(),
    fails = $bindable(),
    oks = $bindable(),
    config = $bindable(),
    nameError,
    hostError,
    serverChecks,
    children,
  }: Props = $props();

  // Fails in a row from before system_state was picked; leaving the type with its
  // suggested 1 gives it back (failsAfterTypeChange).
  let failsBefore: number | null | undefined;

  function pickType(next: MonitorCheckType): void {
    if (next === 'system_state') failsBefore = fails;
    fails = failsAfterTypeChange(checkType, next, fails, failsBefore);
    checkType = next;
    if (next === 'central') {
      config = centralConfigFor('tls', {});
      interval = CENTRAL_SENSORS.tls.defaultInterval;
    } else {
      config = {};
    }
  }
</script>

<DialogField label={$t('infra.field.name')} error={nameError}>
  {#snippet children(aria)}
    <input type="text" data-field="check-name" bind:value={name} required {...aria} />
  {/snippet}
</DialogField>

<DialogField label={$t('monitoring.checkEdit.type')}>
  <select
    data-field="check-type"
    value={checkType}
    onchange={(e) => pickType(e.currentTarget.value as MonitorCheckType)}
  >
    {#each types as ct (ct)}
      <option value={ct}>{ct}</option>
    {/each}
  </select>
</DialogField>

<DialogField label={$t('monitoring.checkEdit.interval')}>
  <select value={interval} onchange={(e) => (interval = e.currentTarget.value as MonitorInterval)}>
    {#each intervalsFor(checkType, config) as iv (iv)}
      <option value={iv}>{iv}</option>
    {/each}
  </select>
</DialogField>

<DialogField label={$t('monitoring.checkEdit.severity')}>
  <select value={severity} onchange={(e) => (severity = e.currentTarget.value as MonitorSeverity)}>
    {#each SEVERITIES as sv (sv)}
      <option value={sv}>{sv}</option>
    {/each}
  </select>
</DialogField>

<NumberField
  label={$t('monitoring.checkEdit.consecutiveFails')}
  range={FAILS_RANGE}
  bind:value={fails}
/>
<NumberField label={$t('monitoring.checkEdit.consecutiveOks')} range={OKS_RANGE} bind:value={oks} />

{@render children?.()}

<CheckConfigFields
  {checkType}
  {config}
  {serverChecks}
  {hostError}
  onSensorChange={(sensor) => (interval = CENTRAL_SENSORS[sensor].defaultInterval)}
/>
