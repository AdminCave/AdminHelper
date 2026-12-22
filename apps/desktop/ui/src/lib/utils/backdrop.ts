// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import type { Action } from 'svelte/action';

// A click on a dialog's backdrop dismisses it — but only when the press began on
// the backdrop too. A text selection dragged out of a field ends with a click
// whose target is the backdrop, and that must not throw away the form.
export const backdropDismiss: Action<HTMLElement, () => void> = (node, param) => {
  let dismiss = param;
  let downOnBackdrop = false;
  const onDown = (e: Event) => {
    downOnBackdrop = e.target === node;
  };
  const onClick = (e: Event) => {
    const fromBackdrop = downOnBackdrop && e.target === node;
    downOnBackdrop = false;
    if (fromBackdrop) dismiss?.();
  };
  node.addEventListener('pointerdown', onDown);
  node.addEventListener('click', onClick);
  return {
    update(next) {
      dismiss = next;
    },
    destroy() {
      node.removeEventListener('pointerdown', onDown);
      node.removeEventListener('click', onClick);
    },
  };
};
