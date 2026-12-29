<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { editorState } from '$lib/stores/editor';
  import ConnectionEditorForm from './ConnectionEditorForm.svelte';
</script>

<!-- The app keeps this mounted (AppShell.svelte); the form mounts on each opening and takes the
     connection once, so nothing resets what is being typed (R-0715). -->
{#if $editorState.open}
  {#key $editorState}
    <ConnectionEditorForm target={$editorState.target} />
  {/key}
{/if}
