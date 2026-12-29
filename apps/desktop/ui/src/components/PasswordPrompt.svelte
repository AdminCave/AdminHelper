<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { passwordPromptState } from '$lib/stores/passwordPrompt';
  import PasswordPromptForm from './PasswordPromptForm.svelte';
</script>

<!-- The app keeps this mounted (AppShell.svelte); the form mounts for each request, so no
     password of an earlier one is left in it (R-0715). -->
{#if $passwordPromptState.open}
  {#key $passwordPromptState}
    <PasswordPromptForm
      connection={$passwordPromptState.connection}
      allowRemember={$passwordPromptState.allowRemember}
    />
  {/key}
{/if}
