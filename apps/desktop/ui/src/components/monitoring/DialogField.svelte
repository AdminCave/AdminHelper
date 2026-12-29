<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<!--
A labelled field of a monitoring dialog with its error below. These dialogs use native controls;
`ui/FormField` ties its error only to the controls under `ui/`, which read its context.
-->
<script lang="ts">
  import type { Snippet } from 'svelte';

  type Aria = { 'aria-invalid'?: true; 'aria-describedby'?: string };
  interface Props {
    label: string;
    error?: string;
    wide?: boolean;
    // Spread the argument on the control: it ties the error to it.
    children: Snippet<[Aria]>;
  }
  let { label, error, wide = false, children }: Props = $props();

  const uid = $props.id();
  const errorId = `${uid}-error`;
  const aria = $derived<Aria>(error ? { 'aria-invalid': true, 'aria-describedby': errorId } : {});
</script>

<div class="wrap" class:wide>
  <label class="field">
    <span class="field-label">{label}</span>
    {@render children(aria)}
  </label>
  {#if error}<span class="error" id={errorId}>{error}</span>{/if}
</div>

<style>
  .wrap {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1, 4px);
    min-width: 0;
  }
  .wide {
    grid-column: span 2;
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .field-label {
    font-size: 12px;
    color: var(--text-muted);
  }
  .field :global(input),
  .field :global(select) {
    background: var(--bg-input, var(--bg-panel));
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text);
    padding: var(--sp-2) var(--sp-3);
    font-size: 13px;
    font-family: inherit;
  }
  .field :global(input:focus),
  .field :global(select:focus) {
    outline: 1px solid var(--accent);
  }
  .field :global([aria-invalid='true']) {
    border-color: var(--danger-border);
  }
  .error {
    color: var(--danger);
    font-size: 12px;
  }
</style>
