<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

<script module lang="ts">
  // Refcount of open modals sharing the global body-overflow lock: a
  // per-instance teardown alone would let Modal A's close clear overflow while
  // a stacked Modal B is still open. Only the last close restores scrolling.
  // (Ported from the web panel's Modal, 4.76.)
  let openModalCount = 0;
  // Stack of open modal instances: Escape must only close the TOP modal.
  // Document keydown listeners fire in registration order (bottom modal
  // first) — without this check, Escape under a stacked ConfirmDialog would
  // close the editor modal underneath and leave the dialog orphaned.
  const modalStack: symbol[] = [];
  // Where each panel's focus goes back to, nearest first. A dialog that replaces another one
  // takes focus from a field that is gone by the time it closes, so it inherits that list.
  const origins = new WeakMap<Element, Element[]>();

  const FOCUSABLE =
    'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), ' +
    'select:not([disabled]), textarea:not([disabled]), [tabindex]';
  // What Tab reaches: not the resting options of a radio group or tab list (tabindex -1), nor
  // what lies in a hidden pane.
  function reachable(root: HTMLElement): HTMLElement[] {
    return [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(
      (el) => el.getAttribute('tabindex') !== '-1' && !el.closest('[hidden]'),
    );
  }
</script>

<script lang="ts">
  import { backdropDismiss } from '$lib/utils/backdrop';
  import { accelerateScroll, PANEL_FACTOR } from '$lib/utils/scrollAcceleration';
  import { type Snippet } from 'svelte';
  import { t } from '$lib/i18n';

  interface Props {
    open: boolean;
    title?: string;
    description?: string;
    width?: string;
    /** One layer up: a dialog that opens over another dialog (settings, password). */
    top?: boolean;
    /** A class on the panel, for the styles and selectors of one dialog. */
    panelClass?: string;
    onClose?: () => void;
    /** Asked before the backdrop or Escape closes: a form with changes asks first (R-2066). */
    canDismiss?: () => Promise<boolean>;
    children: Snippet;
    footer?: Snippet;
  }

  let {
    open,
    title = '',
    description,
    width = '520px',
    top = false,
    panelClass = '',
    onClose,
    canDismiss,
    children,
    footer,
  }: Props = $props();

  const instance = Symbol();
  const uid = $props.id();
  let panel: HTMLElement | undefined = $state();
  let returnTo: Element[] = [];
  let openedOver: Element | null | undefined;

  function focusables(): HTMLElement[] {
    return panel ? reachable(panel) : [];
  }

  // Tab and Shift+Tab stay inside the top-most dialog; the page behind it is inert.
  function trapTab(e: KeyboardEvent) {
    if (!panel) return;
    const all = focusables();
    if (all.length === 0) {
      e.preventDefault();
      panel.focus();
      return;
    }
    const first = all[0];
    const last = all[all.length - 1];
    const at = document.activeElement;
    const inside = at instanceof Node && panel.contains(at);
    if (e.shiftKey && (!inside || at === first || at === panel)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && (!inside || at === last)) {
      e.preventDefault();
      first.focus();
    }
  }

  function close() {
    onClose?.();
  }

  // The × stays a plain close, like a form's Cancel; backdrop and Escape may lose typed input.
  let asking = false;
  async function dismiss(): Promise<void> {
    if (asking) return;
    asking = true;
    try {
      if (!canDismiss || (await canDismiss())) close();
    } finally {
      asking = false;
    }
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Tab' && open) {
      if (modalStack[modalStack.length - 1] === instance) trapTab(e);
      return;
    }
    if (e.key === 'Escape' && open) {
      // Only the top-most open modal reacts (see modalStack above).
      if (modalStack[modalStack.length - 1] !== instance) return;
      // stopImmediatePropagation, not stopPropagation: each mounted modal adds
      // its own document keydown listener, so one Escape must not close two
      // stacked modals at once (web 2.136).
      e.stopImmediatePropagation();
      void dismiss();
    }
  }

  // Escape listener only while open — a closed modal must not keep a document
  // listener around (web 4.144).
  $effect(() => {
    if (!open) return;
    modalStack.push(instance);
    document.addEventListener('keydown', onKeydown);
    return () => {
      document.removeEventListener('keydown', onKeydown);
      const i = modalStack.indexOf(instance);
      if (i >= 0) modalStack.splice(i, 1);
    };
  });

  // Remember who had focus before the dialog took it; runs before the panel mounts.
  $effect.pre(() => {
    if (!open) return;
    const at = document.activeElement;
    const over = at?.closest('.modal-panel');
    returnTo = at ? [at, ...((over && origins.get(over)) || [])] : [];
    openedOver = over;
  });

  // Initial focus: the first field of the body, else its first control, then footer, then the header close
  // button, else the panel. A control the content focused itself keeps its focus.
  // On close focus goes back where it came from.
  $effect(() => {
    if (!open || !panel) return;
    const el = panel;
    if (!el.contains(document.activeElement)) {
      const pick = (sel: string) => {
        const part = el.querySelector<HTMLElement>(sel);
        const all = part ? reachable(part) : [];
        return all.find((c) => c.matches('input, select, textarea')) ?? all[0];
      };
      (pick('.modal-body') ?? pick('.modal-footer') ?? focusables()[0] ?? el).focus();
    }
    const back = returnTo;
    origins.set(el, back);
    const under = openedOver;
    return () => {
      // While the dialog this one opened over is still there, never back to the page behind it.
      const to = back.find(
        (c) => c.isConnected && (!under?.isConnected || c.closest('.modal-panel')),
      );
      if (to instanceof HTMLElement) to.focus();
    };
  });

  $effect(() => {
    if (!open) return;
    // Body-scroll lock while open; teardown runs on close AND destroy-while-
    // open. Refcounted for stacked modals (see module script).
    openModalCount += 1;
    document.body.style.overflow = 'hidden';
    return () => {
      openModalCount -= 1;
      if (openModalCount === 0) {
        document.body.style.overflow = '';
      }
    };
  });
</script>

{#if open}
  <div
    class="modal-backdrop"
    class:top
    use:backdropDismiss={() => void dismiss()}
    role="presentation"
  >
    <div
      bind:this={panel}
      use:accelerateScroll={PANEL_FACTOR}
      class="modal-panel {panelClass}"
      role="dialog"
      aria-modal="true"
      aria-labelledby={title ? `${uid}-title` : undefined}
      aria-describedby={description ? `${uid}-desc` : undefined}
      tabindex="-1"
      style:max-width={width}
    >
      {#if title}
        <div class="modal-header">
          <h3 class="modal-title" id="{uid}-title">{title}</h3>
          <button class="btn ghost small" onclick={close} aria-label={$t('editor.close')}
            >&times;</button
          >
        </div>
      {/if}
      <div class="modal-body">
        {#if description}<p class="modal-desc" id="{uid}-desc">{description}</p>{/if}
        {@render children()}
      </div>
      {#if footer}
        <div class="modal-footer">
          {@render footer()}
        </div>
      {/if}
    </div>
  </div>
{/if}

<style>
  /* DS dialog (AdminCave/DesignSystem components/feedback/Dialog): blurred scrim,
     raised panel with --radius-2xl, fade in and rise by 8px. */
  .modal-backdrop {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.6);
    backdrop-filter: blur(6px);
    animation: modal-fade var(--dur-base) var(--ease-out);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: var(--z-dialog);
    padding: var(--sp-4);
  }
  .modal-backdrop.top {
    z-index: var(--z-dialog-top);
  }
  .modal-panel {
    background: var(--surface-raised);
    border: 1px solid var(--border);
    border-radius: var(--radius-2xl);
    box-shadow: var(--shadow-lg);
    animation: modal-rise var(--dur-base) var(--ease-out);
    width: 100%;
    max-height: 90vh;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
  }
  .modal-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--sp-4) var(--sp-5);
    border-bottom: 1px solid var(--border);
  }
  .modal-title {
    margin: 0;
    font-size: 16px;
    font-weight: 600;
  }
  .modal-panel:focus {
    outline: none;
  }
  .modal-desc {
    margin: 0;
    color: var(--text-muted);
    font-size: var(--text-sm);
  }
  @keyframes modal-fade {
    from {
      opacity: 0;
    }
  }
  @keyframes modal-rise {
    from {
      opacity: 0;
      transform: translateY(8px) scale(0.98);
    }
  }
  .modal-body {
    padding: var(--sp-5);
    display: flex;
    flex-direction: column;
    gap: var(--sp-5);
  }
  .modal-footer {
    display: flex;
    gap: var(--sp-2);
    padding: var(--sp-4) var(--sp-5);
    border-top: 1px solid var(--border);
    align-items: center;
    justify-content: flex-end;
  }
</style>
