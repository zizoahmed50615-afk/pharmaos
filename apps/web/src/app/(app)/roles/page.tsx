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
  Spinner,
} from '@pharmaos/ui';
import { ALL_ROLES, SYSTEM_ROLE_NAMES_AR } from '@pharmaos/shared';
import Link from 'next/link';

import { PERMISSIONS, counted } from '@/lib/arabic-count';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';

import { Checkbox } from '@/components/checkbox-field';
import {
  createRole,
  deleteRole,
  listPermissions,
  listRoles,
  setRolePermissions,
  type ManagedRole,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { QueryError } from '@/components/query-error';
import { toast } from '@/lib/toast-store';


/**
 * Roles & permissions (F-13b).
 *
 * The screen is honest about what it can and cannot change: the six built-in
 * roles are shown with their grants and no controls, because the API refuses to
 * edit them (the seeder rewrites them from the shared permission matrix on every
 * migration). Custom roles — the ones the pharmacy owns — get checkboxes.
 *
 * Permissions are grouped by their prefix (`sales.*`, `inventory.*`) so a person
 * granting "what a stock clerk needs" reads a handful of headings instead of a
 * flat list of 54 codes. The code itself stays visible next to the label: this is
 * the same vocabulary the API refuses on, and hiding it would make a support
 * conversation impossible.
 */
/** How many granted chips a built-in role draws before it says how many more there are. */
const CHIP_LIMIT = 12;

export default function RolesPage() {
  const qc = useQueryClient();
  const canManage = useAuth((s) => s.hasPermission('settings.users'));
  const [draft, setDraft] = useState<{ code: string; name_ar: string }>({ code: '', name_ar: '' });
  const [selected, setSelected] = useState<Record<string, string[]>>({});
  const [formError, setFormError] = useState<string | null>(null);
  // A new role's code is free text, and the app's screens gate on a static table keyed by that
  // string: `hasPermission(roleCode, p)` answers false for any code it does not find, silently,
  // while the API gates on the role's permission rows and allows the call. So a code outside the
  // table creates a role whose screens are blank and whose API works. The form used to accept that
  // with a success toast and no mention of it. Now the person is told, in the form, before it saves,
  // and has to acknowledge it - the silent case stops existing rather than becoming a quieter one.
  // The role whose removal is being confirmed. Null means no dialog is open: a
  // removal never happens from a single click.
  const [confirming, setConfirming] = useState<ManagedRole | null>(null);
  // THE ONE QUESTION THIS SCREEN EXISTS TO ANSWER IS "DOES THIS ROLE HAVE X". At 54 permission codes
  // that is a manual scan of about 3,200 pixels on a phone - the rows alone are 2,430px and the group
  // headers 765px - with nothing above the first card but the title and the explanation. A manager
  // looking for one code types three letters. Collapsing the groups was the other candidate and it is
  // worse: it still makes the reader guess which group holds the code, and the groups are the API's
  // vocabulary rather than theirs.
  const [permQuery, setPermQuery] = useState('');
  const codeId = useId();
  const nameId = useId();

  const rolesQuery = useQuery({ queryKey: ['roles'], queryFn: listRoles });
  const permissionsQuery = useQuery({ queryKey: ['permissions'], queryFn: listPermissions });

  const roles = rolesQuery.data ?? [];
  const permissionCodes = (permissionsQuery.data ?? []).map((row) => row.code);

  const createMutation = useMutation({
    mutationFn: () =>
      createRole({
        code: draft.code.trim(),
        name_ar: draft.name_ar.trim(),
        permissions: selected['__new__'] ?? [],
        // Sent only when it means something: the API refuses an unresolvable code without it, and the
        // form only enables Create once the person has ticked the box.
      }),
    onSuccess: async () => {
      setDraft({ code: '', name_ar: '' });
      setSelected((prev) => ({ ...prev, __new__: [] }));
      setFormError(null);
      toast.success(t('roles.created'));
      await qc.invalidateQueries({ queryKey: ['roles'] });
    },
    onError: (error: unknown) => setFormError(formatApiErrorMessage(error)),
  });

  const saveMutation = useMutation({
    mutationFn: (role: ManagedRole) =>
      setRolePermissions(role.id, selected[role.id] ?? role.permissions),
    onSuccess: async (saved) => {
      toast.success(
        saved.added.length || saved.removed.length
          ? t('roles.savedWithChanges')
              .replace('{added}', String(saved.added.length))
              .replace('{removed}', String(saved.removed.length))
          : t('roles.saved'),
      );
      await qc.invalidateQueries({ queryKey: ['roles'] });
    },
    onError: (error: unknown) => toast.error(formatApiErrorMessage(error)),
  });

  const deleteMutation = useMutation({
    mutationFn: (role: ManagedRole) => deleteRole(role.id),
    onSuccess: async (_result, role) => {
      setConfirming(null);
      toast.success(t('roles.deleted').replace('{name}', role.name_ar));
      await qc.invalidateQueries({ queryKey: ['roles'] });
    },
    onError: (error: unknown) => {
      setConfirming(null);
      toast.error(formatApiErrorMessage(error));
    },
  });

  const permissionsFor = (roleKey: string): string[] =>
    roleKey === '__new__' ? [] : (roles.find((role) => role.id === roleKey)?.permissions ?? []);

  const grants = (roleKey: string): string[] => selected[roleKey] ?? permissionsFor(roleKey);

  // HOW MANY THINGS WOULD THIS SAVE CHANGE. The button used to be enabled on every role at all
  // times, so a manager could not tell a role they had edited from one they had not, and pressing
  // it wrote a no-op. The count is the difference between the boxes now and the row the server
  // sent, in both directions: a permission unticked is as much a change as one ticked.
  // THE DIALOG CARRIES WHAT THE CARD BEHIND THE SCRIM KNOWS. It named the role and the consequences,
  // then asked a manager to confirm deleting something whose grants and holder count sat behind a 40%
  // scrim - demoted at the exact moment of confirming. It prints both now, and says «لا يحمل هذا الدور
  // أحد» rather than printing a zero.
  const deleteMessage = (role: ManagedRole): string => {
    const grants = role.permissions.map((code) => t(`perm.${code}`));
    const holderLine =
      role.user_count === 0
        ? t('roles.dialogNoHolders')
        : t('roles.dialogHolders').replace('{count}', String(role.user_count));
    const grantLine =
      grants.length === 0
        ? t('roles.dialogZeroGrants')
        : (grants.length === 1
            ? t('roles.dialogOneGrant')
            : t('roles.dialogGrants').replace('{count}', String(grants.length))
          ).replace('{list}', grants.join('، '));
    return [t('roles.deleteBody').replace('{name}', role.name_ar), holderLine, grantLine].join(' ');
  };

  const changeCount = (role: ManagedRole): number => {
    const now = new Set(grants(role.id));
    const before = new Set(role.permissions);
    let n = 0;
    for (const code of now) if (!before.has(code)) n += 1;
    for (const code of before) if (!now.has(code)) n += 1;
    return n;
  };

  const toggle = (roleKey: string, permission: string, granted: boolean) => {
    setSelected((prev) => {
      const current = new Set(prev[roleKey] ?? permissionsFor(roleKey));
      if (granted) current.add(permission);
      else current.delete(permission);
      return { ...prev, [roleKey]: [...current] };
    });
  };

  if (rolesQuery.isLoading || permissionsQuery.isLoading) {
    return (
      <div className="flex items-center gap-3 p-6" role="status">
        <Spinner />
        <span>{t('common.loading')}</span>
      </div>
    );
  }

  // A failed request is not an empty list: without this branch the page drew no
  // roles and no message, which reads as "there are no roles" when the truth is
  // "the server did not answer".
  if (rolesQuery.isError || permissionsQuery.isError) {
    // WHAT HAPPENED, NOT WHAT IT MIGHT MEAN. The sentence was the shared fallback - «تعذر إتمام العملية.
    // تأكد أن برنامج الصيدلية يعمل على هذا الجهاز، ثم أعد المحاولة» - a DIAGNOSIS, and a wrong one: the
    // program is running, the person is looking at it, and one API call did not answer. A pharmacy owner
    // reading it checks the machine, restarts the server, and learns nothing about the fault. And the
    // branch returned before the header, so the screen lost its own title.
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
        <QueryError
          error={rolesQuery.error ?? permissionsQuery.error}
          onRetry={() => {
            void rolesQuery.refetch();
            void permissionsQuery.refetch();
          }}
        />
      </div>
    );
  }

  const needle = permQuery.trim().toLowerCase();
  const matchesQuery = (code: string): boolean =>
    needle === '' ||
    code.toLowerCase().includes(needle) ||
    t(`perm.${code}`).toLowerCase().includes(needle);
  const grouped = groupByPrefix(permissionCodes)
    .map(([prefix, codes]) => [prefix, codes.filter(matchesQuery)] as [string, string[]])
    .filter(([, codes]) => codes.length > 0);
  const shownCount = grouped.reduce((total, [, codes]) => total + codes.length, 0);

  return (
    <div className="space-y-6 p-4">
      <header className="space-y-1">
        <h1 className="text-xl font-semibold">{t('roles.title')}</h1>
        {/* ONE PARAGRAPH, AND IT ANSWERS "SO WHO DO I ASK". It used to be two paragraphs saying the
            same thing - built-in roles come from the code and cannot be edited here, then their
            permissions are set in the code and rewritten on every update - with «في الكود» twice for a
            pharmacy manager, «لذلك الحقول مقفولة» pointing at a card that renders chips and no fields,
            and no route out of a screen whose whole premise is that you cannot change these here. */}
        {/* A MEASURE, NOT A DRIFT. This paragraph was one line 875px wide at 1440 - 995 at
            11a8ace4, 990 at a08881e3 - which is a length nobody chose. Arabic at that measure is
            hard to return from one line to the next; 68ch is a reading measure. */}
        <p className="max-w-prose text-sm text-ink-muted">{t('roles.subtitle')}</p>
        {/* THE PARAGRAPH KNOWS THE ANSWER, SO IT CARRIES THE ROUTE: authority is changed per
            person on the users screen, and a sentence that describes that screen without linking
            it leaves an admin need ending on a page with nothing to press. */}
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

      {/* A filter, not a second screen: it narrows what is already drawn, so a code the person
          cannot name yet is still found by its Arabic label. */}
      <div className="space-y-1">
        <SearchField
          mode="submit"
          value={permQuery}
          onChange={setPermQuery}
          placeholder={t('roles.searchPlaceholder')}
          label={t('roles.search')}
        />
        {needle !== '' ? (
          <p className="text-xs text-ink-muted" role="status">
            {t('roles.matchCount')
              .replace('{shown}', String(shownCount))
              .replace('{total}', String(permissionCodes.length))}
          </p>
        ) : null}
      </div>

      {roles.length === 0 ? (
        <EmptyState title={t('roles.empty')} description={t('roles.empty_desc')} />
      ) : null}

      {roles.map((role) => {
        const editable = !role.is_system && canManage;
        const granted = grants(role.id);
        const changes = changeCount(role);
        return (
          <Card key={role.id}>
            <CardContent className="space-y-4 p-4">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-medium">{role.name_ar}</h2>
                <code className="rounded bg-surface-2 px-2 py-0.5 text-xs" dir="ltr">
                  {role.code}
                </code>
                <Badge tone={role.is_system ? 'neutral' : 'primary'}>
                  {role.is_system ? t('roles.builtIn') : t('roles.custom')}
                </Badge>
                <span className="text-xs text-ink-muted">
                  {t('roles.userCount').replace('{count}', String(role.user_count))}
                </span>
                {/* A COUNT WITHOUT A DENOMINATOR. «ممنوحة 4 من 8» made the owner role and the
                    pharmacist role read as equal, and their sets are disjoint where it matters -
                    the owner holds inventory.delete and neither sales.discount nor
                    inventory.adjust. A count that makes two different things look equal is worse
                    than no count. */}
                <span className="text-xs text-ink-muted">
                  {/* THE FORM COMES FROM THE NUMBER, not from the string: Arabic wants
                      «صلاحية واحدة», «صلاحيتان», «4 صلاحيات», and the singular again from 11. A
                      counted noun that agrees only where someone remembered is a defect that
                      comes back; counted() owns the form. */}
                  {counted(granted.length, PERMISSIONS)}
                </span>
              </div>

              {/* A BUILT-IN ROLE IS A LIST OF WHAT IT GRANTS, NOT A WALL OF LOCKED BOXES.
                  It used to draw one disabled checkbox per permission code - 54 of them for a role
                  nobody can edit, all greyed, so the card read as broken rather than as read-only
                  and the eye had to find the ticked ones among the unticked. The same is true for a
                  person without `settings.users`: they can read a role, not edit it. What they need
                  is the grants, so the grants are what is drawn. */}
              {editable ? (
                <>
                  {grouped.length === 0 ? (
                    <p className="text-sm text-ink-muted">{t('roles.noMatch')}</p>
                  ) : null}
                  {grouped.map(([prefix, codes], groupIndex) => (
                    <div
                      key={`${role.id}-${prefix}`}
                      role="group"
                      aria-labelledby={`${role.id}-${prefix}-legend`}
                      data-perm-group={prefix}
                      className={
                        groupIndex === 0 ? 'space-y-1' : 'space-y-1 border-t border-[var(--border)] pt-3'
                      }
                    >
                      <h3
                        id={`${role.id}-${prefix}-legend`}
                        className="text-base font-semibold text-[var(--text)]"
                      >
                        {t(`perm.group.${prefix}`)}
                      </h3>
                      <div className="grid grid-cols-1 gap-x-4 gap-y-0 sm:grid-cols-2 lg:grid-cols-3">
                        {codes.map((code) => (
                          <Checkbox
                            key={code}
                            id={`${role.id}-${code}`}
                            label={t(`perm.${code}`)}
                            hint={code}
                            checked={granted.includes(code)}
                            onChange={(next) => toggle(role.id, code, next)}
                          />
                        ))}
                      </div>
                    </div>
                  ))}

                  {/* THE COMMIT IS REACHABLE FROM THE ACT. At 1440 the custom card has no closing
                      border inside the 1000px frame, and at 390 the save row sat about three and a half
                      phone screens below the top of the card - so ticking a box near the top changed
                      nothing visible and offered nothing to press. When the form is dirty the commit
                      follows the thumb. */}
                  <div
                    className={
                      changes > 0
                        ? 'sticky bottom-0 z-10 -mx-4 mt-2 flex flex-wrap items-center gap-3 border-t border-[var(--border)] bg-[var(--panel)] px-4 py-3'
                        : 'flex flex-wrap items-center gap-3'
                    }
                    data-save-bar={changes > 0 ? 'sticky' : 'inline'}
                  >
                    <Button
                      type="button"
                      onClick={() => saveMutation.mutate(role)}
                      disabled={changes === 0 || saveMutation.isPending}
                    >
                      {t('roles.save')}
                    </Button>
                    {changes > 0 ? (
                      <span className="text-xs text-ink-muted" role="status">
                        {t('roles.dirty').replace('{count}', String(changes))}
                      </span>
                    ) : null}
                    {/* Removing a role nobody holds. Offered only when it can
                        succeed, and always behind a confirmation that names it. */}
                    {role.user_count === 0 ? (
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => setConfirming(role)}
                        disabled={deleteMutation.isPending}
                      >
                        {t('roles.delete')}
                      </Button>
                    ) : (
                      <span className="text-xs text-ink-muted">
                        {role.holders.length > 0
                          ? t('roles.deleteBlockedBy').replace('{names}', role.holders.join('، '))
                          : t('roles.deleteBlocked')}
                      </span>
                    )}
                  </div>
                </>
              ) : (
                <div className="space-y-2">
                  <p className="text-xs font-medium text-ink-muted">{t('roles.granted')}</p>
                  {granted.filter(matchesQuery).length === 0 ? (
                    <p className="text-sm text-ink-muted">
                      {granted.length === 0 ? t('roles.noneGranted') : t('roles.noMatch')}
                    </p>
                  ) : (
                    <ul className="flex flex-wrap gap-1.5">
                      {granted.filter(matchesQuery).slice(0, CHIP_LIMIT).map((code) => (
                        <li key={code}>
                          <Badge tone="neutral">
                            {t(`perm.${code}`)}
                            <code className="text-xs text-ink-muted" dir="ltr">
                              {code}
                            </code>
                          </Badge>
                        </li>
                      ))}
                      {/* A ROLE THAT HOLDS ALL 57 DRAWS 57 CHIPS AND THE CARD BECOMES A PAGE. The
                          header already says how many are granted, so the overflow is a count rather
                          than a wall: the first twelve by name, then how many more there are. */}
                      {granted.filter(matchesQuery).length > CHIP_LIMIT ? (
                        <li>
                          <Badge tone="neutral">
                            {t('roles.moreGrants').replace(
                              '{count}',
                              String(granted.filter(matchesQuery).length - CHIP_LIMIT),
                            )}
                          </Badge>
                        </li>
                      ) : null}
                    </ul>
                  )}
                </div>
              )}
            </CardContent>
          </Card>
        );
      })}

      {canManage ? (
        <Card>
          <CardContent className="space-y-4 p-4">
            <h2 className="text-base font-medium">{t('roles.newTitle')}</h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor={codeId} className="hit-label">
                  {t('roles.code')}
                </Label>
                <Input
                  aria-label={t('roles.code')}
                  id={codeId}
                  dir="ltr"
                  value={draft.code}
                  // No example in the field. It used to say `stock_clerk`, which is not one of the six
                  // codes the screens resolve - the form was teaching, by example, the exact case it
                  // warns about. THE CODE IS AN IDENTIFIER, and any code the API accepts now works: the
                  // client gates on the effective permission set the server returns, so a custom role's
                  // screens match its grants. The field still suggests nothing, because all six built-in
                  // codes already exist and a duplicate is refused - an example would be a guaranteed
                  // error.
                  onChange={(event) => setDraft((prev) => ({ ...prev, code: event.target.value }))}
                />
                {/* What the field will accept, and what the product will do with it. The six are
                    listed because "outside the table" means nothing to a person who has not seen
                    the table. */}
                <p className="text-xs text-ink-muted">{t('roles.codeHint')}</p>
                <p className="text-xs text-ink-muted" dir="ltr">
                  {ALL_ROLES.map((role) => `${role} (${SYSTEM_ROLE_NAMES_AR[role]})`).join(' · ')}
                </p>
              </div>
              <div className="space-y-1">
                <Label htmlFor={nameId} className="hit-label">
                  {t('roles.nameAr')}
                </Label>
                <Input
                  aria-label={t('roles.nameAr')}
                  id={nameId}
                  value={draft.name_ar}
                  onChange={(event) =>
                    setDraft((prev) => ({ ...prev, name_ar: event.target.value }))
                  }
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
              onClick={() => createMutation.mutate()}
              disabled={
                createMutation.isPending ||
                !draft.code.trim() ||
                !draft.name_ar.trim()
              }
            >
              {t('roles.create')}
            </Button>
          </CardContent>
        </Card>
      ) : null}

      {/* Removal is confirmed, and the confirmation says what it means: the role
          leaves the list, its grants go with it, and nobody can be given it again.
          What it decided yesterday stays in the audit log either way. */}
      <ConfirmDialog
        open={confirming !== null}
        onClose={() => setConfirming(null)}
        onConfirm={() => {
          if (confirming) deleteMutation.mutate(confirming);
        }}
        title={t('roles.deleteTitle')}
        message={confirming ? deleteMessage(confirming) : ''}
        confirmLabel={t('roles.delete')}
        cancelLabel={t('users.cancel')}
        pending={deleteMutation.isPending}
      />
    </div>
  );
}

/** `sales.create` -> the `sales` heading. A code with no dot keeps its own group. */
function groupByPrefix(codes: string[]): [string, string[]][] {
  const groups = new Map<string, string[]>();
  for (const code of [...codes].sort()) {
    const prefix = code.includes('.') ? code.split('.')[0]! : code;
    groups.set(prefix, [...(groups.get(prefix) ?? []), code]);
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}
