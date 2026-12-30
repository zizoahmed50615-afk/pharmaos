'use client';

import * as React from 'react';

import { useAuth } from '@/lib/auth-store';
import { t } from '@/lib/i18n';

/**
 * Page-level permission guard (CLAUDE.md UX pattern, RC-A phase 3). Renders
 * children only when the current role holds ALL the given permissions — pass
 * an array for an ANY-of check (e.g. the three report tiers). UX only: the
 * backend remains authoritative for every request.
 */
export function RequirePermission({
  permission,
  children,
}: {
  permission: string | string[];
  children: React.ReactNode;
}) {
  const list = React.useMemo(
    () => (Array.isArray(permission) ? permission : [permission]),
    [permission],
  );
  const allowed = useAuth((s) => list.some((p) => s.hasPermission(p)));

  if (allowed) return <>{children}</>;

  return (
    /* A REFUSAL THAT NAMES WHAT TO GRANT. «تواصل مع مالك النظام» tells a pharmacist who to ask and
       not what to say, so the request they carry back is «أحتاج صلاحية» and the owner has to guess
       at the screen. The code is the one string both sides already use: the admin screen grants it,
       the API checks it, and this page is the only place it was never written down. */
    <div
      className="mx-auto max-w-md space-y-3 py-16 text-center"
      data-require-permission={list.join(' ')}
    >
      <p className="text-3xl" role="img" aria-label={t('errors.E-AUTH-002')}>
        🔒
      </p>
      <p className="text-lg font-semibold text-ink">{t('errors.E-AUTH-002')}</p>
      <p className="text-sm text-ink-muted">{t('require_permission.hint')}</p>
      <p className="text-sm text-ink-muted">
        {list.length > 1 ? t('require_permission.required_any') : t('require_permission.required')}{' '}
        {/* ONE CODE PER SPAN, AND NO SEPARATOR TO STRAND. Joined into a single string, two codes
            wrapped at 390 and left «·» hanging at the end of the first line. */}
        <span className="inline-flex flex-wrap justify-center gap-x-2 align-middle">
          {list.map((code) => (
            <span key={code} dir="ltr" className="font-mono text-ink">
              {code}
            </span>
          ))}
        </span>
      </p>
    </div>
  );
}
