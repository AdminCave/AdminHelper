<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script lang="ts">
  import { toasts, dismissToast, type Toast, type ToastKind } from '$lib/stores/notifications';
  import { t } from '$lib/i18n';

  // The kind is otherwise only the colour of the dot.
  const KIND_LABEL: Record<ToastKind, string> = {
    success: 'toast.kind.success',
    error: 'toast.kind.error',
    info: 'toast.kind.info',
  };

  const errors = $derived($toasts.filter((x) => x.kind === 'error'));
  const others = $derived($toasts.filter((x) => x.kind !== 'error'));
</script>

<!-- The web panel keeps its own stack (a click dismisses); the look follows the desktop
     Toast: raised surface, a dot in the tone of the message. -->
<!-- Errors are announced at once (role="alert" is assertive), the rest when the reader is idle. -->
{#snippet item(toast: Toast)}
  <button class="toast {toast.kind}" type="button" onclick={() => dismissToast(toast.id)}>
    <span class="dot" aria-hidden="true"></span>
    <span class="msg"
      ><span class="sr-only">{`${$t(KIND_LABEL[toast.kind])}: `}</span>{toast.message}</span
    >
  </button>
{/snippet}

<div class="toast-stack">
  <div class="toast-region" role="alert" aria-atomic="false">
    {#each errors as toast (toast.id)}{@render item(toast)}{/each}
  </div>
  <div class="toast-region" aria-live="polite" aria-atomic="false">
    {#each others as toast (toast.id)}{@render item(toast)}{/each}
  </div>
</div>

<style>
  .toast-stack {
    position: fixed;
    right: var(--space-4);
    bottom: var(--space-4);
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: var(--space-2);
    z-index: 9999;
    pointer-events: none;
  }
  /* Own boxes, not display: contents: older engines drop such elements, role included,
     from the accessibility tree, and the announcement hangs on the role. */
  .toast-region {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: var(--space-2);
  }
  .toast {
    --dot: var(--text-muted);
    display: flex;
    align-items: flex-start;
    gap: 12px;
    box-sizing: border-box;
    width: 360px;
    max-width: 90vw;
    padding: 14px 16px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-md);
    background: var(--surface-raised);
    box-shadow: var(--shadow-pop);
    color: var(--text-strong);
    font: inherit;
    font-size: var(--text-base);
    text-align: left;
    pointer-events: auto;
    cursor: pointer;
  }
  .toast.success {
    --dot: var(--success);
  }
  .toast.error {
    --dot: var(--danger);
  }
  .toast.info {
    --dot: var(--accent);
  }
  .dot {
    flex: 0 0 auto;
    width: 8px;
    height: 8px;
    margin-top: 6px;
    border-radius: var(--radius-pill);
    background: var(--dot);
  }
  .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
    white-space: nowrap;
  }
  .msg {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
  }
</style>
