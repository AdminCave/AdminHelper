<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // Heading and document title from one key, so the tab names the page the heading names.
  import { t } from '$lib/i18n';

  interface Props {
    key: string;
  }

  let { key }: Props = $props();

  const text = $derived($t(key));

  $effect(() => {
    document.title = `${text} · AdminHelper`;
  });
</script>

<h1 class="page-title">{text}</h1>
