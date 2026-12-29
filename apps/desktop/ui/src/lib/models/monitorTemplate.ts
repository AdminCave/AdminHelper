// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Form model for monitoring templates. Mirrors the monitorCheck/serverConnection
// models (empty/toForm/toInput/validate). A template bundles a list of check
// definitions and alert definitions that get applied to assigned servers; the
// nested defs reuse the same MonitorCheckConfig/AlertChannelConfig shapes the API
// round-trips unchanged. Pure logic so the mapping and validation stay
// unit-testable; the per-check config fields are rendered by CheckConfigFields.

import type {
  MonitoringTemplateFull,
  MonitoringTemplateInput,
  TemplateAlertDef,
  TemplateCheckDef,
} from '$lib/api/types';
import { tNow } from '$lib/i18n';
import { CHECK_DEFAULTS, FAILS_RANGE, OKS_RANGE } from './monitorCheck';
import { numberError, type ValidationResult } from './shared';

export const COOLDOWN_RANGE = { min: 0 };
export const DEFAULT_COOLDOWN = 30;

/** Definitions as the form holds them: a number is null while its field is empty. */
export type CheckDefForm = Omit<TemplateCheckDef, 'consecutive_fails' | 'consecutive_oks'> & {
  consecutive_fails?: number | null;
  consecutive_oks?: number | null;
};
export type AlertDefForm = Omit<TemplateAlertDef, 'cooldown_minutes'> & {
  cooldown_minutes: number | null;
};

export interface TemplateForm {
  name: string;
  description: string;
  checkDefs: CheckDefForm[];
  alertDefs: AlertDefForm[];
}

export function emptyCheckDef(): CheckDefForm {
  return {
    name: '',
    check_type: 'ping',
    config: {},
    interval: CHECK_DEFAULTS.interval,
    severity: CHECK_DEFAULTS.severity,
    consecutive_fails: CHECK_DEFAULTS.fails,
    consecutive_oks: CHECK_DEFAULTS.oks,
  };
}

export function emptyAlertDef(): AlertDefForm {
  return {
    name: '',
    channel: 'webhook',
    channel_config: {},
    match_severity: null,
    cooldown_minutes: DEFAULT_COOLDOWN,
    enabled: true,
  };
}

export function emptyTemplateForm(): TemplateForm {
  return {
    name: '',
    description: '',
    checkDefs: [],
    alertDefs: [],
  };
}

export function templateToForm(tpl: MonitoringTemplateFull): TemplateForm {
  return {
    name: tpl.name,
    description: tpl.description ?? '',
    checkDefs: (tpl.checkDefinitions ?? []).map((d) => ({
      ...d,
      config: { ...d.config },
    })),
    alertDefs: (tpl.alertDefinitions ?? []).map((d) => ({
      ...d,
      channel_config: { ...d.channel_config },
    })),
  };
}

export function formToInput(form: TemplateForm): MonitoringTemplateInput {
  return {
    name: form.name.trim(),
    description: form.description.trim() || null,
    check_definitions: form.checkDefs.map((d) => ({
      ...d,
      name: d.name.trim(),
      config: { ...d.config },
      consecutive_fails: d.consecutive_fails ?? undefined,
      consecutive_oks: d.consecutive_oks ?? undefined,
    })),
    alert_definitions: form.alertDefs.map((d) => ({
      ...d,
      name: d.name.trim(),
      channel_config: { ...d.channel_config },
      cooldown_minutes: d.cooldown_minutes ?? DEFAULT_COOLDOWN,
    })),
  };
}

export function validateTemplateForm(form: TemplateForm): ValidationResult {
  if (!form.name.trim()) return { ok: false, message: tNow('monitoring.tplEdit.nameRequired') };
  // A definition without the key has the default; null is an emptied field.
  for (const d of form.checkDefs) {
    const number =
      numberError(
        d.consecutive_fails === undefined ? CHECK_DEFAULTS.fails : d.consecutive_fails,
        FAILS_RANGE,
      ) ??
      numberError(
        d.consecutive_oks === undefined ? CHECK_DEFAULTS.oks : d.consecutive_oks,
        OKS_RANGE,
      );
    if (number) return { ok: false, message: number };
  }
  for (const d of form.alertDefs) {
    const number = numberError(d.cooldown_minutes, COOLDOWN_RANGE);
    if (number) return { ok: false, message: number };
  }
  return { ok: true };
}
