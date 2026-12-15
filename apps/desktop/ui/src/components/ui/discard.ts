// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { tNow } from '$lib/i18n';
import { confirmDialog } from './ConfirmDialog.svelte';

export interface DiscardGuard {
  /** A question is open: the form's own Escape must wait for the answer. */
  readonly busy: boolean;
  /** True when the form may close: unchanged, or the user agreed to drop the changes. */
  confirm(dirty: boolean): Promise<boolean>;
}

// A form dismissed by its backdrop or by Escape loses what was typed, so with changes it asks
// first. The question sits in App's layer while the focus stays in the form: its Escape reaches
// the form's handler before the dialog's own and would close the form under the question.
export function discardGuard(): DiscardGuard {
  let open = 0;
  return {
    get busy() {
      return open > 0;
    },
    async confirm(dirty: boolean): Promise<boolean> {
      if (!dirty) return true;
      open += 1;
      try {
        return await confirmDialog(tNow('form.discard.message'), {
          confirmLabel: tNow('form.discard.confirm'),
        });
      } finally {
        open -= 1;
      }
    },
  };
}
