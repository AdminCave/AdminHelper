<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<!--
  From the monitoring page of a server to one of its connections (R-1544). A split button: the
  main part starts the connection used last, the arrow lists all of them. With several and none
  used yet, the main part opens the list too rather than guess. The start is the one of the
  connections page (initiateConnect: tunnel, password, embedded or external).
-->
<script lang="ts">
  import { Cable, ChevronDown, Globe, Link, Monitor, Plus, SquareTerminal } from '@lucide/svelte';
  import type { Server } from '$lib/api/types';
  import type { Connection } from '$lib/bridge/types';
  import { t } from '$lib/i18n';
  import { toCardMeta } from '$lib/models/connection';
  import { sortConnections } from '$lib/models/connectionList';
  import { initiateConnect } from '$lib/stores/connectFlow';
  import { connectionsStore, refreshFromServer } from '$lib/stores/connections';
  import { currentSession } from '$lib/stores/session';
  import { tunnelMappings } from '$lib/stores/tunnel';
  import ServerConnectionModal from '../../infra/ServerConnectionModal.svelte';
  import Button from '../../ui/Button.svelte';
  import Menu, { type MenuItem } from '../../ui/Menu.svelte';

  interface Props {
    server: Pick<Server, 'id' | 'name' | 'hostname'>;
  }

  let { server }: Props = $props();

  const admin = currentSession()?.isAdmin ?? false;
  const ICONS = { ssh: SquareTerminal, rdp: Monitor, web: Globe };

  // Used last first, the never used ones behind by name.
  const own = $derived(
    sortConnections(
      $connectionsStore.items.filter((c) => c.serverId === server.id),
      'lastUsed',
      'desc',
    ),
  );
  const main = $derived(own.length === 1 || own[0]?.lastUsed ? own[0] : null);
  const tunnels = $derived(
    new Map($tunnelMappings.filter((m) => m.enabled).map((m) => [m.connectionId, m.name])),
  );

  // An automatic web connection has no address until its tunnel gives it one: its tunnel says
  // where it leads.
  function target(c: Connection): string {
    const meta = toCardMeta(c);
    return meta === '-' ? (tunnels.get(c.id) ?? meta) : meta;
  }

  const items = $derived<MenuItem[]>(
    own.map((c) => ({
      label: c.name || $t('list.noName'),
      icon: tunnels.has(c.id) ? Cable : ICONS[c.kind],
      shortcut: target(c),
      onClick: () => void initiateConnect(c),
    })),
  );

  let creating = $state(false);
  // An empty list is an answer only once it has been read.
  const none = $derived(own.length === 0 && !$connectionsStore.loading && !$connectionsStore.error);
</script>

{#if own.length > 0}
  <div class="connect">
    {#if main}
      <!-- Outside the menu: a click on it closes the list the arrow opened. -->
      <Button
        variant="primary"
        size="sm"
        class="connect-main"
        iconLeft={Link}
        data-action="connect"
        title={`${main.name} · ${target(main)}`}
        onclick={() => void initiateConnect(main)}>{$t('action.connect')}</Button
      >
    {/if}
    <Menu {items} align="end" width={340}>
      {#snippet trigger(p)}
        {#if !main}
          <Button
            {...p}
            variant="primary"
            size="sm"
            class="connect-main"
            iconLeft={Link}
            data-action="connect">{$t('action.connect')}</Button
          >
        {/if}
        <Button
          {...p}
          variant="primary"
          size="sm"
          class="connect-more"
          iconLeft={ChevronDown}
          data-action="connect-choose"
          aria-label={$t('monitoring.objects.connect.choose')}
        />
      {/snippet}
    </Menu>
  </div>
{:else if none && admin}
  <Button
    variant="ghost"
    size="sm"
    iconLeft={Plus}
    data-action="connect-new"
    onclick={() => (creating = true)}>{$t('monitoring.objects.connect.create')}</Button
  >
{/if}

{#if admin}
  <ServerConnectionModal
    open={creating}
    target={null}
    {server}
    onClose={() => (creating = false)}
    onSaved={() => void refreshFromServer()}
  />
{/if}

<style>
  .connect {
    display: inline-flex;
  }
  .connect :global(.connect-main) {
    border-top-right-radius: 0;
    border-bottom-right-radius: 0;
  }
  .connect :global(.connect-more) {
    padding: 0 8px 0 6px;
    border-top-left-radius: 0;
    border-bottom-left-radius: 0;
    border-left: 1px solid color-mix(in srgb, var(--fill-solid-text) 25%, transparent);
  }
  /* A long host name wraps inside the menu instead of leaving it. */
  .connect :global(.menu .label),
  .connect :global(.menu .shortcut) {
    min-width: 0;
    overflow-wrap: anywhere;
  }
</style>
