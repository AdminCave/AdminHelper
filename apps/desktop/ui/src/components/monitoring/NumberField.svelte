<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<!-- A whole number that may be empty while the user types; saving asks for it. -->
<script lang="ts">
  import { numberError, type NumberRange } from '$lib/models/shared';
  import DialogField from './DialogField.svelte';

  interface Props {
    label: string;
    value: number | null;
    range: NumberRange;
  }
  let { label, value = $bindable(), range }: Props = $props();
</script>

<DialogField {label} error={numberError(value, range)}>
  {#snippet children(aria)}
    <input
      type="number"
      min={range.min}
      max={range.max}
      value={value ?? ''}
      oninput={(e) => {
        const raw = e.currentTarget.value;
        value = raw === '' ? null : Number(raw);
      }}
      {...aria}
    />
  {/snippet}
</DialogField>
