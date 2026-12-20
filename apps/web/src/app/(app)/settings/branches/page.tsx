'use client';

/**
 * /settings/branches — the branches this pharmacy runs, and which one this
 * device is working in.
 *
 * Before this screen the only way to see a branch list was a dropdown buried in
 * each page, and every page defaulted to the first one. Here the list is the
 * subject: create a branch, see whether it is active, and set the one this till
 * works in (remembered per device, the same choice the screens read).
 */

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Spinner,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import { createBranch, listBranches } from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { QueryError } from '@/components/query-error';
import { toast } from '@/lib/toast-store';
import { useSelectedBranch } from '@/lib/use-selected-branch';

export default function BranchesPage() {
  const queryClient = useQueryClient();
  const canEdit = useAuth((s) => s.hasPermission('settings.edit'));
  const [name, setName] = useState('');

  const branchesQuery = useQuery({ queryKey: ['branches'], queryFn: listBranches });
  const branches = branchesQuery.data ?? [];
  const { branchId, selectBranch } = useSelectedBranch(branches);

  const createMutation = useMutation({
    mutationFn: (branchName: string) => createBranch(branchName),
    onSuccess: (branch) => {
      setName('');
      toast.success(t('branches.created', { name: branch.name }));
      void queryClient.invalidateQueries({ queryKey: ['branches'] });
    },
    onError: (error) => toast.error(formatApiErrorMessage(error)),
  });

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <h1 className="text-2xl font-bold text-ink">{t('branches.title')}</h1>
      <p className="text-sm text-ink-muted">{t('branches.subtitle')}</p>

      <Card>
        <CardHeader>
          <CardTitle>{t('branches.list_title')}</CardTitle>
        </CardHeader>
        <CardContent>
          {branchesQuery.isLoading ? (
            <div className="flex justify-center py-6">
              <Spinner />
            </div>
          ) : branchesQuery.isError ? (
            <QueryError
              error={branchesQuery.error}
              onRetry={() => void branchesQuery.refetch()}
            />
          ) : branches.length === 0 ? (
            <p className="py-4 text-sm text-ink-muted">{t('branches.empty')}</p>
          ) : (
            <ul className="divide-y divide-border">
              {branches.map((branch) => {
                const active = branch.id === branchId;
                return (
                  <li
                    key={branch.id}
                    className="flex flex-wrap items-center justify-between gap-2 py-3"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-ink">{branch.name}</span>
                        {active && <Badge tone="primary">{t('branches.current')}</Badge>}
                        {!branch.is_active && (
                          <Badge tone="warning">{t('branches.inactive')}</Badge>
                        )}
                      </div>
                      <div className="text-xs text-ink-muted">
                        <span dir="ltr">
                          {branch.currency_code} · {branch.country_code}
                        </span>
                      </div>
                    </div>
                    {!active && (
                      <Button variant="outline" onClick={() => selectBranch(branch.id)}>
                        {t('branches.work_here')}
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>

      {canEdit && (
        <Card>
          <CardHeader>
            <CardTitle>{t('branches.create_title')}</CardTitle>
          </CardHeader>
          <CardContent>
            <form
              className="flex flex-wrap items-end gap-3"
              onSubmit={(event) => {
                event.preventDefault();
                const trimmed = name.trim();
                if (trimmed.length === 0) return;
                createMutation.mutate(trimmed);
              }}
            >
              <div className="min-w-[240px] flex-1">
                <Label htmlFor="branch-name">{t('branches.name_label')}</Label>
                <Input
                  aria-label={t('branches.name_label')}
                  id="branch-name"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder={t('branches.name_placeholder')}
                  autoComplete="off"
                />
              </div>
              <Button type="submit" disabled={createMutation.isPending || name.trim().length === 0}>
                {createMutation.isPending ? <Spinner /> : t('branches.create')}
              </Button>
            </form>
            <p className="mt-2 text-xs text-ink-muted">{t('branches.create_hint')}</p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
