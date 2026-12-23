'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  EmptyState,
  PageHeader,
  SearchField,
  Spinner,
} from '@pharmaos/ui';
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import { useState } from 'react';

import { searchUsers, type ManagedUser } from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { formatLoadErrorMessage, t } from '@/lib/i18n';

/**
 * شؤون العاملين — the people, not the accounts.
 *
 * /users is where an account is created, switched off or deleted. This is the other question a
 * manager asks: who works here, what do they do, and what is happening with them. It occupies the
 * navigation slot the shell has carried empty since the menu was built
 * (`nav-groups.ts`: the `hr` group with no items and `soon: true`).
 *
 * A CARD PER PERSON, NOT A TABLE. The list's job is to get you into one person's page, and a card
 * carries the three facts that decide which person you want - name, role, and whether they are
 * working - at every width without a second layout.
 */
export default function StaffPage() {
  const [q, setQ] = useState('');
  const peopleQuery = useQuery({
    queryKey: ['staff-list', q],
    queryFn: () =>
      searchUsers({ q: q.trim() || undefined, limit: 100, sort: 'full_name', direction: 'asc' }),
    placeholderData: (previous) => previous,
  });
  const rows = peopleQuery.data?.data ?? [];
  const total = peopleQuery.data?.meta?.total ?? 0;

  return (
    <div className="mx-auto max-w-content space-y-6">
      <PageHeader
        title={t('staff.title')}
        description={t('staff.subtitle')}
        meta={
          <span className="text-sm text-ink-muted" data-staff-count>
            {total}
          </span>
        }
      />

      <SearchField
        mode="submit"
        value={q}
        onChange={setQ}
        placeholder={t('staff.search')}
        label={t('staff.search')}
      />

      {peopleQuery.isLoading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : peopleQuery.isError ? (
        <div className="space-y-3 py-8 text-center">
          <p role="alert" className="text-sm font-medium text-danger">
            {formatLoadErrorMessage(peopleQuery.error, t('staff.title'), t('common.load_failed'))}
          </p>
          <Button variant="outline" size="sm" onClick={() => void peopleQuery.refetch()}>
            {t('common.retry')}
          </Button>
        </div>
      ) : rows.length === 0 ? (
        // TWO EMPTIES, AND THEY ARE NOT THE SAME SENTENCE. "This pharmacy has no staff" is a fact
        // about the pharmacy; "no one matches this search" is a fact about the search, and only the
        // second one leaves the reader able to act on it.
        q.trim() ? (
          <EmptyState
            title={t('staff.empty_filtered')}
            description={t('staff.empty_filtered_desc')}
          />
        ) : (
          <EmptyState title={t('staff.empty')} description={t('staff.empty_desc')} />
        )
      ) : (
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {rows.map((person: ManagedUser) => (
            <li key={person.id}>
              <Card className="h-full">
                <CardContent className="flex h-full flex-col gap-2 p-4">
                  <Link
                    href={`/staff/${person.id}`}
                    aria-label={t('staff.open_person').replace('{name}', person.full_name)}
                    className="inline-flex min-h-11 items-center text-base font-semibold text-ink underline-offset-4 hover:underline"
                  >
                    {person.full_name}
                  </Link>
                  <span className="font-mono text-xs text-ink-muted" dir="ltr">
                    @{person.username}
                  </span>
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <Badge tone={person.is_active ? 'success' : 'neutral'}>
                      {person.is_active ? t('users.active') : t('users.inactive')}
                    </Badge>
                    {person.role ? <Badge tone="primary">{person.role}</Badge> : null}
                  </div>
                  <p className="mt-auto pt-2 text-xs text-ink-muted">
                    {t('staff.last_login')}:{' '}
                    {person.last_login_at
                      ? formatDateTime(person.last_login_at)
                      : t('users.never_signed_in')}
                  </p>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
