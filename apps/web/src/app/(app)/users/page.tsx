'use client';

import { SystemRole } from '@pharmaos/shared';
import {
  ConfirmDialog,
  Badge,
  Button,
  Card,
  CardContent,
  EmptyState,
  Input,
  Label,
  Modal,
  Select,
  Spinner,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import {
  changeUserRole,
  createUser,
  deleteUser,
  getUserBranches,
  listBranches,
  listRoles,
  listUsers,
  resetUserPassword,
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

  // Every role, custom ones included: a role the pharmacy created must be assignable,
  // or creating it was pointless.
  const rolesQuery = useQuery({ queryKey: ['roles'], queryFn: listRoles });
  const roleOptions = rolesQuery.data ?? [];
  // Until the list arrives - and if it never does - the six built-in roles are still
  // offered, so the form is never an empty dropdown.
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

  const usersQuery = useQuery({ queryKey: ['users'], queryFn: listUsers });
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

  return (
    <div className="mx-auto max-w-content space-y-6">
      <div className="flex items-center justify-between">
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
                {/* The rule the server enforces, in the same words the reset dialog uses. The old
                    hint said "8 characters, one capital, one digit, one symbol": eight is refused
                    by the API (12 is the floor), the complexity is not asked for, and the one rule
                    that does reject a password - a common one - was not mentioned at all. */}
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
                {/* WHAT THE CHOSEN ROLE ACTUALLY GRANTS. A manager picking «كاشير» for a new cashier
                    otherwise has to remember what a cashier can do, and the answer is already in the
                    roles list this form fetched to build the dropdown. Read from the real list only:
                    if it never arrived there is no line at all rather than a claim about a role that
                    was never loaded. */}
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

      <Card>
        <CardContent className="pt-6">
          {usersQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : usersQuery.isError ? (
            // A failed request is not an empty table: the reader has to know the
            // list did not arrive, and has to be able to ask again.
            <div className="space-y-3 py-8 text-center">
              {/* THE FAILURE NAMES ITS SUBJECT. This sentence said «تعذر إتمام العملية» - a sentence
                  with no object, on the page whose whole job is the users list - so an admin who lost
                  the list could not tell which read had failed. `formatLoadErrorMessage` composes
                  «تعذر تحميل قائمة المستخدمين» from the subject the dictionary carries, and keeps the
                  server's own words when it sent any. The live region on this element was already
                  here (the announced-errors gate); the subject is what was missing. */}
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
          ) : (usersQuery.data ?? []).length === 0 ? (
            <EmptyState
              title={t('users.empty')}
              description={t('users.empty_desc')}
              action={<Button onClick={() => setShowForm(true)}>{t('users.add')}</Button>}
            />
          ) : (
            // ONE COMPOSITION, NOT TWO. A table at 1440 and a card list at 390 is two renderers of
            // one screen, and this codebase has already paid for that shape: the point-of-sale cart
            // line drawn twice produced six defects, every one of them a fact that existed in one
            // composition and not the other. Below sm this table's action column - edit, deactivate,
            // reset, delete - was off the right edge with nothing on screen to say so.
            <div className="divide-y divide-border">
              {(usersQuery.data ?? []).map((u) => {
                const isSelf = u.id === currentUser?.id || u.username === currentUser?.username;
                // The row has to name the role the account actually holds. A select whose value
                // matches none of its options draws the first option instead, so an account with no
                // role - which the API allows, `role` is nullable - read as the first name in the
                // list on the screen that hands out privileges.
                const knownRole = roleChoices.some((role) => role.code === u.role);
                return (
                  <div key={u.id} className="space-y-2 py-4">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <span className="font-medium text-ink">{u.username}</span>
                      {isSelf && (
                        <Badge tone="primary" className="text-xs">
                          {t('users.current_user')}
                        </Badge>
                      )}
                      <Badge tone={u.is_active ? 'success' : 'neutral'}>
                        {u.is_active ? t('users.active') : t('users.inactive')}
                      </Badge>
                      <span className="text-sm text-ink-muted">{u.full_name}</span>
                    </div>
                    <p className="text-xs text-ink-muted">
                      {t('users.created_at')}: {formatDateTime(u.created_at)}
                    </p>
                    <div className="flex flex-wrap items-end gap-x-4 gap-y-2">
                      <div className="flex flex-col gap-1">
                        <span className="text-xs text-ink-muted">{t('users.role')}</span>
                        {/* READ, NOT CHANGED. A role is changed on /roles, on the person, where the
                            consequence - their effective permissions - is on the same screen. A select
                            here put the control where the manager could not see what it does. */}
                        <span className="text-sm text-ink" data-user-role={u.id}>
                          {knownRole
                            ? (roleChoices.find((role) => role.code === u.role)?.name_ar ?? u.role)
                            : (u.role ?? t('users.role_none'))}
                        </span>
                      </div>
                      {/* NO ORPHANED DESTRUCTIVE CONTROL. Four actions in a wrapping flex at 390 made three
                        on one line and «حذف» alone on the next, so the red control sat by itself under the
                        group - the same defect as a control a thousand pixels from its row. Two by two
                        below 640, one line above it. */}
                      <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
                        <Button
                          size="sm"
                          variant="outline"
                          className="w-full sm:w-auto"
                          onClick={() => {
                            setEditTarget(u);
                            setEditFullName(u.full_name);
                            setEditPhone(u.phone ?? '');
                            setEditBranches(null);
                          }}
                        >
                          {t('users.edit')}
                        </Button>
                        {/* A control that disappears reads as "this person has no such action", and a
                            control that is disabled without a visible reason reads as broken. The
                            reason is on the row, in words, and it is what aria-describedby points at. */}
                        {/* ONE SHAPE FOR EVERY ROW ACTION. «تفعيل» was a solid primary on a
                            disabled user's row - the same fill as «إضافة مستخدم» and the loudest
                            control in the list - so the biggest blue thing on the page was a state
                            change on one person. A row action is secondary whatever direction its
                            state moves; weight follows the consequence of pressing, not the
                            direction of the change. */}
                        <Button
                          size="sm"
                          variant="outline"
                          className="w-full sm:w-auto"
                          disabled={isSelf}
                          aria-describedby={isSelf ? `self-note-${u.id}` : undefined}
                          onClick={() => activeMut.mutate({ id: u.id, active: !u.is_active })}
                        >
                          {u.is_active ? t('users.deactivate') : t('users.activate')}
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          className="w-full sm:w-auto"
                          onClick={() => setResetTarget(u)}
                        >
                          {t('users.reset_password')}
                        </Button>
                        {/* DESTRUCTIVE IS A COLOUR ON THE SAME SHAPE, not a different shape.
                            As a ghost it was plain red text when live and gained a filled box when
                            disabled, so the dead control was the one that looked like a button. */}
                        <Button
                          size="sm"
                          variant="outline"
                          className="w-full text-danger hover:bg-danger-soft hover:text-danger-ink sm:w-auto"
                          disabled={isSelf}
                          aria-describedby={isSelf ? `self-note-${u.id}` : undefined}
                          onClick={() => setDeleteTarget(u)}
                        >
                          {t('users.delete')}
                        </Button>
                      </div>
                    </div>
                    {isSelf && (
                      <p id={`self-note-${u.id}`} className="text-xs text-ink-muted">
                        {t('users.cannot_modify_self')}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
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
