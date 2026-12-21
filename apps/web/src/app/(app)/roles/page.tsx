'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  ConfirmDialog,
  EmptyState,
  Input,
  Label,
  SearchField,
  Select,
  Spinner,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import Link from 'next/link';
import { useMemo, useState } from 'react';

import { Checkbox } from '@/components/checkbox-field';
import {
  createRole,
  deleteRole,
  grantUserPermission,
  getUserPermissions,
  listPermissions,
  listRoles,
  listUsers,
  revokeUserPermission,
  setRolePermissions,
  type ManagedRole,
  type ManagedUser,
  type PermissionWithSource,
  type UserPermissionExtra,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatApiErrorMessage, roleTextFor, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

/**
 * THE EXPIRY IS TYPED, NOT PICKED. `<input type="date">` renders its placeholder and its picker in
 * the BROWSER's locale, so an Arabic-first screen showed `mm/dd/yyyy` in the only text the field has -
 * which reads as a half-translated product, not as a browser default. `lang="ar-EG"` does not fix it:
 * Chrome takes the date control's format from the browser locale and ignores the attribute.
 *
 * So the field is a text input with a format example, and this parses it. `يوم/شهر/سنة` in that order
 * because that is how the date is read here, Latin or Arabic-Indic digits both accepted, and a real
 * calendar date is required - 31/02 is refused rather than rolled forward into March.
 */
export function parseExpiry(text: string): { ok: true; iso: string | null } | { ok: false } {
  const trimmed = text.trim();
  if (!trimmed) return { ok: true, iso: null };
  const latin = trimmed.replace(/[٠-٩۰-۹]/g, (digit) => {
    const i = '٠١٢٣٤٥٦٧٨٩'.indexOf(digit);
    return i >= 0 ? String(i) : String('۰۱۲۳۴۵۶۷۸۹'.indexOf(digit));
  });
  const match = /^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/.exec(latin);
  if (!match) return { ok: false };
  const day = Number(match[1]);
  const month = Number(match[2]);
  const year = Number(match[3]);
  const date = new Date(Date.UTC(year, month - 1, day));
  if (
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() !== month - 1 ||
    date.getUTCDate() !== day
  ) {
    return { ok: false };
  }
  const iso = `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
  // End of the chosen day: a grant that expires on the 31st is still good on the 31st.
  return { ok: true, iso: `${iso}T23:59:59` };
}

/**
 * Roles and permissions, PERSON-FIRST.
 *
 * The owner's model, in his words: «شاشة الأدوار لا تدعم تجربة المستخدم. المفروض تتكون من ثلاث
 * اجزاء: ١. اختيار المستخدم ٢. صلاحيته الفعلية ٣. إضافة صلاحيات (بس لازم مأشر صلاحيات إضافية
 * مفعل)».
 *
 * The reason it is right, and it is why this screen was rebuilt rather than restyled: a manager's
 * question is never "what does the branch_manager role grant". It is "what can Sara do, and can she
 * also do this one thing". The old screen answered the first question and left the manager to work
 * out the second by reading a role card and remembering who holds it.
 *
 * THREE PARTS, and the third one is behind a tick:
 *   1. pick a person - the list is the people this pharmacy has, by name and role;
 *   2. what they can actually do - the server's effective set, each entry carrying whether it came
 *      from their role or from a grant made to them personally;
 *   3. add permissions - gated behind «صلاحيات إضافية», which starts unticked, so granting an
 *      exception is a deliberate act rather than the resting state of an open form.
 *
 * The role cards are still here, subordinate, because "why does Sara have this" is answered by what
 * her role grants. They are the reference, not the subject.
 */
/**
 * THE GROUP HEADING, AND WHY IT IS A MAP RATHER THAN A TERNARY CHAIN.
 *
 * The permission matrix's eighteen group headings are legends inside fieldsets, and this was
 * `prefix === 'inventory' ? ... : prefix === 'sales' ? ... : prefix === 'settings' ? ... : prefix`
 * - so the fifteen namespaces nobody had written a branch for printed themselves: «alerts»,
 * «cashier», «controlled_substances» and twelve more, in Latin, at 12px, in an Arabic interface.
 * The dictionary held all eighteen the whole time; the screen simply never asked it.
 *
 * A map makes the omission visible here rather than on the screen: every namespace the API can
 * send has a line, and an unknown one gets a word rather than a key. check:raw-keys fails a
 * heading or legend that renders a bare namespace, so the next group added on the server cannot
 * reach a frame as `foo_bar`.
 */
function permGroupLabel(prefix: string): string {
  // STATIC CALLS, NOT `t(SOME_MAP[prefix])`. A key chosen at runtime is a key no author can see
  // fail (check:dynamic-keys counts them), and the whole point of this function is that a
  // namespace without words is a build failure rather than a Latin word on an Arabic screen.
  // An unknown prefix answers with the generic group instead of itself.
  switch (prefix) {
    case 'alerts':
      return t('perm.group.alerts');
    case 'cashier':
      return t('perm.group.cashier');
    case 'catalog':
      return t('perm.group.catalog');
    case 'compliance':
      return t('perm.group.compliance');
    case 'controlled_substances':
      return t('perm.group.controlled_substances');
    case 'customers':
      return t('perm.group.customers');
    case 'ddi':
      return t('perm.group.ddi');
    case 'finance':
      return t('perm.group.finance');
    case 'inventory':
      return t('perm.group.inventory');
    case 'mobile':
      return t('perm.group.mobile');
    case 'notifications':
      return t('perm.group.notifications');
    case 'prescriptions':
      return t('perm.group.prescriptions');
    case 'privacy':
      return t('perm.group.privacy');
    case 'purchases':
      return t('perm.group.purchases');
    case 'receivables':
      return t('perm.group.receivables');
    case 'reports':
      return t('perm.group.reports');
    case 'sales':
      return t('perm.group.sales');
    case 'settings':
      return t('perm.group.settings');
    default:
      return t('perm.group.other');
  }
}

export default function RolesPage() {
  const qc = useQueryClient();
  const canManage = useAuth((s) => s.hasPermission('settings.users'));
  const usersQuery = useQuery({ queryKey: ['users'], queryFn: listUsers });
  const permissionsQuery = useQuery({ queryKey: ['permissions'], queryFn: listPermissions });
  const rolesQuery = useQuery({ queryKey: ['roles'], queryFn: listRoles });

  const [personQuery, setPersonQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // THE TICK, UNTICKED. Nothing can be granted until someone says they want to grant.
  const [extrasMode, setExtrasMode] = useState(false);
  // The role itself is set here, on the person, because the per-row dropdown on /users went away
  // with the old shape and the capability must not go away with it.
  // THE FOURTH SECTION. Parts 1 to 3 say what a PERSON can do; this says what a ROLE means, and lets
  // one be made. Without it a role could be assigned and never created - the screen was rebuilt
  // around the person and took the only place a role could be made with it.
  const [newRoleName, setNewRoleName] = useState('');
  const [newRoleCode, setNewRoleCode] = useState('');
  const [newRolePerms, setNewRolePerms] = useState<string[]>([]);
  const [newRoleError, setNewRoleError] = useState<string | null>(null);
  // EDITING AND DELETING A ROLE. Both existed on the role-centric screen and the rebuild took the
  // surface with it; a role that can be created and never corrected is half a feature.
  const [editingRoleId, setEditingRoleId] = useState<string | null>(null);
  const [editPerms, setEditPerms] = useState<string[]>([]);
  const [roleError, setRoleError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ManagedRole | null>(null);
  const [draftCode, setDraftCode] = useState('');
  const [draftReason, setDraftReason] = useState('');
  const [draftExpiry, setDraftExpiry] = useState('');
  const [formError, setFormError] = useState<string | null>(null);

  const users = usersQuery.data ?? [];
  const permissionCodes = useMemo(
    () => (permissionsQuery.data ?? []).map((row) => row.code).sort(),
    [permissionsQuery.data],
  );

  // Grouped by the code's own prefix, because that is the API's vocabulary and a flat list of 57 is a
  // scan. The reader looking for one code reads the group heading, not 57 rows.
  const permGroups = useMemo(() => {
    const byPrefix = new Map<string, string[]>();
    for (const code of permissionCodes) {
      const prefix = code.split('.')[0] ?? code;
      byPrefix.set(prefix, [...(byPrefix.get(prefix) ?? []), code]);
    }
    return [...byPrefix.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [permissionCodes]);

  const needle = personQuery.trim();
  const shownUsers = needle
    ? users.filter(
        (user) =>
          user.full_name.includes(needle) ||
          user.username.toLowerCase().includes(needle.toLowerCase()),
      )
    : users;

  const selected: ManagedUser | null =
    shownUsers.find((user) => user.id === selectedId) ?? shownUsers[0] ?? null;

  // The extras carry the reason, which the list payload does not: a reason is part of the record and
  // the row that shows a grant has to be able to show why it exists.
  const detailQuery = useQuery({
    queryKey: ['user-permissions', selected?.id ?? 'none'],
    queryFn: () => getUserPermissions(selected!.id),
    enabled: Boolean(selected),
  });
  const extras: UserPermissionExtra[] = detailQuery.data?.extras ?? [];
  const effective: PermissionWithSource[] =
    detailQuery.data?.permissions ?? selected?.permissions ?? [];

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ['users'] });
    void qc.invalidateQueries({ queryKey: ['user-permissions'] });
  };

  const grantMutation = useMutation({
    mutationFn: () => {
      const expiry = parseExpiry(draftExpiry);
      if (!expiry.ok) throw new Error('expiry-unparseable');
      return grantUserPermission(selected!.id, {
        code: draftCode,
        reason: draftReason.trim(),
        expires_at: expiry.iso,
      });
    },
    onSuccess: () => {
      setDraftCode('');
      setDraftReason('');
      setDraftExpiry('');
      setFormError(null);
      toast.success(t('roles.extraGranted'));
      invalidate();
    },
    onError: (error: unknown) =>
      setFormError(
        error instanceof Error && error.message === 'expiry-unparseable'
          ? t('roles.extraExpiryBad')
          : formatApiErrorMessage(error),
      ),
  });

  const createRoleMutation = useMutation({
    mutationFn: () =>
      createRole({
        code: newRoleCode.trim(),
        name_ar: newRoleName.trim(),
        // THE SELECTION REACHES THE CALL. The audited form sent an empty list while nothing ever wrote
        // to it, so a role created there could do nothing and the form looked complete. This one sends
        // the array the checkboxes write to, and a test asserts the array arrives.
        permissions: newRolePerms,
      }),
    onSuccess: () => {
      setNewRoleName('');
      setNewRoleCode('');
      setNewRolePerms([]);
      setNewRoleError(null);
      toast.success(t('roles.created'));
      void qc.invalidateQueries({ queryKey: ['roles'] });
    },
    onError: (error: unknown) => setNewRoleError(formatApiErrorMessage(error)),
  });

  const setPermsMutation = useMutation({
    mutationFn: (role: ManagedRole) => setRolePermissions(role.id, editPerms),
    onSuccess: () => {
      setEditingRoleId(null);
      setRoleError(null);
      toast.success(t('roles.permsSaved'));
      void qc.invalidateQueries({ queryKey: ['roles'] });
    },
    onError: (error: unknown) => setRoleError(formatApiErrorMessage(error)),
  });

  const deleteRoleMutation = useMutation({
    mutationFn: (role: ManagedRole) => deleteRole(role.id),
    onSuccess: (_result, role) => {
      setDeleteTarget(null);
      toast.success(t('roles.roleDeleted').replace('{name}', role.name_ar));
      void qc.invalidateQueries({ queryKey: ['roles'] });
    },
    onError: (error: unknown) => {
      setDeleteTarget(null);
      // The API refuses a role somebody holds, and its refusal is the sentence to show: the role is
      // not deletable until the people on it are moved, which is a fact about the pharmacy.
      toast.error(formatApiErrorMessage(error));
    },
  });

  const revokeMutation = useMutation({
    mutationFn: (code: string) => revokeUserPermission(selected!.id, code),
    onSuccess: () => {
      toast.success(t('roles.extraRevoked'));
      invalidate();
    },
    onError: (error: unknown) => toast.error(formatApiErrorMessage(error)),
  });

  if (usersQuery.isLoading || permissionsQuery.isLoading) {
    return (
      <div className="flex items-center gap-3 p-6" role="status">
        <Spinner />
        <span>{t('common.loading')}</span>
      </div>
    );
  }

  if (usersQuery.isError || permissionsQuery.isError) {
    // WHAT HAPPENED, NOT WHAT IT MIGHT MEAN. The shared fallback used to diagnose the device -
    // «تأكد أن برنامج الصيدلية يعمل على هذا الجهاز» - for one failed API call, and the branch
    // returned before the header so the screen lost its title.
    return (
      <div className="space-y-6 p-4">
        <header className="space-y-1">
          <h1 className="text-xl font-semibold">{t('roles.title')}</h1>
          {/* A MEASURE, NOT A DRIFT. This paragraph was one line 875px wide at 1440 - 995 at
            11a8ace4, 990 at a08881e3 - a length nobody chose, and Arabic at that measure is hard
            to return from one line to the next. max-w-prose is the measure this codebase already
            uses for a muted description (packages/ui/src/empty-state.tsx), so the length is a
            token and not a number typed at the call site. */}
          <p className="max-w-prose text-sm text-ink-muted">{t('roles.subtitle')}</p>
          {/* THE PARAGRAPH KNOWS THE ANSWER, SO IT CARRIES THE ROUTE. It used to end at "contact
              support" for a built-in role and describe the users screen's role select without
              linking it - so an admin need ("give sara the discount permission") finished on a
              screen with nothing to press. */}
          <Link
            href="/users"
            // A LINK IS A TARGET. This one measured 124x22 - a text box, not a pressable one - and it is
            // the only action on the screen for an admin who needs to change who holds a role.
            // `inline-flex min-h-11 items-center` gives it a 44px box without moving the text.
            className="mt-2 inline-flex min-h-11 items-center text-sm font-semibold text-primary-700 underline"
          >
            {t('roles.open_users')}
          </Link>
        </header>
        <div className="space-y-3 rounded-[var(--radius-lg)] border border-[var(--border)] p-6 text-center">
          {/* A FAILED READ IS ANNOUNCED, NOT ONLY DRAWN. The sentence was right and a screen reader
              never heard it: the only live region on this state was an empty hidden one, while the
              grant form two sections down already announced its refusal through role="alert". Same
              path, same screen - so the load failure takes it too, and the two sentences that say
              what happened and what to do next are one announcement. */}
          <div role="alert">
            <p className="text-sm font-medium text-danger">{t('roles.loadFailed')}</p>{' '}
            <p className="text-sm text-ink-muted">{t('roles.loadFailedHint')}</p>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              void usersQuery.refetch();
              void permissionsQuery.refetch();
            }}
          >
            {t('common.retry')}
          </Button>
        </div>
      </div>
    );
  }

  const toggleNewPerm = (code: string, granted: boolean) =>
    setNewRolePerms((prev) => (granted ? [...prev, code] : prev.filter((c) => c !== code)));

  const held = new Set(effective.map((entry) => entry.code));
  const grantable = permissionCodes.filter((code) => !held.has(code));

  return (
    <div className="space-y-6 p-4" data-roles-screen>
      <header className="space-y-1">
        <h1 className="text-xl font-semibold">{t('roles.title')}</h1>
        {/* A MEASURE, NOT A DRIFT, kept from the tip: this paragraph was one line 875px wide at 1440 and
            68ch is a reading measure. The tip's «open the users screen» link is gone because this screen
            now picks the person itself - the link existed because the old screen had nothing to press. */}
        <p className="max-w-prose text-sm text-ink-muted">{t('roles.subtitle')}</p>
      </header>

      {/* 1. اختيار المستخدم */}
      <Card>
        <CardContent className="space-y-3 p-4">
          <h2 className="text-base font-semibold">{t('roles.stepPerson')}</h2>
          <SearchField
            mode="submit"
            value={personQuery}
            onChange={setPersonQuery}
            placeholder={t('roles.personSearchPlaceholder')}
            label={t('roles.personSearch')}
          />
          {shownUsers.length === 0 ? (
            // TWO EMPTIES, AND THEY ARE NOT THE SAME SENTENCE. A search that matched nobody used to
            // read «مفيش مستخدمين في الصيدلية دي» - the true empty - which an owner reads as "my staff
            // permissions are gone" rather than "nothing matched what you typed". The filtered one
            // names the term and offers the way back.
            needle ? (
              <div
                data-empty-filtered
                className="space-y-2 rounded-[var(--radius-lg)] border border-[var(--border)] p-3"
              >
                <p className="text-sm text-[var(--text)]">
                  {t('roles.empty_filtered').replace('{term}', needle)}
                </p>
                <Button variant="outline" onClick={() => setPersonQuery('')}>
                  {t('roles.clearSearch')}
                </Button>
              </div>
            ) : (
              <p className="text-sm text-ink-muted">{t('roles.noPerson')}</p>
            )
          ) : (
            <ul className="flex flex-wrap gap-2" data-people>
              {shownUsers.map((user) => {
                const active = user.id === selected?.id;
                return (
                  <li key={user.id}>
                    <button
                      type="button"
                      data-person={user.id}
                      data-selected={active ? 'true' : 'false'}
                      aria-pressed={active}
                      onClick={() => setSelectedId(user.id)}
                      className={
                        active
                          ? 'min-h-11 rounded-[var(--radius-lg)] border-2 border-primary-500 bg-primary-50 px-3 py-2 text-start text-sm font-medium text-primary-700'
                          : 'min-h-11 rounded-[var(--radius-lg)] border border-[var(--border-control)] px-3 py-2 text-start text-sm text-[var(--text)]'
                      }
                    >
                      <span className="block">{user.full_name}</span>
                      <span className="block text-xs text-ink-muted">
                        {user.role
                          ? (roleTextFor(user.role) ?? t('roles.noRole'))
                          : t('roles.noRole')}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* 2. صلاحيته الفعلية */}
      {selected ? (
        <Card>
          <CardContent className="space-y-3 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold">{t('roles.stepEffective')}</h2>
              <span className="text-sm text-ink-muted">{selected.full_name}</span>
              {/* THE COUNT, NOT A FRACTION. The bottom of «ممنوحة 4 من 8» was the fixture's code
                  list, which is neither the role's set nor the catalogue: a person holding everything
                  their role grants plus one extra read «9 من 8». A fraction whose denominator is
                  invented is worse than no fraction. */}
              <Badge tone="neutral">
                {t('roles.grantedCount').replace('{count}', String(effective.length))}
              </Badge>
              {/* THE ASSIGNMENT IS CHANGED ON THE PERSON, ON /users, AND READ HERE. /roles is about
                  what a role grants; /users is about who holds what. A select inside the role's own
                  editor made one fact editable in two places, under two different surrounding
                  contexts - so this screen states the role and points at the place that changes it. */}
              <div className="ms-auto flex flex-wrap items-center gap-2 text-sm">
                <span className="text-ink-muted">{t('users.role')}:</span>
                <span data-current-role className="font-medium text-[var(--text)]">
                  {(rolesQuery.data ?? []).find((role) => role.code === selected.role)?.name_ar ??
                    selected.role ??
                    t('roles.noRole')}
                </span>
                <Link
                  href="/users"
                  className="inline-flex min-h-11 items-center text-primary-700 underline"
                >
                  {t('roles.changeOnUsers')}
                </Link>
              </div>
            </div>
            {effective.length === 0 ? (
              <p className="text-sm text-ink-muted">{t('roles.noneGranted')}</p>
            ) : (
              <ul className="space-y-1" data-effective>
                {effective.map((entry) => {
                  const extra = extras.find((row) => row.code === entry.code);
                  return (
                    <li
                      key={entry.code}
                      data-permission={entry.code}
                      data-source={entry.source}
                      data-redundant={entry.source === 'role' && extra ? 'true' : undefined}
                      className="flex min-h-11 flex-wrap items-center gap-2 border-b border-[var(--border)] py-1 last:border-0"
                    >
                      <span className="text-sm text-[var(--text)]">{t(`perm.${entry.code}`)}</span>
                      {/* THE SAME KIND OF THING GETS THE SAME TREATMENT. This code was plain muted
                          text, so it read as a second, competing name in the same row - the row
                          said «إدارة التنبيهات  alerts.manage  من الدور», which is a name, another
                          name, then a source. The role chips on this same screen (below) put a code
                          in its own island, and the codes here are the same kind of fact: an
                          identifier a support call quotes, not a name. One screen, two treatments
                          of one thing, is the defect. */}
                      <code
                        data-i18n-code={entry.code}
                        className="rounded-[var(--radius-sm)] bg-surface-2 px-2 py-0.5 text-2xs text-ink-muted"
                        dir="ltr"
                      >
                        {entry.code}
                      </code>
                      {entry.source === 'grant' ? (
                        <Badge tone="primary">{t('roles.sourceGrant')}</Badge>
                      ) : extra ? (
                        // THE REDUNDANT EXTRA. The role covers this code, so the grant adds nothing
                        // today - and it is reported as held by the role, because that is what
                        // removing the grant would leave behind. But someone wrote a reason for it,
                        // and that reason is the only record of why it was asked for: it stays
                        // legible, and the grant stays revocable from the extras list below.
                        <span className="text-xs font-medium text-ink-muted">
                          {t('roles.redundantExtra')}
                        </span>
                      ) : (
                        <span className="text-xs text-ink-muted">{t('roles.sourceRole')}</span>
                      )}
                      {extra ? (
                        <span className="text-xs text-ink-muted">
                          {t('roles.extraReason').replace('{reason}', extra.reason)}
                        </span>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            )}
          </CardContent>
        </Card>
      ) : null}

      {/* 3. إضافة صلاحيات - behind the tick */}
      {selected && canManage ? (
        <Card>
          <CardContent className="space-y-3 p-4">
            <h2 className="text-base font-semibold">{t('roles.stepExtras')}</h2>
            <Checkbox
              // A stable id, not useId: the harness clicks the label, and a generated id is a selector
              // no state can name.
              id="roles-extras-toggle"
              label={t('roles.extrasToggle')}
              checked={extrasMode}
              // Frozen with the rest of the section while a grant is in flight: closing the section
              // under a running request would hide the answer to it.
              disabled={grantMutation.isPending}
              onChange={setExtrasMode}
            />
            <p className="text-xs text-ink-muted">{t('roles.extrasHint')}</p>

            {extrasMode ? (
              <div className="space-y-4" data-extras-open>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label htmlFor="extra-code" className="hit-label">
                      {t('roles.extraCode')}
                    </Label>
                    <Select
                      id="extra-code"
                      // FROZEN WHILE THE REQUEST IS IN FLIGHT. A set that can be edited under a
                      // running save is two states wearing one label: the manager changes a
                      // selection and reads the screen as what was saved.
                      disabled={grantMutation.isPending}
                      value={draftCode}
                      onChange={(event) => setDraftCode(event.target.value)}
                    >
                      <option value="">{t('roles.extraChoose')}</option>
                      {grantable.map((code) => (
                        <option key={code} value={code}>
                          {t(`perm.${code}`)} — {code}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="extra-reason" className="hit-label">
                      {t('roles.extraReasonLabel')}
                    </Label>
                    <Input
                      id="extra-reason"
                      disabled={grantMutation.isPending}
                      value={draftReason}
                      onChange={(event) => setDraftReason(event.target.value)}
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="extra-expiry" className="hit-label">
                      {t('roles.extraExpiry')}
                    </Label>
                    <Input
                      id="extra-expiry"
                      disabled={grantMutation.isPending}
                      // Latin digits and a left-to-right field: a date is a number sequence, and in an
                      // RTL field the separators reorder against the reading direction.
                      dir="ltr"
                      inputMode="numeric"
                      placeholder={t('roles.extraExpiryHint')}
                      className="text-start"
                      value={draftExpiry}
                      onChange={(event) => setDraftExpiry(event.target.value)}
                    />
                  </div>
                </div>
                {formError ? (
                  <p className="text-sm text-danger" role="alert">
                    {formError}
                  </p>
                ) : null}
                <Button
                  type="button"
                  onClick={() => grantMutation.mutate()}
                  disabled={grantMutation.isPending || !draftCode || !draftReason.trim()}
                >
                  {t('roles.extraGrant')}
                </Button>

                <div className="space-y-2">
                  <p className="text-xs font-medium text-ink-muted">{t('roles.extraCurrent')}</p>
                  {extras.length === 0 ? (
                    <p className="text-sm text-ink-muted">{t('roles.extraNone')}</p>
                  ) : (
                    <ul className="space-y-1">
                      {extras.map((row) => (
                        <li
                          key={row.code}
                          data-extra={row.code}
                          className="flex min-h-11 flex-wrap items-center gap-2 border-b border-[var(--border)] py-1 last:border-0"
                        >
                          <span className="text-sm text-[var(--text)]">
                            {t(`perm.${row.code}`)}
                          </span>
                          {/* THE SAME ISLAND AS EVERY OTHER CODE ON THIS SCREEN. These three printed
                              flat - 11px mono, no border, no fill - while four other codes in the same
                              frame were islands, in the list where a manager decides which extra
                              permission to grant. The seat held the screen at 9 for exactly this: the
                              Arabic name is present and primary on every line, so it was inconsistent
                              rather than unreadable, which is the difference from the legends where the
                              word was missing entirely. */}
                          <code
                            data-i18n-code={row.code}
                            className="rounded-[var(--radius-sm)] bg-surface-2 px-2 py-0.5 text-2xs text-ink-muted"
                            dir="ltr"
                          >
                            {row.code}
                          </code>
                          <span className="text-xs text-ink-muted">
                            {t('roles.extraReason').replace('{reason}', row.reason)}
                          </span>
                          {row.expires_at ? (
                            <span className="text-xs text-ink-muted">
                              {t('roles.extraUntil').replace(
                                '{date}',
                                `${row.expires_at.slice(8, 10)}/${row.expires_at.slice(5, 7)}/${row.expires_at.slice(0, 4)}`,
                              )}
                            </span>
                          ) : null}
                          <Button
                            // THE CONTROL SITS WITH ITS SUBJECT, NOT AT THE CONTAINER'S EDGE. `ms-auto`
                            // pushed «اسحب» to the far end of the row, and on a wrapped row that end is
                            // the container's edge - a destructive control a screen away from the grant
                            // it removes is one that gets pressed on the wrong row.
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => revokeMutation.mutate(row.code)}
                            disabled={revokeMutation.isPending}
                          >
                            {t('roles.extraRevoke')}
                          </Button>
                        </li>
                      ))}
                    </ul>
                  )}
                  {extras.length > 0 ? (
                    <p className="text-xs text-ink-muted">{t('roles.revokeTakesEffect')}</p>
                  ) : null}
                </div>
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      <ConfirmDialog
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (deleteTarget) deleteRoleMutation.mutate(deleteTarget);
        }}
        pending={deleteRoleMutation.isPending}
        title={t('roles.deleteTitle')}
        message={t('roles.deleteBody').replace('{name}', deleteTarget?.name_ar ?? '')}
        confirmLabel={t('roles.deleteRole')}
        cancelLabel={t('common.cancel')}
        danger
      />

      {/* 4. الأدوار: what a role means, and a way to make one */}
      <Card>
        <CardContent className="space-y-3 p-4">
          <h2 id="roles-title" className="text-base font-semibold">
            {t('roles.rolesTitle')}
          </h2>
          <p className="text-xs text-ink-muted">{t('roles.rolesHint')}</p>
          <ul className="space-y-2" data-roles-list>
            {(rolesQuery.data ?? []).map((role) => (
              <li
                key={role.id}
                data-role={role.code}
                className="space-y-1 rounded-[var(--radius-lg)] border border-[var(--border)] p-3"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-[var(--text)]">{role.name_ar}</span>
                  {/* THE CODE IS A CODE, NOT PROSE THE TRANSLATOR MISSED. `check:rawkeys` reads a
                      key-shaped token in the text as copy nobody translated; naming it as data says
                      what it is, in the one place the screen prints it. */}
                  <code className="text-2xs text-ink-muted" dir="ltr" data-i18n-code={role.code}>
                    {role.code}
                  </code>
                  {role.is_system ? <Badge tone="neutral">{t('roles.systemRole')}</Badge> : null}
                  <span className="ms-auto text-xs text-ink-muted">
                    {t('roles.permCount').replace('{count}', String(role.permissions.length))}
                  </span>
                </div>
                <div className="flex flex-wrap gap-1">
                  {role.permissions.map((code) => (
                    <span
                      key={code}
                      // THE PRODUCT SAYING "THIS IS A LITERAL". A permission code is shown beside the
                      // role it belongs to so a support conversation is possible; it is content, not a
                      // missing translation. check:rawkeys skips <code> and this marker, and this chip
                      // is a span, so it carries the marker rather than a list of values in the gate.
                      data-i18n-code={code}
                      className="rounded-[var(--radius-sm)] bg-surface-2 px-2 py-0.5 text-2xs text-ink-muted"
                      dir="ltr"
                    >
                      {code}
                    </span>
                  ))}
                </div>

                {canManage && editingRoleId === role.id ? (
                  <div className="space-y-2 pt-1" data-role-edit={role.code}>
                    {permGroups.map(([prefix, codes]) => (
                      <fieldset
                        key={prefix}
                        data-perm-group={prefix}
                        className="min-w-0 space-y-1 rounded-[var(--radius-md)] border border-[var(--border)] p-2"
                      >
                        <legend className="px-1 text-xs font-medium text-ink-muted">
                          {permGroupLabel(prefix)}
                        </legend>
                        <div className="flex flex-wrap gap-x-4 gap-y-1">
                          {codes.map((code) => (
                            <Checkbox
                              key={code}
                              id={`edit-${role.code}-${code}`}
                              label={t(`perm.${code}`)}
                              checked={editPerms.includes(code)}
                              disabled={setPermsMutation.isPending}
                              onChange={(next) =>
                                setEditPerms((prev) =>
                                  next ? [...prev, code] : prev.filter((c) => c !== code),
                                )
                              }
                            />
                          ))}
                        </div>
                      </fieldset>
                    ))}
                    {roleError ? (
                      <p className="text-sm text-danger" role="alert">
                        {roleError}
                      </p>
                    ) : null}
                    <div className="flex flex-wrap gap-2">
                      <Button
                        type="button"
                        onClick={() => setPermsMutation.mutate(role)}
                        disabled={setPermsMutation.isPending}
                      >
                        {t('roles.savePerms')}
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => {
                          setEditingRoleId(null);
                          setRoleError(null);
                        }}
                      >
                        {t('common.cancel')}
                      </Button>
                    </div>
                  </div>
                ) : null}

                {canManage && !role.is_system ? (
                  <div className="flex flex-wrap gap-2 pt-1">
                    {editingRoleId !== role.id ? (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          setEditingRoleId(role.id);
                          setEditPerms(role.permissions);
                          setRoleError(null);
                        }}
                      >
                        {t('roles.editPerms')}
                      </Button>
                    ) : null}
                    {/* A ROLE SOMEBODY HOLDS CANNOT BE DELETED, and the button says why rather than
                        disappearing: the API refuses it, and a control that vanishes teaches nobody
                        what to do first. */}
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={role.user_count > 0}
                      title={
                        role.user_count > 0
                          ? t('roles.deleteBlocked').replace('{count}', String(role.user_count))
                          : undefined
                      }
                      onClick={() => setDeleteTarget(role)}
                    >
                      {t('roles.deleteRole')}
                    </Button>
                  </div>
                ) : null}
                {/* THE NOTE IS ABOUT DELETION, SO IT ONLY APPEARS WHERE DELETION IS POSSIBLE. A
                    built-in role can never be deleted, and telling a manager to move its people to
                    another role first describes an action that would not unlock anything. */}
                {role.user_count > 0 && !role.is_system ? (
                  <p className="text-2xs text-ink-muted">
                    {t('roles.deleteBlocked').replace('{count}', String(role.user_count))}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>

          {canManage ? (
            <div className="space-y-3 border-t border-[var(--border)] pt-3" data-new-role>
              <p className="text-sm font-medium text-[var(--text)]">{t('roles.newRole')}</p>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="new-role-name" className="hit-label">
                    {t('roles.roleName')}
                  </Label>
                  <Input
                    id="new-role-name"
                    disabled={createRoleMutation.isPending}
                    value={newRoleName}
                    onChange={(event) => setNewRoleName(event.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="new-role-code" className="hit-label">
                    {t('roles.roleCode')}
                  </Label>
                  <Input
                    id="new-role-code"
                    disabled={createRoleMutation.isPending}
                    dir="ltr"
                    className="text-start"
                    value={newRoleCode}
                    onChange={(event) => setNewRoleCode(event.target.value)}
                  />
                </div>
              </div>
              <div className="space-y-2">
                <p className="text-xs font-medium text-ink-muted">{t('roles.rolePerms')}</p>
                {permGroups.map(([prefix, codes]) => (
                  // EACH GROUP IS ITS OWN BLOCK, WITH A BORDER AROUND THE WHOLE THING. The heading
                  // sat above a grid that could wrap, and when a group's members ran past one row the
                  // last one landed immediately above the NEXT group's heading - so «حذف من المخزون»,
                  // the most destructive code in the list, read as a sales permission. The heading is
                  // the only thing that lets a manager tick by meaning instead of by code, so a group
                  // that can bleed into the next one defeats the only thing the heading does.
                  <fieldset
                    key={prefix}
                    data-perm-group={prefix}
                    className="min-w-0 space-y-1 rounded-[var(--radius-md)] border border-[var(--border)] p-2"
                  >
                    <legend className="px-1 text-xs font-medium text-ink-muted">
                      {permGroupLabel(prefix)}
                    </legend>
                    <div className="flex flex-wrap gap-x-4 gap-y-1">
                      {codes.map((code) => (
                        <Checkbox
                          key={code}
                          id={`new-role-${code}`}
                          disabled={createRoleMutation.isPending}
                          label={t(`perm.${code}`)}
                          checked={newRolePerms.includes(code)}
                          onChange={(next) => toggleNewPerm(code, next)}
                        />
                      ))}
                    </div>
                  </fieldset>
                ))}
              </div>
              {newRoleError ? (
                <p className="text-sm text-danger" role="alert">
                  {newRoleError}
                </p>
              ) : null}
              {newRolePerms.length === 0 ? (
                // A ROLE THAT CAN DO NOTHING IS A LEGITIMATE THING TO MAKE - you build it up later -
                // so this is a warning beside the button, not a disabled button. What is not
                // acceptable is creating one silently.
                <p className="text-sm text-warning" data-empty-role-warning>
                  {t('roles.noPermsWarning')}
                </p>
              ) : null}
              <Button
                type="button"
                onClick={() => createRoleMutation.mutate()}
                disabled={
                  createRoleMutation.isPending || !newRoleName.trim() || !newRoleCode.trim()
                }
              >
                {t('roles.createRole')}
              </Button>
            </div>
          ) : null}
        </CardContent>
      </Card>

      {users.length === 0 ? (
        <EmptyState title={t('roles.empty')} description={t('roles.empty_desc')} />
      ) : null}
    </div>
  );
}
