<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  // Stands in for ExpandChart (uPlot needs a canvas) and says for which check it was mounted.
  import type { MonitorCheck } from '$lib/api/types';

  let { check }: { check: MonitorCheck } = $props();
</script>

<p data-stub="chart">{check.id}</p>
