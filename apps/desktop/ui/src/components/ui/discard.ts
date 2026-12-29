// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { tNow } from '$lib/i18n';
import { confirmDialog } from './ConfirmDialog.svelte';

export interface DiscardGuard {
  /** True when the form may close: unchanged, or the user agreed to drop the changes. */
  confirm(dirty: boolean): Promise<boolean>;
}

// A form dismissed by its backdrop or by Escape loses what was typed, so with changes it asks
// first.
export function discardGuard(): DiscardGuard {
  return {
    async confirm(dirty: boolean): Promise<boolean> {
      if (!dirty) return true;
      return confirmDialog(tNow('form.discard.message'), {
        confirmLabel: tNow('form.discard.confirm'),
      });
    },
  };
}
