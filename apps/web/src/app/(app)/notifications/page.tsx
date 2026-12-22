'use client';

import { QueryState, Badge, Button, Card, CardContent, Select, Spinner } from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import Link from 'next/link';

import { renderAlertTemplate } from '@/lib/alert-message';
import {
  getUnreadCount,
  listInventoryBranches,
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  type NotificationRow,
} from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { formatApiErrorMessage, formatLoadErrorMessage, t } from '@/lib/i18n';
import { notificationDestination } from '@/lib/notification-destination';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { toast } from '@/lib/toast-store';
import { BranchReadFailed } from '@/components/branch-read-failed';
import { NoBranchState } from '@/components/no-branch-state';

/** Rows per page. The API caps a page at 100 and already returns `skip/limit/total`,
 * so the screen pages with what it is given: no second endpoint, and the total is the
 * server's count of the rows the filters match rather than the rows this page holds. */
const PAGE_SIZE = 20;

const PRIORITY_TONE: Record<NotificationRow['priority'], 'danger' | 'warning' | 'primary'> = {
  critical: 'danger',
  high: 'danger',
  medium: 'warning',
  low: 'primary',
};

/** The rule a delivered row came from.
 *
 * notification_service.create_from_alert builds `title_key` by replacing the
 * message prefix, so the rule key is the body key minus `alerts.msg.`. It is not
 * decoration: the renderer keys its counted nouns by rule, so a sentence whose
 * subject is counted («يوجد صنفان بمخزون بلا مكان مسجل») needs it to agree. The
 * alerts page passes it; this screen did not, which is how one message rendered
 * correct Arabic on one surface and «يوجد 2» on the other. */
function ruleKeyOf(row: NotificationRow): string {
  return row.body_key.startsWith('alerts.msg.') ? row.body_key.slice('alerts.msg.'.length) : '';
}

/** Render t(body_key) through the SHARED alert renderer: the API ships key +
 * params, never localized strings, and a param that is not user copy (a path, an
 * exception, an enum token) must not be printed on this surface either. The rule
 * lives in lib/alert-message.ts - one copy of it, not one per screen. */
function renderBody(row: NotificationRow): string {
  return renderAlertTemplate(t(row.body_key), row.params, ruleKeyOf(row));
}

/** Notification center (P3-M7) — the bell's destination. Unread rows carry
 * the primary-tinted edge; per-row and read-all marking are self-service on
 * VISIBLE rows (own + broadcast) behind notifications.view.
 *
 * Shows in_app rows ONLY: every critical alert fans out into in_app + desktop
 * + email delivery rows (same text, same timestamp), so listing all channels
 * renders each alert 3x. Desktop rows feed OS toasts, email rows are the
 * provider queue — neither belongs in the human-readable center. */
export default function NotificationsPage() {
  const queryClient = useQueryClient();

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  // The branch the user last worked in, not simply the first one in the list.
  const { branchId, selectBranch } = useSelectedBranch(branches);

  // THE PAGE IS PART OF THE QUERY KEY. Without it a page turn reads the previous page's
  // cached rows and «التالي» appears to do nothing.
  const [page, setPage] = useState(0);
  // A page number is meaningful only inside the list it was counted in: switching branch
  // while on page 7 of the old one would ask the new branch for rows it may not have.
  useEffect(() => {
    setPage(0);
  }, [branchId]);

  const listQuery = useQuery({
    queryKey: ['notifications', branchId, page],
    queryFn: () =>
      listNotifications({ branchId, channel: 'in_app', skip: page * PAGE_SIZE, limit: PAGE_SIZE }),
    enabled: !!branchId,
    refetchInterval: 30_000,
  });

  // THE COUNT IS A FACT, NOT A TALLY OF WHAT LOADED.
  //
  // The header used to count the rows it had fetched. That is a different
  // population from the one the reader believes it is: the list is the newest
  // page (the API caps a page at 100) of ONE branch, while the bell in the rail
  // is the server's roll-up across every branch the reader can see. Two
  // populations under one badge means a pharmacist can open the centre, mark a
  // branch read, and watch the bell keep a number with nothing unread on screen
  // to explain it - the button looks broken and the badge looks stale, and both
  // are telling the truth about different things.
  //
  // So the number is read from the endpoint that owns it, for the branch this
  // list is scoped to, and the roll-up is read from the same query the rail uses
  // (same key, one request) so the difference can be SAID rather than left for
  // the reader to notice.
  const branchUnreadQuery = useQuery({
    queryKey: ['notifications-unread', branchId],
    queryFn: () => getUnreadCount({ branchId }),
    enabled: !!branchId,
    refetchInterval: 30_000,
  });
  const rollupQuery = useQuery({
    queryKey: ['notifications-unread'],
    queryFn: () => getUnreadCount(),
    refetchInterval: 30_000,
  });

  const readMutation = useMutation({
    mutationFn: (id: string) => markNotificationRead({ branchId, notificationId: id }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notifications'] });
      queryClient.invalidateQueries({ queryKey: ['notifications-unread'] });
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });
  const readAllMutation = useMutation({
    mutationFn: () => markAllNotificationsRead({ branchId }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notifications'] });
      queryClient.invalidateQueries({ queryKey: ['notifications-unread'] });
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  if (branchesQuery.isError) {
    // A FAILED READ IS NOT AN EMPTY LIST. Without this the screen fell through to the branch
    // list's empty state and told the pharmacy it had no branch - over a database that did not
    // answer - and offered to create one. Only a successful empty read may say that.
    return (
      <BranchReadFailed
        error={branchesQuery.error}
        onRetry={() => void branchesQuery.refetch()}
        title={t('notifications.title')}
      />
    );
  }
  if (branches.length === 0) {
    // THE SCREEN KEEPS ITS NAME WHEN IT HAS NO BRANCH. Returning the state on its own left a centred
    // box with no title, and the shell's tab was the only thing naming the page; the heading stays in
    // the frame, the shape the prescriptions page uses on its failed-read path.
    return (
      <div className="mx-auto max-w-3xl space-y-6">
        <h1 className="text-2xl font-bold text-ink">{t('notifications.title')}</h1>
        <NoBranchState className="my-8" />
      </div>
    );
  }

  // Client-side guard too: older API builds ignore the channel param and
  // return all three delivery rows per alert.
  const rows = (listQuery.data?.notifications ?? []).filter((r) => r.channel === 'in_app');
  // While the count is in flight the list's own tally is the honest fallback: it
  // is the same population, one request behind, so the number never disappears
  // and never reads zero on a screen full of unread rows.
  const unreadCount = branchUnreadQuery.data?.unread ?? rows.filter((r) => !r.read_at).length;
  const elsewhere = Math.max(0, (rollupQuery.data?.unread ?? unreadCount) - unreadCount);
  // `total` counts the rows the filters match, not the page. A page of 20 against a
  // total of 240 is a screen that silently holds 220 notifications nobody can reach, and
  // a sentence saying so with nothing to press tells a reader there is more and then
  // stops them. So the set's size is stated AND the rest of it is reachable.
  const total = listQuery.data?.pagination.total ?? rows.length;
  const firstOnPage = rows.length === 0 ? 0 : page * PAGE_SIZE + 1;
  const lastOnPage = page * PAGE_SIZE + rows.length;
  const hasPrev = page > 0;
  const hasNext = lastOnPage < total;
  // ONE SENTENCE, TWO HALVES. The subject comes from formatLoadErrorMessage - this screen's own
  // knowledge, which the shared default cannot have because it serves every screen - and the
  // escalation names the person to tell. The composer returns the generic case without a full stop
  // (it is built to be a fragment after a label elsewhere), so the stop is normalised here rather
  // than baked into a dictionary line that other callers would inherit.
  const loadFailure = listQuery.error
    ? `${formatLoadErrorMessage(
        listQuery.error,
        t('notifications.list_subject'),
        t('common.load_failed'),
      ).replace(/\.$/, '')}. ${t('notifications.error_escalate')}`
    : '';

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink" data-notif-title="">
          <span>{t('notifications.title')}</span>
          {/* A literal space between the two runs: the count was an inline span
              with only a margin between it and the title, so the heading's
              accessible name read "الإشعاراتغير مقروء" - one word - while the
              screen showed two. */}{' '}
          {unreadCount > 0 && (
            <span
              className="ms-3 align-middle text-sm font-semibold text-primary-600 tabular-nums"
              data-notif-unread=""
              data-notif-unread-count={unreadCount}
            >
              {t('notifications.unread').replace('{count}', String(unreadCount))}
            </span>
          )}
          {/* A COUNT THAT COULD NOT BE READ SAYS SO, IN WORDS, AT EVERY WIDTH. The rail's unread pill
              used to render «؟» for this state - a riddle for a sighted touch user and, because the pill
              was aria-hidden, silence for a screen reader. The pill now shows a count or nothing, and
              this sentence is where a person finds out why the number is missing. */}
          {branchUnreadQuery.isError && (
            <span
              className="ms-3 align-middle text-sm font-medium text-ink-muted"
              data-notif-unread-unknown=""
            >
              {t('notifications.unread_unknown')}
            </span>
          )}
          {elsewhere > 0 && (
            <span
              className="ms-2 align-middle text-sm font-medium text-ink-muted tabular-nums"
              data-notif-elsewhere={elsewhere}
            >
              {t('notifications.elsewhere').replace('{count}', String(elsewhere))}
            </span>
          )}
        </h1>
        <div className="flex items-center gap-2">
          {/* NOT OFFERED ON A LIST THAT DID NOT LOAD. The count is a fact from its own
              endpoint, so it can be right while the rows are unreadable - and «تعليم الكل
              كمقروء» on that screen would clear notifications the reader never saw, from a
              page whose only visible sentence is that it could not read them. The control
              exists to act on a list you are looking at. */}
          {unreadCount > 0 && !listQuery.isError && (
            <Button
              variant="outline"
              size="sm"
              className="min-h-11"
              disabled={readAllMutation.isPending}
              onClick={() => readAllMutation.mutate()}
              data-notif-read-all=""
            >
              {t('notifications.read_all')}
            </Button>
          )}
          <Select
            value={branchId}
            onChange={(e) => selectBranch(e.target.value)}
            data-notif-branch={branchId}
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </Select>
        </div>
      </div>

      {/* THE PAGER, ABOVE THE LIST. At 390 the four rows fill the viewport, so a pager
          placed under them is a control nobody sees without scrolling - and a frame of
          this screen would show a screen with no pager at all. It sits above the rows for
          the same reason the count does: the reader learns the size of the set before
          reading it. THE PAGER. A notification centre is the one list a person goes looking in for
          the thing that happened last Tuesday, so the control that fits states the size
          of the set and lets them move through it - not a load-more that hides the total
          and not an infinite scroll with no end. Drawn only when there is more than one
          page: a pager over four rows is chrome. */}
      {/* THE RANGE LINE STAYS WHEN THE PAGER GOES. It is the only sentence that says how many
          rows this list holds, so hiding it on the screens where the number is small enough to
          matter would be the same defect as a caption that vanishes when the figure gets
          interesting. Only the two ways through the set need more than one page. */}
      {total > 0 && (
        <nav
          className="flex flex-wrap items-center justify-between gap-3 pt-2 md:justify-start md:gap-4"
          aria-label={t('notifications.pager_label')}
          data-notif-pager={total}
        >
          <p className="text-xs text-ink-muted tabular-nums" data-notif-range="">
            {t('notifications.range')
              .replace('{from}', String(firstOnPage))
              .replace('{to}', String(lastOnPage))
              .replace('{total}', String(total))}
          </p>
          <div className={total > PAGE_SIZE ? 'flex items-center gap-2' : 'hidden'}>
            <Button
              variant="outline"
              size="sm"
              className="min-h-11"
              disabled={!hasPrev}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              data-notif-prev=""
            >
              {t('notifications.prev')}
            </Button>
            <Button
              variant="outline"
              size="sm"
              className="min-h-11"
              disabled={!hasNext}
              onClick={() => setPage((p) => p + 1)}
              data-notif-next=""
            >
              {t('notifications.next')}
            </Button>
          </div>
        </nav>
      )}

      {/* ONE SENTENCE, TWO HALVES, AND BOTH ARE REQUIRED. formatLoadErrorMessage names the
          subject - which the shared default cannot, because it serves every screen - and the
          escalation clause names the person to tell. The first version of this fix named the
          subject and stopped there, which removed a duplicate instruction and the escalation with
          it; N5 caught it only after the assertion was changed from "at most once" to "exactly
          once", because an upper bound passes at zero. The clause is not the shared default
          re-worded: it is this screen's own, and it is the reason the default's tail could be
          left alone. */}
      <QueryState
        isLoading={listQuery.isLoading}
        isError={listQuery.isError}
        onRetry={() => void listQuery.refetch()}
        errorText={loadFailure}
        retryLabel={t('common.retry')}
        isEmpty={rows.length === 0}
        emptyText={t('notifications.empty')}
        emptyDescription={t('notifications.empty_desc')}
      >
        <div className="space-y-3">
          {rows.map((row) => (
            <Card
              key={row.id}
              data-notif-row={row.id}
              data-notif-read={row.read_at ? 'read' : 'unread'}
              className={row.read_at ? 'opacity-70' : 'border-primary-200 bg-primary-50/40'}
            >
              <CardContent className="flex flex-wrap items-center gap-3 pt-4">
                <Badge tone={PRIORITY_TONE[row.priority]} data-notif-severity={row.priority}>
                  {t(`notifications.priority_${row.priority}`)}
                </Badge>
                {/* THE BODY GETS A FLOOR. flex-1 with min-w-0 let the badge, the details link and
                    the mark-read button squeeze the sentence to one word per line at 390 - the card
                    stayed wide and the text became a vertical ribbon. A basis of 12rem forces the
                    row to wrap instead of the sentence to collapse.

                    AND THE LAST LINE GETS A FLOOR TOO. These sentences end on a value after a
                    label («... ومشاكل ملف الأختام: 1»), and a greedy line-breaker will happily put
                    that value alone on a line of its own - measured at 1440 as a 45px paragraph
                    where the sentence needs 22px, with a bare «1» sitting above the timestamp. It
                    reads as a stray number, not as the end of the sentence. text-pretty rebalances
                    the last line instead of orphaning it. */}
                <div className="min-w-0 flex-1 basis-48">
                  <p className="text-sm font-medium text-ink text-pretty" data-notif-body="">
                    {renderBody(row)}
                  </p>
                  <p className="text-xs text-ink-faint" data-notif-time="">
                    {formatDateTime(row.created_at)}
                  </p>
                </div>
                {/* THE WAY TO THE RECORD. Every rule has an entry in
                    lib/notification-destination.ts, and the entry is the screen
                    that holds the thing the sentence is about - a backup
                    condition belongs on the health screen that shows the last
                    job, not on the alert list that only repeats the sentence. */}
                {/* THE LINK IS THE ONLY ROUTE INTO THE RECORD, SO IT IS A TARGET.
                    Measured at 66x19 - the shortest control on the screen and the one
                    that matters most: a row that says something went wrong and then offers
                    a nineteen-pixel link to the proof is a row that tells a pharmacist and
                    then hides the evidence. min-h-11 makes it 44px tall without moving the
                    text off the row's centre line. */}
                <Link
                  href={notificationDestination(row.body_key)}
                  className="inline-flex min-h-11 items-center text-xs font-semibold text-primary-600 hover:underline"
                  data-notif-details={notificationDestination(row.body_key)}
                >
                  {t('notifications.view_details')}
                </Link>
                {!row.read_at && (
                  <Button
                    variant="outline"
                    size="sm"
                    className="min-h-11"
                    disabled={readMutation.isPending}
                    onClick={() => readMutation.mutate(row.id)}
                    data-notif-mark-read=""
                  >
                    {t('notifications.mark_read')}
                  </Button>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      </QueryState>
    </div>
  );
}
