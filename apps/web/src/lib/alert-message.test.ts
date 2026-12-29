import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import {
  alertDiagnostic,
  mostUrgent,
  renderAlertMessage,
  renderAlertTemplate,
  USER_SAFE_PARAMS,
} from './alert-message';
import type { AlertRow } from './api';
import { dictionaries, setI18nLocale, t } from './i18n';

const row = (id: string, severity: AlertRow['severity']): AlertRow =>
  ({ id, severity, rule_key: 'low_stock', params: {}, status: 'active' }) as AlertRow;

const alert = (rule_key: string, params: Record<string, string | null>): AlertRow =>
  ({ id: rule_key, rule_key, severity: 'critical', params, status: 'active' }) as AlertRow;

/** Every way a sentence shows that a token was cut out of it and nobody rewrote it. */
function expectWholeSentence(text: string): void {
  expect(text).not.toContain('{');
  expect(text).not.toContain('}');
  // A label with nothing after it: «أول مشكلة:» / "First problem:".
  expect(text).not.toMatch(/[:،,؛;]\s*$/);
  // An emptied bracket or the gap the token left between two spaces.
  expect(text).not.toMatch(/\(\s*\)/);
  expect(text).not.toContain('  ');
  // Ends on a word, not on punctuation or a separator.
  expect(text).toMatch(/[\p{L}\p{N}]$/u);
  expect(text.trim()).toBe(text);
}

describe('renderAlertMessage', () => {
  it('fills a param the allowlist names, in the shape the catalogue expects', () => {
    const text = renderAlertTemplate('{name}: {quantity} عند حد {reorder_point}', {
      name: 'باراسيتامول 500',
      quantity: '240.000',
      reorder_point: '10',
    });
    expect(text).toBe('باراسيتامول 500: 240 عند حد 10');
  });

  it('reformats an ISO date so it cannot reverse inside an Arabic line', () => {
    const text = renderAlertTemplate('{name}: تنتهي في {expiry_date}', {
      name: 'باراسيتامول',
      expiry_date: '2026-12-31',
    });
    expect(text).toBe('باراسيتامول: تنتهي في 31/12/2026');
  });

  it('withholds the param the old rule interpolated - a backup detail is a path or an exception', () => {
    const text = renderAlertTemplate('فشل النسخ الاحتياطي: {detail}', {
      detail: '/var/backups/pharmaos-2026-12-16.sql: Permission denied',
    });
    expect(text).not.toContain('Permission denied');
    expect(text).not.toContain('/var/backups');
    expect(text).not.toContain('{detail}');
  });

  it('withholds a param name nobody has written yet, which is what a denylist cannot do', () => {
    const text = renderAlertTemplate('{name} ({stack_trace})', {
      name: 'باراسيتامول',
      stack_trace: 'Traceback (most recent call last): File "anchor.py", line 12',
    });
    expect(text).not.toContain('Traceback');
    expect(text).not.toContain('anchor.py');
  });

  it('says a dash, never the word null, when an allowlisted param is missing', () => {
    expect(renderAlertTemplate('{name}', {})).toBe('—');
  });

  it('renders a full timestamp as a date and time, not the raw ISO string', () => {
    for (const field of ['changed_at', 'used_at', 'restored_at']) {
      const text = renderAlertTemplate(`{${field}}`, { [field]: '2024-03-05T09:00:00+00:00' });
      expect(text).not.toContain('2024-03-05T');
      expect(text).not.toContain('+00:00');
      expect(text).toContain('2024');
    }
  });

  it('renders a real row through the catalogue and still hides the detail', () => {
    const text = renderAlertMessage(
      alert('backup_failed', {
        codes: 'backup_job_failed',
        detail: '/var/backups/pharmaos-2026-12-16.sql: Permission denied',
      }),
    );
    expect(text).toContain('النسخ الاحتياطي');
    expect(text).not.toContain('Permission denied');
  });
});

/**
 * The templates that used to end on a label. Rendered with the diagnostic the API
 * actually ships, in both dictionaries: the sentence must stand up on its own and
 * none of the server's words may appear in it.
 */
const WITHHELD = [
  {
    rule: 'audit_chain_broken',
    params: {
      broken_links: '12',
      failed_anchors: '3',
      anchor_log_problems: '1',
      unsealed_rows: '0',
      first_problem: 'the anchor log /tmp/pharmaos-data/audit-anchors.log is missing',
    },
    never: ['/tmp/pharmaos-data', 'anchor log'],
  },
  {
    rule: 'licence_tampered',
    params: { status: 'tamper', diagnostic: 'device_keystore_unavailable' },
    never: ['device_keystore_unavailable', 'tamper'],
  },
  {
    rule: 'backup_failed',
    params: { codes: 'backup_job_failed', detail: '/var/backups/x.sql: Permission denied' },
    never: ['Permission denied', '/var/backups'],
  },
  {
    rule: 'role_permissions_changed',
    params: {
      role_name: 'manager',
      action: 'role.permissions_changed',
      changed_at: '2024-03-05T09:00:00+00:00',
    },
    never: ['role.permissions_changed', '2024-03-05T'],
  },
] as const;

describe('a diagnostic never reaches the sentence', () => {
  for (const locale of ['ar', 'en'] as const) {
    for (const c of WITHHELD) {
      it(`${c.rule} reads as a whole sentence in ${locale}`, () => {
        // The whole renderer, not just the template lookup: a timestamp in the
        // sentence is formatted in the active locale too, so the sentence must be
        // whole in the language the person is reading.
        setI18nLocale(locale);
        try {
          const text = renderAlertTemplate(t(`alerts.msg.${c.rule}`, undefined, locale), c.params);
          for (const secret of c.never) expect(text).not.toContain(secret);
          expectWholeSentence(text);
        } finally {
          setI18nLocale('ar');
        }
      });
    }
  }
});

describe('a token nobody allowlisted', () => {
  it('leaves a whole sentence when it is dropped, not a hole', () => {
    // The renderer's half of the promise: the token goes, and the space that framed
    // it goes with it, so a withheld param cannot leave a double space or a stray
    // separator behind. The template's half is the dictionary guard above - a
    // template that ends on a label cannot be repaired here, which is exactly why
    // one may never name a param this renderer would refuse.
    expect(
      renderAlertTemplate('فشل النسخ الاحتياطي. {detail}', { detail: 'Permission denied' }),
    ).toBe('فشل النسخ الاحتياطي.');
    expect(
      renderAlertTemplate('{name} {detail} {quantity}', {
        name: 'باراسيتامول',
        detail: '/var/backups/x.sql',
        quantity: '3',
      }),
    ).toBe('باراسيتامول 3');
    expect(renderAlertTemplate('{name}{detail}', { name: 'باراسيتامول', detail: 'x' })).toBe(
      'باراسيتامول',
    );
  });
});

describe('alertDiagnostic', () => {
  it('keeps every param the sentence refuses, for whoever supports the pharmacy', () => {
    const text = alertDiagnostic(
      alert('audit_chain_broken', {
        broken_links: '12',
        first_problem: 'the anchor log /tmp/pharmaos-data/audit-anchors.log is missing',
      }),
    );
    expect(text).toContain('first_problem: the anchor log /tmp/pharmaos-data/audit-anchors.log');
  });

  it('keeps the backup detail the sentence now withholds', () => {
    const text = alertDiagnostic(
      alert('backup_failed', { codes: 'backup_job_failed', detail: 'Permission denied' }),
    );
    expect(text).toContain('detail: Permission denied');
  });

  it('returns null when every param is user copy, so the details control stays shut', () => {
    expect(alertDiagnostic(alert('low_stock', { name: 'باراسيتامول', quantity: '3' }))).toBeNull();
    expect(alertDiagnostic(alert('sync_failed', {}))).toBeNull();
  });
});

describe('the other surfaces that render an alert body', () => {
  // A notification is the same message on a second surface. Both used to carry
  // their own copy of the interpolation rule, which is how a backup path stayed
  // printable there after the banner stopped printing it.
  const surfaces = ['app/(app)/notifications/page.tsx', 'components/topbar.tsx'];
  for (const file of surfaces) {
    it(`${file} renders through the shared rule instead of its own copy`, () => {
      const source = readFileSync(new URL(`../${file}`, import.meta.url), 'utf8');
      expect(source).toContain('renderAlertTemplate(');
      // Either marker means a local token loop over params: a param the renderer
      // refuses can then be printed on this surface.
      expect(source).not.toContain('\\{(\\w+)\\}/g');
      expect(source).not.toContain('params[token]');
    });
  }
});

describe('the alert dictionary', () => {
  it('names no param the renderer would refuse to fill', () => {
    const safe = new Set<string>(USER_SAFE_PARAMS);
    const offenders: string[] = [];
    for (const locale of ['ar', 'en'] as const) {
      for (const [key, template] of Object.entries(dictionaries[locale])) {
        if (!key.startsWith('alerts.msg.')) continue;
        for (const match of template.matchAll(/\{(\w+)\}/g)) {
          if (!safe.has(match[1]!)) offenders.push(`${locale} ${key}: {${match[1]}}`);
        }
      }
    }
    expect(offenders).toEqual([]);
  });

  it('never puts a diagnostic on the user-safe list', () => {
    const safe = USER_SAFE_PARAMS as readonly string[];
    for (const name of ['first_problem', 'diagnostic', 'detail', 'error', 'stack']) {
      expect(safe).not.toContain(name);
    }
  });
});

describe('mostUrgent', () => {
  it('puts a critical row ahead of a danger row whatever the order', () => {
    expect(mostUrgent([row('a', 'warning'), row('b', 'danger'), row('c', 'critical')])?.id).toBe(
      'c',
    );
    expect(mostUrgent([row('c', 'critical'), row('b', 'danger')])?.id).toBe('c');
  });

  it('falls back to the first row when none is urgent', () => {
    expect(mostUrgent([row('a', 'warning'), row('b', 'warning')])?.id).toBe('a');
  });

  it('returns null for an empty list rather than inventing a row', () => {
    expect(mostUrgent([])).toBeNull();
  });
});
