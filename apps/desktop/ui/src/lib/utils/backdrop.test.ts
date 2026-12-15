// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect, vi } from 'vitest';
import { backdropDismiss } from './backdrop';

function setup() {
  const backdrop = document.createElement('div');
  const field = document.createElement('input');
  backdrop.appendChild(field);
  document.body.appendChild(backdrop);
  const dismiss = vi.fn();
  const action = backdropDismiss(backdrop, dismiss);
  return { backdrop, field, dismiss, action };
}

const press = (el: Element) => el.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true }));
const click = (el: Element) => el.dispatchEvent(new MouseEvent('click', { bubbles: true }));

describe('backdropDismiss', () => {
  it('dismisses when press and click are both on the backdrop', () => {
    const { backdrop, dismiss } = setup();
    press(backdrop);
    click(backdrop);
    expect(dismiss).toHaveBeenCalledTimes(1);
  });

  it('keeps the dialog when a selection drag starts in a field and ends on the backdrop', () => {
    const { backdrop, field, dismiss } = setup();
    press(field);
    click(backdrop);
    expect(dismiss).not.toHaveBeenCalled();
  });

  it('keeps the dialog for a click inside it, and a later stray click without a press', () => {
    const { backdrop, field, dismiss } = setup();
    press(backdrop);
    click(field);
    click(backdrop);
    expect(dismiss).not.toHaveBeenCalled();
  });

  it('stops listening once destroyed', () => {
    const { backdrop, dismiss, action } = setup();
    action?.destroy?.();
    press(backdrop);
    click(backdrop);
    expect(dismiss).not.toHaveBeenCalled();
  });
});
