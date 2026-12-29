'use client';

import { SystemRole } from '@pharmaos/shared';
import {
  Badge,
  Button,
  Card,
  CardContent,
  DataTable,
  EmptyState,
  Input,
  Label,
  Modal,
  Popover,
  SearchField,
  Select,
  Spinner,
  type DataTableColumn,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';

import {
  createUser,
  deleteUser,
  getUserBranches,
  listBranches,
  listRoles,
  resetUserPassword,
  searchUsers,
  setUserActive,
  setUserBranches,
  updateUserProfile,
  type BranchInfo,
  type CreateUserInput,
  type ManagedUser,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatDateTime } from '@/lib/format';
import { formatApiErrorMessage, formatLoadErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

// System role codes, used only as a fallback if the roles list cannot be fetched.
const ROLE_CODES = Object.values(SystemRole);

//: How many accounts one page holds. Twenty-five rather than fifty: a manager scrolling a list of
//: people is looking for one of them, and a page that needs scrolling to reach its own end hides
//: the pagination controls under the fold.
const PAGE_SIZE = 25;

type SortKey = 'full_name' | 'role' | 'created_at' | 'last_login_at';

const EMPTY_FORM: CreateUserInput = {
  username: '',
  full_name: '',
  password: '',
  role_code: SystemRole.CASHIER,
  phone: '',
};

export default function UsersPage() {
  const qc = useQueryClient();
  const currentUser = useAuth((s) => s.user);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState<CreateUserInput>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [resetTarget, setResetTarget] = useState<ManagedUser | null>(null);
  const [newPassword, setNewPassword] = useState('');
  const [editTarget, setEditTarget] = useState<ManagedUser | null>(null);
  const [editFullName, setEditFullName] = useState('');
  const [editPhone, setEditPhone] = useState('');
  // Which branches this person may work in. The API has carried this since F-001 - an account
  // with no branch assigned sees nothing on a multi-branch install - and the screen had no way to
  // show it or set it, so every account created here was created with none.
  // `null` means the read has not answered yet, and that is deliberately not the same as an empty
  // list: saving a failed read as an empty list would silently strip a person's access.
  const [editBranches, setEditBranches] = useState<string[] | null>(null);
  const branchesQuery = useQuery({ queryKey: ['branches'], queryFn: listBranches });
  const editBranchesQuery = useQuery({
    queryKey: ['user-branches', editTarget?.id],
    queryFn: () => getUserBranches(editTarget!.id),
    enabled: editTarget !== null,
  });
  useEffect(() => {
    if (editBranchesQuery.data) setEditBranches(editBranchesQuery.data.branch_ids);
  }, [editBranchesQuery.data]);
  const [deleteTarget, setDeleteTarget] = useState<ManagedUser | null>(null);

  // ---- the list's own state: what to show, in what order, which page -------------------------
  // THE LIST IS A QUERY, NOT A LOCAL FILTER. Every control below reaches the API: a screen that
  // filters the 50 rows it happens to hold answers "no such person" for the 51st account, and the
  // manager believes the account was deleted.
  const [q, setQ] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState<'' | 'active' | 'inactive'>('');
  const [sort, setSort] = useState<SortKey>('created_at');
  const [direction, setDirection] = useState<'asc' | 'desc'>('desc');
  const [page, setPage] = useState(0);

  // Any change to the filters returns to the first page: page 4 of a narrower list is usually
  // empty, and an empty page 4 reads as "no results" when there are results on page 1.
  useEffect(() => {
    setPage(0);
  }, [q, roleFilter, statusFilter, sort, direction]);

  // Every role, custom ones included: a role the pharmacy created must be assignable, or creating
  // it was pointless.
  const rolesQuery = useQuery({ queryKey: ['roles'], queryFn: listRoles });
  const roleOptions = rolesQuery.data ?? [];
  // Until the list arrives - and if it never does - the six built-in roles are still offered, so
  // the form is never an empty dropdown.
  const roleChoices =
    roleOptions.length > 0
      ? roleOptions
      : ROLE_CODES.map((code) => ({ code, name_ar: t(`role.${code}`) }));
  // The summary under the role select: the role's own permissions, named, with a count for the tail.
  const chosenRole = roleOptions.find((role) => role.code === form.role_code) ?? null;
  const chosenCodes = chosenRole?.permissions ?? [];
  const namedGrants = chosenCodes.slice(0, 3).map((code) => t(`perm.${code}`));
  const chosenRoleSummary = chosenRole
    ? chosenCodes.length === 0
      ? t('users.roleSummaryNone').replace('{role}', chosenRole.name_ar)
      : chosenCodes.length > namedGrants.length
        ? t('users.roleSummaryMore')
            .replace('{role}', chosenRole.name_ar)
            .replace('{names}', namedGrants.join('، '))
            .replace('{count}', String(chosenCodes.length - namedGrants.length))
        : t('users.roleSummary')
            .replace('{role}', chosenRole.name_ar)
            .replace('{names}', namedGrants.join('، '))
    : null;

  const usersQuery = useQuery({
    queryKey: ['users', { q, roleFilter, statusFilter, sort, direction, page }],
    queryFn: () =>
      searchUsers({
        skip: page * PAGE_SIZE,
        limit: PAGE_SIZE,
        q: q.trim() || undefined,
        role: roleFilter || undefined,
        active: statusFilter === '' ? undefined : statusFilter === 'active',
        sort,
        direction,
      }),
    // The previous page stays on screen while the next one loads: replacing a table with a spinner
    // on every keystroke makes the search feel broken at exactly the moment it is working.
    placeholderData: (previous) => previous,
  });
  const rows = usersQuery.data?.data ?? [];
  const total = usersQuery.data?.meta?.total ?? 0;
  const firstOnPage = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const lastOnPage = Math.min(total, page * PAGE_SIZE + rows.length);
  const hasFilters = Boolean(q.trim() || roleFilter || statusFilter);
  const invalidate = () => qc.invalidateQueries({ queryKey: ['users'] });

  const editMut = useMutation({
    mutationFn: async () => {
      const saved = await updateUserProfile(editTarget!.id, {
        full_name: editFullName.trim(),
        phone: editPhone.trim() || null,
        set_phone: true,
      });
      // The branches are a second write, and it is not optional: a profile save that silently
      // dropped them would leave the person's access exactly as it was while the dialog said saved.
      // A read that never answered is not an empty list, so it is not written as one.
      if (editBranches !== null) await setUserBranches(editTarget!.id, editBranches);
      return saved;
    },
    onSuccess: () => {
      setEditTarget(null);
      invalidate();
      toast.success(t('users.updated_ok'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  const createMut = useMutation({
    mutationFn: () => createUser({ ...form, phone: form.phone || null }),
    onSuccess: () => {
      setShowForm(false);
      setForm(EMPTY_FORM);
      setFormError(null);
      invalidate();
      toast.success(t('users.created_ok'));
    },
    onError: (e) => {
      const msg = formatApiErrorMessage(e);
      setFormError(msg);
      toast.error(msg);
    },
  });

  const activeMut = useMutation({
    mutationFn: (v: { id: string; active: boolean }) => setUserActive(v.id, v.active),
    onSuccess: invalidate,
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });
  const resetMut = useMutation({
    mutationFn: (v: { id: string; pw: string }) => resetUserPassword(v.id, v.pw),
    onSuccess: () => {
      setResetTarget(null);
      setNewPassword('');
      toast.success(t('users.reset_done'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });
  const deleteMut = useMutation({
    mutationFn: (id: string) => deleteUser(id),
    onSuccess: () => {
      setDeleteTarget(null);
      invalidate();
      toast.success(t('users.deleted_ok'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  const roleName = (code: string | null) => {
    if (!code) return t('users.role_none');
    return roleOptions.find((role) => role.code === code)?.name_ar ?? code;
  };

  /**
   * THE COLUMNS, NOT A PARAGRAPH PER PERSON.
   *
   * The list used to be a stack of rows: name, status, created_at, role and four actions wrapped
   * onto three lines, so comparing two people meant reading two paragraphs and the action you
   * wanted sat under the wrong person's name at 390px. A table makes the same facts line up, and
   * the facts a manager compares - role, status, last sign-in - get their own columns.
   */
  /**
   * ONE VISIBLE ACTION, THE REST BEHIND A MENU.
   *
   * Four buttons per row made every row read as a toolbar, and at the forty-seven accounts a real
   * pharmacy has, that is a wall of controls one mis-tap apart - «تعطيل» and «حذف» the same size,
   * side by side, is how a manager disables the wrong person. «تعديل» stays visible because it is
   * the everyday action and the safe one; the other three live in an overflow menu, where a
   * destructive choice is a decision rather than a target.
   *
   * `card` is the phone arrangement. On a card the row has one control, the menu: «تعديل» moves
   * inside it as the first item, because a card is a person to act on, not a row to scan across,
   * and two controls under every card is a toolbar per person at the width where a thumb is least
   * precise. The menu is the same menu, in the same order, in both arrangements.
   */
  const openEdit = (u: ManagedUser) => {
    setEditTarget(u);
    setEditFullName(u.full_name);
    setEditPhone(u.phone ?? '');
    setEditBranches(null);
  };

  const rowActions = (u: ManagedUser, isSelf: boolean, card: boolean) => (
    <div className={card ? 'flex items-center justify-end' : 'flex items-center justify-end gap-2'}>
      {card ? null : (
        <Button
          size="sm"
          variant="outline"
          // 44px is the design system's control floor and these were 36px at 1440.
          className="min-h-11 min-w-11"
          onClick={() => openEdit(u)}
        >
          {t('users.edit')}
        </Button>
      )}
      <Popover
        label={t('common.more')}
        role="menu"
        align="end"
        trigger={
          <Button
            size="sm"
            variant="outline"
            className="min-h-11 min-w-11"
            aria-label={t('common.more')}
          >
            ⋯
          </Button>
        }
      >
        <div className="flex min-w-48 flex-col items-stretch">
          {card ? (
            <button
              type="button"
              role="menuitem"
              onClick={() => openEdit(u)}
              className="min-h-11 whitespace-nowrap rounded-[var(--radius-sm)] px-3 text-start text-sm text-ink hover:bg-surface-2"
            >
              {t('users.edit')}
            </button>
          ) : null}
          <button
            type="button"
            role="menuitem"
            onClick={() => setResetTarget(u)}
            className="min-h-11 whitespace-nowrap rounded-[var(--radius-sm)] px-3 text-start text-sm text-ink hover:bg-surface-2"
          >
            {t('users.reset_password')}
          </button>
          <button
            type="button"
            role="menuitem"
            disabled={isSelf}
            aria-describedby={isSelf ? `self-note-menu-${u.id}` : undefined}
            onClick={() => activeMut.mutate({ id: u.id, active: !u.is_active })}
            className="min-h-11 whitespace-nowrap rounded-[var(--radius-sm)] px-3 text-start text-sm text-ink hover:bg-surface-2 disabled:text-ink-muted"
          >
            {u.is_active ? t('users.deactivate') : t('users.activate')}
          </button>
          <button
            type="button"
            role="menuitem"
            disabled={isSelf}
            aria-describedby={isSelf ? `self-note-menu-${u.id}` : undefined}
            onClick={() => setDeleteTarget(u)}
            className="min-h-11 whitespace-nowrap rounded-[var(--radius-sm)] px-3 text-start text-sm text-danger hover:bg-danger-soft hover:text-danger-ink disabled:text-ink-muted"
          >
            {t('users.delete')}
          </button>
          {/* A control that is disabled without a visible reason reads as broken. The reason is in
              the menu, in words, where the disabled items are. */}
          {isSelf ? (
            <p id={`self-note-menu-${u.id}`} className="px-3 pb-2 text-xs text-ink-muted">
              {t('users.cannot_modify_self')}
            </p>
          ) : null}
        </div>
      </Popover>
    </div>
  );

  const columns = useMemo<DataTableColumn<ManagedUser>[]>(() => {
    return [
      {
        key: 'full_name',
        header: t('users.col_user'),
        sortable: true,
        sortLabel: t('users.sort_by').replace('{column}', t('users.full_name')),
        cell: (u) => {
          const isSelf = u.id === currentUser?.id || u.username === currentUser?.username;
          return (
            <div className="flex flex-col gap-1">
              <span className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-ink">{u.full_name}</span>
                {isSelf ? <Badge tone="primary">{t('users.current_user')}</Badge> : null}
              </span>
              <span className="font-mono text-xs text-ink-muted" dir="ltr">
                @{u.username}
              </span>
            </div>
          );
        },
      },
      {
        key: 'role',
        header: t('users.role'),
        sortable: true,
        sortLabel: t('users.sort_by').replace('{column}', t('users.role')),
        cell: (u) => (
          <span className="text-sm text-ink" data-user-role={u.id}>
            {roleName(u.role)}
          </span>
        ),
      },
      {
        key: 'status',
        header: t('users.status'),
        cell: (u) => (
          <Badge tone={u.is_active ? 'success' : 'neutral'}>
            {u.is_active ? t('users.active') : t('users.inactive')}
          </Badge>
        ),
      },
      {
        key: 'last_login_at',
        header: t('users.last_login'),
        sortable: true,
        sortLabel: t('users.sort_by').replace('{column}', t('users.last_login')),
        cell: (u) =>
          u.last_login_at ? (
            <span className="text-sm text-ink-muted">{formatDateTime(u.last_login_at)}</span>
          ) : (
            // IN WORDS, NOT AN EMPTY CELL AND NOT A DASH. An empty cell reads as unknown and a dash
            // reads as missing data; this is neither - it is a fact about the account, and it is
            // the fact that tells a manager the account was created and never used.
            <span className="text-sm text-ink-muted">{t('users.never_signed_in')}</span>
          ),
      },
      {
        key: 'created_at',
        header: t('users.created_at'),
        sortable: true,
        hideOnPhone: true,
        sortLabel: t('users.sort_by').replace('{column}', t('users.created_at')),
        cell: (u) => <span className="text-sm text-ink-muted">{formatDateTime(u.created_at)}</span>,
      },
      {
        key: 'actions',
        header: t('users.col_actions'),
        headerNowrap: true,
        hideOnPhone: true,
        cell: (u) =>
          rowActions(u, u.id === currentUser?.id || u.username === currentUser?.username, false),
      },
      {
        // The card's own control: one menu, «تعديل» inside it. Never in the table.
        key: 'card_actions',
        header: t('users.col_actions'),
        cardOnly: true,
        cell: (u) =>
          rowActions(u, u.id === currentUser?.id || u.username === currentUser?.username, true),
      },
    ];
  }, [currentUser?.id, currentUser?.username, roleOptions]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="mx-auto max-w-content space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">{t('users.title')}</h1>
        <Button onClick={() => setShowForm((v) => !v)}>
          {showForm ? t('users.cancel') : t('users.add')}
        </Button>
      </div>

      {showForm && (
        <Card>
          <CardContent className="pt-6">
            <form
              className="grid grid-cols-1 gap-4 sm:grid-cols-2"
              onSubmit={(e) => {
                e.preventDefault();
                createMut.mutate();
              }}
            >
              <Field label={t('users.username')}>
                <Input
                  value={form.username}
                  onChange={(e) => setForm({ ...form, username: e.target.value })}
                  autoComplete="off"
                  aria-describedby="new-username-rule"
                  required
                />
                <p id="new-username-rule" className="text-xs text-ink-muted">
                  {t('users.username_hint')}
                </p>
              </Field>
              <Field label={t('users.full_name')}>
                <Input
                  value={form.full_name}
                  onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                  required
                />
              </Field>
              <Field label={t('users.password')}>
                <Input
                  type="password"
                  value={form.password}
                  onChange={(e) => setForm({ ...form, password: e.target.value })}
                  autoComplete="new-password"
                  aria-describedby="new-password-rule"
                  required
                />
                <p id="new-password-rule" className="text-xs text-ink-muted">
                  {t('users.password_rule')}
                </p>
              </Field>
              <Field label={t('users.phone')}>
                <Input
                  value={form.phone ?? ''}
                  onChange={(e) => setForm({ ...form, phone: e.target.value })}
                  className="numeric"
                />
              </Field>
              <Field label={t('users.role')}>
                <Select
                  value={form.role_code}
                  onChange={(e) => setForm({ ...form, role_code: e.target.value })}
                >
                  {roleChoices.map((role) => (
                    <option key={role.code} value={role.code}>
                      {role.name_ar}
                    </option>
                  ))}
                </Select>
                {/* WHAT THE CHOSEN ROLE ACTUALLY GRANTS, read from the real list only: if it never
                    arrived there is no line at all rather than a claim about a role never loaded. */}
                {chosenRoleSummary ? (
                  <p className="mt-1 text-xs text-ink-muted" data-role-summary>
                    {chosenRoleSummary}
                  </p>
                ) : null}
              </Field>

              <div className="flex items-end gap-3">
                <Button type="submit" disabled={createMut.isPending}>
                  {createMut.isPending ? t('users.creating') : t('users.create')}
                </Button>
                {formError && <span className="text-sm text-danger">{formError}</span>}
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      {/* THE CONTROLS. Each one reaches the server; none of them filters the rows already on
          screen. A search that only filters the page it holds answers "no such person" for every
          account past the first page. */}
      <Card>
        <CardContent className="space-y-4 pt-6">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
            <SearchField
              mode="submit"
              value={q}
              onChange={setQ}
              placeholder={t('users.search')}
              label={t('users.search')}
            />
            <Select
              aria-label={t('users.filter_role')}
              value={roleFilter}
              onChange={(e) => setRoleFilter(e.target.value)}
            >
              <option value="">{t('users.filter_role_all')}</option>
              {roleChoices.map((role) => (
                <option key={role.code} value={role.code}>
                  {role.name_ar}
                </option>
              ))}
            </Select>
            <Select
              aria-label={t('users.filter_status')}
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as '' | 'active' | 'inactive')}
            >
              <option value="">{t('users.filter_status_all')}</option>
              <option value="active">{t('users.active')}</option>
              <option value="inactive">{t('users.inactive')}</option>
            </Select>
          </div>

          {usersQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : usersQuery.isError ? (
            // A failed request is not an empty table: the reader has to know the list did not
            // arrive, and has to be able to ask again.
            <div className="space-y-3 py-8 text-center">
              <p role="alert" className="text-sm font-medium text-danger">
                {formatLoadErrorMessage(
                  usersQuery.error,
                  t('users.list_subject'),
                  t('common.load_failed'),
                )}
              </p>
              <Button variant="outline" size="sm" onClick={() => void usersQuery.refetch()}>
                {t('common.retry')}
              </Button>
            </div>
          ) : rows.length === 0 ? (
            hasFilters ? (
              // THREE STATES, NOT TWO. "Nobody matches this search" and "there are no accounts"
              // are different facts, and the second one is false when the first is true.
              <EmptyState
                title={t('users.empty_filtered')}
                description={t('users.empty_filtered_desc')}
                action={
                  <Button
                    variant="outline"
                    onClick={() => {
                      setQ('');
                      setRoleFilter('');
                      setStatusFilter('');
                    }}
                  >
                    {t('users.clear_filters')}
                  </Button>
                }
              />
            ) : (
              <EmptyState
                title={t('users.empty')}
                description={t('users.empty_desc')}
                action={<Button onClick={() => setShowForm(true)}>{t('users.add')}</Button>}
              />
            )
          ) : (
            <>
              <DataTable
                columns={columns}
                rows={rows}
                rowKey={(u) => u.id}
                caption={t('users.title')}
                // BELOW sm THE ROW IS A CARD, not a squeezed table: a table cell at 390px left the
                // four row buttons 26px wide. The same columns, the same controls, one renderer.
                cardOnPhone={{
                  titleKey: 'full_name',
                  chipKeys: ['role', 'status'],
                  metaKeys: ['last_login_at'],
                  actionsKey: 'card_actions',
                }}
                sort={{
                  column: sort,
                  direction,
                  onSort: (column) => {
                    const next = column as SortKey;
                    if (next === sort) setDirection((d) => (d === 'asc' ? 'desc' : 'asc'));
                    else {
                      setSort(next);
                      setDirection('asc');
                    }
                  },
                }}
              />

              {/* THE COUNT IS THE PAGE'S, NOT THE TABLE'S. Without it a manager cannot tell a
                  complete list from the first 25 of 300. */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
                <p className="text-sm text-ink-muted" data-users-count>
                  {t('users.showing')
                    .replace('{from}', String(firstOnPage))
                    .replace('{to}', String(lastOnPage))
                    .replace('{total}', String(total))}
                </p>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    className="min-h-11"
                    disabled={page === 0}
                    onClick={() => setPage((p) => Math.max(0, p - 1))}
                  >
                    {t('users.prev')}
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    className="min-h-11"
                    disabled={lastOnPage >= total}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    {t('users.next')}
                  </Button>
                </div>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {/* Password reset — a proper modal (never a browser prompt; CLAUDE.md UX rule) */}
      <Modal
        open={resetTarget !== null}
        onClose={() => setResetTarget(null)}
        title={`${t('users.reset_password')} — ${resetTarget?.username ?? ''}`}
      >
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (resetTarget && newPassword) {
              resetMut.mutate({ id: resetTarget.id, pw: newPassword });
            }
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="new-pw">{t('users.reset_prompt')}</Label>
            <Input
              aria-label={t('users.reset_prompt')}
              id="new-pw"
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              autoComplete="new-password"
              autoFocus
              required
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setResetTarget(null)}>
              {t('users.cancel')}
            </Button>
            <Button type="submit" variant="danger" disabled={resetMut.isPending}>
              {t('users.reset_password')}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Edit user profile modal */}
      <Modal
        open={editTarget !== null}
        onClose={() => setEditTarget(null)}
        title={`${t('users.edit_profile')} — ${editTarget?.username ?? ''}`}
      >
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (editTarget) {
              editMut.mutate();
            }
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="edit-name">{t('users.full_name')}</Label>
            <Input
              aria-label={t('users.full_name')}
              id="edit-name"
              value={editFullName}
              onChange={(e) => setEditFullName(e.target.value)}
              required
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="edit-phone">{t('users.phone')}</Label>
            <Input
              aria-label={t('users.phone')}
              id="edit-phone"
              value={editPhone}
              onChange={(e) => setEditPhone(e.target.value)}
              className="numeric"
            />
          </div>
          {/* THE BRANCHES A PERSON MAY WORK IN. The API has enforced this since F-001 and the screen
              never asked, so every account created here was created with none: on a multi-branch
              install that is a cashier who opens the till and sees nothing. */}
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium text-ink">{t('users.branches')}</legend>
            {branchesQuery.isLoading || editBranchesQuery.isLoading ? (
              <p className="text-xs text-ink-muted">{t('common.loading')}</p>
            ) : branchesQuery.isError || editBranchesQuery.isError ? (
              <div className="space-y-2">
                <p role="alert" className="text-xs text-danger">
                  {formatApiErrorMessage(branchesQuery.error ?? editBranchesQuery.error)}
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    void branchesQuery.refetch();
                    void editBranchesQuery.refetch();
                  }}
                >
                  {t('common.retry')}
                </Button>
              </div>
            ) : (branchesQuery.data ?? []).length === 0 ? (
              <p className="text-xs text-ink-muted">{t('users.branches_no_branches')}</p>
            ) : (
              <>
                {(branchesQuery.data ?? []).map((branch: BranchInfo) => (
                  <label key={branch.id} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      className="size-4 rounded border-[var(--border)]"
                      checked={editBranches?.includes(branch.id) ?? false}
                      onChange={(e) =>
                        setEditBranches((current) => {
                          const set = new Set(current ?? []);
                          if (e.target.checked) set.add(branch.id);
                          else set.delete(branch.id);
                          return [...set];
                        })
                      }
                    />
                    <span>{branch.name}</span>
                  </label>
                ))}
                <p className="text-xs text-ink-muted">{t('users.branches_hint')}</p>
              </>
            )}
          </fieldset>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setEditTarget(null)}>
              {t('users.cancel')}
            </Button>
            <Button type="submit" disabled={editMut.isPending}>
              {t('common.save')}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Delete user confirmation modal */}
      <Modal
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        title={t('users.delete')}
      >
        <div className="space-y-4">
          <p className="text-sm text-ink-muted">{t('users.delete_confirm')}</p>
          <div className="rounded-[var(--radius-md)] bg-surface p-3 text-sm">
            <p className="font-semibold text-ink">{deleteTarget?.full_name}</p>
            <p className="font-mono text-xs text-ink-muted">@{deleteTarget?.username}</p>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="outline"
              disabled={deleteMut.isPending}
              onClick={() => setDeleteTarget(null)}
            >
              {t('users.cancel')}
            </Button>
            <Button
              type="button"
              variant="danger"
              disabled={deleteMut.isPending}
              onClick={() => {
                if (deleteTarget) deleteMut.mutate(deleteTarget.id);
              }}
            >
              {deleteMut.isPending ? t('users.creating') : t('users.delete')}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label>{label}</Label>
      {children}
    </div>
  );
}
