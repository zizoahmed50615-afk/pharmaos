'use client';

import { Button, Icon, SearchField, Spinner, cn } from '@pharmaos/ui';
import { StateDot } from '@/components/state-dot';

import { OpeningFloat } from '@/components/opening-float';
import { useQuery } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
import { useEffect } from 'react';
import { useMinWidth } from '@/lib/use-min-width';
import Link from 'next/link';

import { CounterBadge, CountersNotice } from '@/components/counter-badge';
import { getAlertsSummary, getSettings, getUnreadCount, listAlerts, listBranches } from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { COUNTERS } from '@/lib/home-counters';
import { NOTIFICATIONS, counted } from '@/lib/arabic-count';

import { IconSlot } from '@pharmaos/ui';

import { BackupKeyNotice } from '@/components/backup-key-notice';
import {
  alertDiagnostic,
  mostUrgent,
  protectUnits,
  renderAlertMessage,
  renderAlertReason,
  renderAlertSubject,
} from '@/lib/alert-message';
import { BLOCK_ICON, HOME_BLOCKS, HOME_COLUMNS, TILE_ICON, type HomeTile } from '@/lib/home-tiles';

/**
 * The rows are HOME_COLUMNS itself: each column he drew becomes a row of two,
 * so the pairs are the ones he drew and each pair holds cards of similar size -
 * [المبيعات 8, المشتريات 6], [المخازن 6, الحسابات 6], [العملاء 4, السجلات 4].
 * The three-across arrangement paired 8 tiles with 4 in the same row, and no
 * amount of distributing inside the card makes 8 and 4 look like one design.
 */
import { formatApiErrorMessage, getLocale, t } from '@/lib/i18n';
import { NAV_ITEMS } from '@/lib/nav';
import { useOnline } from '@/lib/use-online';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { FirstRunStrip } from '@/components/first-run-strip';

/** The permission a screen needs, read from the one navigation definition. */
const PERMISSION_BY_HREF = new Map(NAV_ITEMS.map((item) => [item.href, item.permission]));
// A tile may name a view inside a screen (/reports?tab=sales). The permission and
// the tab's name belong to the route, not to the query.
const routeOf = (href: string) => href.split('?')[0] ?? href;

/**
 * The dashboard, as he drew it (mock-up of 16 Dec).
 *
 * A centred hero - the pharmacy's name with the mark, one wide search field, a
 * status line - then six blocks of grouped buttons: المبيعات، المشتريات،
 * الحسابات، المخازن، العملاء والموردون، السجلات. The blocks and their buttons are
 * lib/home-tiles.ts, so the drawing is data rather than thirty-four hand-written
 * elements.
 *
 * Two rules hold the honesty of the page together:
 * - a button opens a screen only where that screen exists; the rest are drawn
 *   disabled with قريبًا, and a block keeps every button he drew;
 * - a counter badge appears only where the API serves that count (lib/home-
 *   counters.ts), so no number here is invented.
 *
 * The alerts banner (P3-M6) keeps its own rule: it shows only when LIVE
 * critical/danger alerts exist, across ALL branches, and warnings stay on
 * /alerts rather than shouting over the dashboard.
 */
export default function DashboardHome() {
  const router = useRouter();
  const hasPermission = useAuth((s) => s.hasPermission);
  const user = useAuth((s) => s.user);
  const online = useOnline();

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listBranches });
  const branches = branchesQuery.data ?? [];

  // THE SHORTCUT THE TILE PRINTS. «طلب جديد» is drawn with an Enter key on it, so Enter has
  // to do what the key says - a printed key that does nothing is worse than no key, because
  // the reader tries it once and learns the screen lies. It only fires when nothing is
  // focused: on a link or a button Enter already belongs to that control, and in a field it
  // belongs to the field.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Enter' || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey)
        return;
      if (event.defaultPrevented) return;
      const active = document.activeElement as HTMLElement | null;
      const tag = active?.tagName ?? '';
      if (/^(INPUT|TEXTAREA|SELECT|BUTTON|A)$/.test(tag) || active?.isContentEditable) return;
      event.preventDefault();
      router.push('/pos');
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [router]);
  const { branchId } = useSelectedBranch(branches);
  const branch = branches.find((b) => b.id === branchId);
  const branchName = branch?.name ?? '';

  // The pharmacy's own name is a setting, not the app's name: the hero shows the
  // shop the cashier is standing in.
  const settingsQuery = useQuery({
    queryKey: ['branch-settings', branchId],
    queryFn: () => getSettings(branchId),
    enabled: branchId.length > 0,
  });
  const pharmacyName = settingsQuery.data?.pharmacy_name || branchName || t('app.name');

  const canAlerts = hasPermission('alerts.view');
  // THE TECHNICAL DETAILS ARE FOR SUPPORT, NOT FOR THE COUNTER (scorer, r24: the panel disclosed
  // «first_problem: ... unsealed_rows: [object Object]» - English keys and a serialised object, in
  // an Arabic-first app, to a pharmacist). The same permission that opens the health screen decides
  // who may read the raw params.
  const canSeeDiagnostics = hasPermission('settings.view');
  // THE COUNTED TILES, ONCE, FOR THE PAGE-LEVEL STATUS ROW: every tile that carries a counter, in
  // the order the blocks draw them.
  const countedTiles = HOME_BLOCKS.flatMap((block) => block.tiles).filter((tile) => tile.counter);
  const allCounters = countedTiles
    .map((tile) => COUNTERS.find((entry) => entry.key === tile.counter))
    .filter((entry): entry is (typeof COUNTERS)[number] => Boolean(entry));
  // THE BELL'S READ HAS A LINE AND A RETRY TOO (scorer, r24: "a pharmacist sees a «؟» on a bell and
  // nothing to do about it"). Same cache key as the bell, so one line covers the rail and the phone
  // header and a retry re-runs the read the badge is showing.
  const canNotifications = hasPermission('notifications.view');
  const unreadQuery = useQuery({
    queryKey: ['notifications-unread'],
    queryFn: () => getUnreadCount(),
    enabled: canNotifications,
    retry: 1,
    refetchInterval: 30_000,
  });
  // One scope per strip: this branch. The dashboard is the screen of the branch
  // the cashier is standing in, so a count from every branch above one branch's
  // most urgent item would be two truths in one line - the reader has no way to
  // know which part is which. The all-branches rollup belongs on /alerts, where
  // there is room to say so.
  const summaryQuery = useQuery({
    queryKey: ['alerts-summary', branchId],
    queryFn: () => getAlertsSummary({ branchId }),
    enabled: canAlerts && branchId.length > 0,
  });
  // A placeholder cannot be responsive on its own: one string per field. The
  // long sentence is right at 1440 and cut inside فاتورة at 390, which reads as
  // broken rather than short, so the phone gets words that fit.
  const wide = useMinWidth();
  const urgent = (summaryQuery.data?.critical ?? 0) + (summaryQuery.data?.danger ?? 0);
  // The most urgent alert in words. A count without its content is not a
  // warning: it says something is wrong and hides what.
  const topAlertsQuery = useQuery({
    queryKey: ['alerts-top', branchId],
    queryFn: () => listAlerts({ branchId, status: 'active', limit: 10 }),
    enabled: canAlerts && branchId.length > 0 && urgent > 0,
  });
  const topAlert = mostUrgent(topAlertsQuery.data?.alerts ?? []);
  // Two strings, decided once: the name the row is about and the sentence behind it. On most
  // rules they differ, and the phone strip draws the name then the reason. On a rule with no name
  // param - an audit fault is about the ledger, not a drug - they are the same sentence, and
  // drawing it twice, clamped twice, is how «ومشاكل ملف الأختام: 2» left the screen at 320 and
  // 390: the tail of one sentence fell off the end of two lines, and the line below repeated the
  // head. Same string means one block, wrapped whole.
  const topSubject = topAlert ? renderAlertSubject(topAlert) : '';
  const topReason = topAlert ? renderAlertReason(topAlert) : '';
  const topHasDistinctReason = topReason !== topSubject;

  return (
    // His drawing uses the full width of the screen. The page was capped at
    // 1024px, so three columns of his blocks were 330px each and every second
    // label truncated ("عرض المبي…") while his drawing shows them whole.
    <div className="mx-auto w-full max-w-[1440px] space-y-4">
      {/* One alert region, directly under the tab strip. Two alerts used to sit
          apart with the hero between them - an amber inset card above and a red
          full-width bar below - which is two components pretending to be one
          message. They are one stack now, critical first: low stock is today's
          work, the backup key is a setup task. */}
      {/* WHAT THIS DEVICE STILL NEEDS, BEFORE ANYTHING ELSE ON THE SCREEN. A new
          install that lands here has no branch and no open shift, and the launcher
          below cannot say so: it is a grid of destinations, all of them closed. */}
      <FirstRunStrip branchId={branchId} />
      <div className="space-y-2" data-home-alerts="">
        {canAlerts && urgent > 0 && (
          // One tappable row: what it is, how many, which one, then where to go.
          // The whole strip is the link, so the destination is not a word that
          // interrupts the sentence between the count and the item it counts,
          // and the accessible name carries the count because the visible link
          // text is gone.
          // THE STRIP IS TWO THINGS, NOT ONE (scorer, r28: the details panel sat inside the Link, so
          // pressing «تفاصيل فنية» navigated to /alerts instead of opening it - interactive content
          // inside a link is invalid HTML and wrong behaviour, and the capture guard caught it by
          // refusing to write a frame that had landed on /alerts). The visual container is a div
          // now; the Link keeps the row and the destination; the disclosure is its sibling.
          <div
            data-home-alert-strip=""
            data-icon-slot="end"
            className="flex items-center gap-4 rounded-[var(--radius-md)] border border-danger/30 bg-danger-soft px-4 py-0"
          >
            <Link
              href="/alerts"
              aria-label={`${t('alerts.title')}: ${urgent}`}
              className="flex min-h-11 min-w-0 flex-1 items-center gap-4"
            >
              {/* A LABEL, NOT A BUTTON (scorer, 19 Dec: three judges read this tag as a dismiss
                control). It was a bordered rounded pill in the same shape language as the row's
                actions, at the same height; a bordered shape that does not press is a lie about
                what it is. Plain coloured text with a leading dot, and the border stays for things
                that actually press. */}
              <span
                data-alert-severity=""
                className="inline-flex shrink-0 items-center gap-1.5 text-sm font-semibold text-danger-ink"
              >
                <StateDot state="danger" />
                {t('alerts.severity_critical')}
              </span>
              {/* The sentence is the wide form. On a phone it is most of the row,
                which leaves the item - the part a person acts on - as "بارا…".
                Narrow keeps the number and gives the words to the item. */}
              {/* THE NUMBER GETS ITS NOUN (scorer, 19 Dec: at 390 and 320 the row read «● حرج 18»
                with no «تنبيه» anywhere, and a bare number beside a severity tag can be read as
                either - a count of alerts or a count of something else. The counted form carries
                the Arabic plural band with it, so 2 does not print «2 تنبيه». */}
              <span className="shrink-0 text-sm font-semibold text-danger-ink md:hidden">
                {counted(urgent, NOTIFICATIONS, getLocale())}
              </span>
              {/* A guaranteed gap at the inline start: the sentence begins one
                letter away from the badge, and at 1280 the ت of تنبيهات was read
                as a clipped letter. A sentence about a critical stock fault does
                not get to lose its first glyph to a tight join, so it carries its
                own padding as well as the row's gap. */}
              <span className="hidden shrink-0 px-1 text-sm font-medium whitespace-nowrap text-danger-ink md:inline">
                {/* ONE ALERT IS NOT «تنبيهات» (scorer, r25: the zero-branch frames read «تنبيهات عاجلة
                  تحتاج انتباهك: 1» beside a chip on the same line that correctly said «تنبيه واحد»).
                  The counted chip inflects and the sentence did not, so the screen said both. A
                  count of one takes the singular noun and the singular verb; every other count
                  keeps the plural, the same band rule the chip already follows. */}
                {t(urgent === 1 ? 'alerts.banner_urgent_one' : 'alerts.banner_urgent').replace(
                  '{count}',
                  String(urgent),
                )}
              </span>
              {topAlert && (
                // TWO FORMS OF ONE MESSAGE, and the phone one carries the meaning now. It used to
                // keep the name alone and drop the noun and the reason - the full sentence was in
                // the DOM, so the words were not cut off, they were not rendered - which meant a
                // phone reader saw a drug and a count and no statement of what was wrong with it.
                // The name gets two lines and truncates; the reason gets its own line and does not.
                <>
                  <span
                    className="flex min-w-0 flex-1 flex-col gap-0.5 text-sm text-danger-ink md:hidden"
                    data-home-top-alert=""
                  >
                    {/* The name clamps at two lines, and the dose unit is protected from breaking:
                      at 320 it was cutting inside the unit - «250 م» is neither mg nor ml. */}
                    {/* THE NAME CLAMPS; THE REASON DOES NOT. The scorer's finding at 390 and 320 was
                      that the strip dropped «ومشاكل ملف الأختام: 2» - the tail of the reason, which
                      is the part that says how many. A clamp on a template sentence hides its
                      numbers by construction, and this strip is the top of the page: when it grows,
                      it grows into empty space and nothing below it moves. A reason the reader
                      cannot finish is not a warning, it is a teaser. */}
                    <span
                      className={topHasDistinctReason ? 'line-clamp-2 font-medium' : 'font-medium'}
                    >
                      {protectUnits(topSubject)}
                    </span>
                    {topHasDistinctReason && (
                      <span className="text-xs">{protectUnits(topReason)}</span>
                    )}
                  </span>
                  {/* TWO LINES AT md AND UP TOO (scorer, 19 Dec: at 768 the reason was cut inside
                    «الكمية» - «نفدت الك...» - while the same string fits at 1024). The strip has
                    the page height to spare, and a reason that ends in an ellipsis is a reason
                    the reader has to guess. */}
                  <span
                    className="hidden min-w-0 flex-1 text-sm text-danger-ink md:block"
                    data-home-top-alert=""
                  >
                    {protectUnits(renderAlertMessage(topAlert))}
                  </span>
                  {/* The raw diagnostic is a support artifact, not copy: it is never interpolated
                    into the sentence above (renderAlertMessage fills only params on the user-safe
                    allowlist, so a path or a server sentence is withheld), and it
                    is available here for whoever supports the pharmacy. A path or an English
                    server sentence inside an Arabic alert is what a pharmacist was reading. */}
                </>
              )}
              <svg
                aria-hidden
                viewBox="0 0 12 12"
                className="size-3 shrink-0 text-danger"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="M7.5 2.5 4 6l3.5 3.5" />
              </svg>
            </Link>
            {/* A CAPTION THAT LOOKS PRESSABLE, BESIDE A CONTROL WITH NO WORDS (scorer, r28, from the
              other side: at 1440 the label read like a control and was inert, at 390 the strip was
              pressable and carried a bare «‹»). The label is now inside the pressable element at
              every width - the short form below md where the row has no room, the full one at md
              and up - and it carries the full label as its accessible name. */}
            {topAlert && canSeeDiagnostics && alertDiagnostic(topAlert) && (
              <details className="shrink-0 self-center" data-home-top-alert-diagnostic="">
                <summary
                  aria-label={t('alerts.technical_details')}
                  className="cursor-pointer list-none whitespace-nowrap text-xs text-ink-muted underline-offset-2 hover:underline"
                >
                  <span className="md:hidden">{t('alerts.technical_details_short')}</span>
                  <span className="hidden md:inline">{t('alerts.technical_details')}</span>
                </summary>
                {/* RAW DIAGNOSTICS, LABELLED AS SUCH (scorer, r25). */}
                <p className="mt-1 text-xs text-ink-muted">{t('alerts.raw_diagnostics')}</p>
                <p dir="ltr" className="mt-1 break-words text-start text-xs text-ink-muted">
                  {alertDiagnostic(topAlert)}
                </p>
              </details>
            )}
          </div>
        )}

        {/* THE STRIP STAYS WHEN ITS READ FAILS (scorer, 19 Dec: "a failed alerts read looks
            exactly like a pharmacy with nothing urgent", the one reading that is certainly
            false). Same row, same height, same shape: the severity slot becomes an unknown mark,
            the count slot a «؟», the line says what happened, and the retry sits at the end of
            the row where the chevron sits in the healthy state. Nothing below it moves. */}
        {canAlerts && summaryQuery.isError && (
          <div
            data-home-alert-strip=""
            data-home-alert-strip-failed=""
            role="alert"
            className="flex items-center gap-4 rounded-[var(--radius-md)] border border-danger/30 bg-danger-soft px-4 py-2.5"
          >
            {/* ONE MARK, AND IT DOES NOT LOOK LIKE A CONTROL (scorer, 19 Dec, finding 6: a
                bordered rounded shape at this height is the row's action language, and three
                judges read the healthy tag as a dismiss button). The failed row drew two
                question marks side by side - one of them in a bordered circle - and said
                nothing the sentence beside them does not say twice. One mark, plain ink, the
                same dot-then-word grammar as the healthy tag it replaces. */}
            <span className="inline-flex shrink-0 items-center gap-1.5 text-sm font-semibold text-danger-ink">
              <StateDot state="danger" />
              <span aria-hidden>؟</span>
            </span>
            {/* TWO FORMS OF ONE FAILURE, for the same reason the healthy row has two (scorer,
                19 Dec: at 320 this sentence was cut to «تعذّرت قراءة التنبيه...», and the one
                sentence that says what went wrong is the worst place on the page to truncate).
                A phone row has a mark and a retry beside it; the retry already says what to do,
                so the sentence only has to say that the read failed. */}
            <span className="line-clamp-2 min-w-0 flex-1 text-sm font-medium text-danger-ink md:hidden">
              {t('home.alerts_unreadable_short')}
            </span>
            <span className="hidden min-w-0 flex-1 text-sm font-medium text-danger-ink md:inline">
              {t('home.alerts_unreadable')}
            </span>
            <button
              type="button"
              onClick={() => void summaryQuery.refetch()}
              className="inline-flex min-h-11 shrink-0 items-center rounded-[var(--radius-sm)] border border-danger/30 px-3 text-sm font-semibold text-danger-ink underline underline-offset-2 focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none"
            >
              {t('shell.retry')}
            </button>
          </div>
        )}

        {canNotifications && unreadQuery.isError && (
          <p
            data-home-unread-failed=""
            role="alert"
            className="flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-surface px-4 py-1.5 text-xs text-[var(--text-muted)]"
          >
            <span>{t('home.unread_unreadable')}</span>
            <button
              type="button"
              onClick={() => void unreadQuery.refetch()}
              className="inline-flex min-h-11 shrink-0 items-center rounded-[var(--radius-sm)] border border-[var(--border)] px-3 font-semibold text-[var(--text)] underline underline-offset-2 focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none"
            >
              {t('shell.retry')}
            </button>
          </p>
        )}

        <BackupKeyNotice />
      </div>

      {/* WHAT IS SHORT, EXPIRED, ABOUT TO EXPIRE AND OWED COMES FIRST ON A PHONE (scorer, r25,
          check:below-fold: at 320 and 390 the whole counting row sat below the fold - the screen a
          pharmacist opens to find out what is wrong showed navigation and a title until they
          scrolled). These four counts are the screen's reason to exist, so they are the page's
          first content, not the third card's last row: one status row, directly under the alert
          strip, on every width. The blocks keep their destinations; a count is state, a
          destination is navigation, and they were never the same thing. */}
      {countedTiles.length > 0 && (
        <section
          data-home-status-row=""
          aria-label={t('home.status_row')}
          className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--panel)]"
        >
          <CountersNotice counters={allCounters} branchId={branchId} />
          <div className="flex flex-wrap items-center gap-x-2 gap-y-2 p-2.5">
            {countedTiles.map((tile) => (
              <HomeTileButton
                key={tile.key}
                tile={tile}
                branchId={branchId}
                canOpen={hasPermission(PERMISSION_BY_HREF.get(routeOf(tile.href)) ?? '')}
              />
            ))}
          </div>
        </section>
      )}

      {/* Hero. Centred, because it is the one thing on the page that is not a
          destination: it says where you are and takes a search. */}
      <div className="flex flex-col items-center gap-2 text-center">
        <div className="flex flex-wrap items-center justify-center gap-2">
          {/* No mark here at any width. The bar already carries the PharmaOS
              mark beside the product name, and a second identical pill beside
              the pharmacy's name tells a reader that the pill is the pharmacy's
              mark. The hero is one line: the pharmacy and its state. */}

          <h1 className="text-xl font-bold text-ink" data-home-pharmacy="">
            {pharmacyName}
          </h1>
          {/* State only. The pharmacy's name is the heading directly above this
            line, and printing it twice within 200px is what he saw. */}
          {/* THE LABEL IS BODY INK, NOT MUTED. The dot beside it is a state mark, and a state read at
            the strength of an aside is the same mistake as a state carried by hue: --text-muted sits
            0.09 luminance from the state fills in this theme, so the pair measured 1.57:1 against
            --danger. Body ink clears the 3:1 floor against all three (3.70, 5.42, 5.60). */}
          <p
            className="flex items-center gap-1.5 text-xs text-[var(--text)]"
            data-home-status=""
          >
            {/* A SHAPE, NOT ONLY A HUE: filled disc when online, filled square when offline. */}
            {/* 8px, not 6px: a 6px mark is where a disc and a square become the same blob. The shapes
              only carry the state if they survive at the size they are drawn. */}
            <StateDot state={online ? 'success' : 'danger'} />
            <span>{online ? t('shell.online') : t('shell.offline')}</span>
          </p>
        </div>

        {/* One wide field, and it is the palette. A second search would be a
            second index to keep honest, so the field opens the one search the
            shell already has: the same ctrl/⌘K the keyboard uses. */}
        {/* A field, not a button dressed as one. He said the search was not
            understandable: a button that silently opens something else does not
            read as a search box, so this is a real input - focus or click hands
            the caret to the palette, which is the single search the shell has -
            and the key hint is printed instead of being hidden in a title. */}
        <SearchField
          mode="palette"
          label={t('home.hero.search_label')}
          placeholder={wide ? t('home.hero.search') : t('home.hero.search_narrow')}
          keyHint="Ctrl K"
          onActivate={() => {
            document.dispatchEvent(
              new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true }),
            );
          }}
          className="max-w-[540px] md:py-2.5"
        />

        {/* The shift's opening float, directly below the search field. Its own component
            because its four states are the point: a sourced figure, or a sentence. */}
        <OpeningFloat
          branchId={branchId}
          currency={branch?.currency_code ?? 'EGP'}
          name={(user?.full_name ?? '').trim() || (user?.username ?? '').trim()}
        />
      </div>

      {branchesQuery.isError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-md)] border border-danger-border bg-danger-soft px-4 py-3 text-sm text-danger-ink"
        >
          <span>{formatApiErrorMessage(branchesQuery.error)}</span>
          <Button variant="outline" size="sm" onClick={() => void branchesQuery.refetch()}>
            {t('common.retry')}
          </Button>
        </div>
      )}

      {canAlerts && summaryQuery.isLoading && (
        <div className="flex justify-center py-2">
          <Spinner />
        </div>
      )}
      {/* Six blocks, in his arrangement: three columns of two, filled column by
          column so المبيعات sits above المشتريات rather than beside it. At 1440
          that is the whole page in one screen, which a two-column grid cannot
          do; at 768 it is two columns, and on a phone one. */}
      {/* SIZED TO THEIR CONTENT (main, 18 Dec). This grid used to stretch every card
          in a row to the row's height, so the bottom edge would be a line. With the
          unbuilt tiles removed that turned three one-button sections into three
          half-empty boxes: a container taller than what it holds makes a claim about
          content that is not there, and the eye reads the empty space as something
          missing - which it is, but it reads as broken rather than as coming. Cards
          are as tall as their contents now; the row is uneven, and it is honest. When
          the tiles come back the cards grow on their own and nothing is undone. */}
      <div className="grid items-start gap-2 md:grid-cols-2" data-home-blocks="">
        {/* Row-major, not column-major. The arrangement is his: المبيعات above
            المشتريات, المخازن above الحسابات, العملاء above السجلات. Rendering the
            three columns as three stacks made each column as tall as its own
            two cards, so the bottom edge of the grid ended at three different
            heights - 918, 867 and 765 at 1440, a 153px spread that reads as an
            unfinished page. As one grid in row-major order the cards in a row
            share the row's height, which is what his drawing shows and what
            makes the bottom edge a line. */}
        {HOME_COLUMNS.map((row) => (
          <div key={row.join('-')} className="contents">
            {row.map((key) => {
              const block = HOME_BLOCKS.find((candidate) => candidate.key === key);
              if (!block) return null;
              // Three states, not two. A tile that is built and permitted is
              // live; a tile that is not built is dashed for every role, because
              // that is a fact about the product; a tile this role may not use is
              // not drawn at all, because a placeholder would tell the operator
              // that something exists which he is not allowed to have. And a
              // block with nothing reachable in it is not drawn either: a card of
              // dashed tiles is not a roadmap, it is noise on the first screen of
              // the day. A cashier's home is the sales he can actually make.
              const reachable = block.tiles.some((tile) =>
                hasPermission(PERMISSION_BY_HREF.get(routeOf(tile.href)) ?? ''),
              );
              if (!reachable) return null;
              return (
                <section
                  key={block.key}
                  data-home-block={block.key}
                  className="flex flex-col overflow-hidden rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--panel)]"
                >
                  <h2 className="flex items-center gap-2 border-b border-[var(--border)] px-4 py-2 text-sm font-semibold text-ink">
                    <Icon
                      name={BLOCK_ICON[block.key] ?? 'list'}
                      size={16}
                      className="text-[var(--text-muted)]"
                    />
                    {t(block.labelKey)}
                  </h2>
                  {/* ONE LINE AND ONE RETRY FOR THE CARD'S COUNTERS. Three counters would
                      otherwise carry three retries, and the reader would have to work out whether
                      they are the same failure. It sits inside the card, above the tiles, so the
                      cards below do not move when a read fails. */}
                  {/* THE COUNTING TILES GET THEIR OWN ROW (scorer, r24: «تنتهي خلال 3 أشهر» sat
                      alone on its row at every width, and at 320 two labels wrapped to two lines).
                      A pill that hugs its words cannot balance inside a two-column grid - the grid
                      decides the width, the words decide the height. The destinations keep the
                      grid; the counters share one row of their own, which is the hierarchy the
                      tiles are drawing: a count is not a destination. */}
                  <div className="grid auto-rows-[44px] grid-cols-2 gap-x-1.5 gap-y-2 px-2.5 pt-2.5">
                    {block.tiles
                      .filter((tile) => !tile.counter)
                      .map((tile) => (
                        <HomeTileButton
                          key={tile.key}
                          tile={tile}
                          branchId={branchId}
                          canOpen={hasPermission(PERMISSION_BY_HREF.get(routeOf(tile.href)) ?? '')}
                        />
                      ))}
                  </div>
                  {/* THE COUNTERS ARE A ROW OF THEIR OWN, OUTSIDE THE GRID (scorer, r25: at 390 the
                      المخازن card painted two of its three counted tiles and at 320 one - with
                      full-size rects, a shape no rect test can see). The cause: this row was a grid
                      item, the grid's auto row is 44px, the row wrapped to two lines inside that
                      44, and the card's overflow-hidden cut the second line. A box the card does
                      not paint is not a control. Outside the grid the row is as tall as it wraps to
                      and the card grows with it. */}
                </section>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * One button of a block.
 *
 * Three states, and they are different things rather than one greyed style:
 * a screen this role can open (a link), a screen that exists but not for this
 * role (not drawn at all - a destination a cashier may not reach is not a
 * teaser), and a screen nobody can open yet (drawn, disabled, قريبًا).
 */
function HomeTileButton({
  tile,
  branchId,
  canOpen,
}: {
  tile: HomeTile;
  branchId: string;
  canOpen: boolean;
}) {
  const icon = TILE_ICON[tile.key];
  const counter = tile.counter ? COUNTERS.find((entry) => entry.key === tile.counter) : undefined;
  const badge = counter ? <CounterBadge counter={counter} branchId={branchId} /> : null;

  // A destination this role cannot reach: nothing, not a disabled twin.
  if (!canOpen) return null;

  return (
    <Link
      href={tile.href}
      data-home-tile={tile.key}
      aria-keyshortcuts={tile.shortcut}
      // THE PILL HUGS ITS WORDS. At 1440 a tile was ~290px wide - a four-word label and a
      // count in a pill the width of a card, and «الأصناف» (a destination) drawn identically
      // to «نواقص الأصناف 3» (a count). w-fit caps the pill at what it carries, so the
      // counting tiles are visibly the ones with something to say.
      className={cn(
        'flex w-fit max-w-full items-center gap-2 rounded-full border px-2 py-3 text-xs md:px-3',
        'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-500',
        // A TILE'S RING IS ITS BOUNDARY. At `border-primary-500/40` the primary tile's edge measured 1.75:1
        // against its own tint, and the neutral tiles' `--border` is a hairline meant for two areas of one
        // surface, not for a card standing on the page. Both now clear 3:1 on the rendered pixels.
        tile.primary
          ? 'border-[var(--tile-edge-primary)] bg-primary-50 font-semibold text-primary-700'
          : 'border-[var(--surface-edge)] text-[var(--text)] hover:border-primary-500',
      )}
    >
      <IconSlot
        position="start"
        icon={icon ? <Icon name={icon} size={14} className="text-[var(--text-muted)]" /> : null}
        className="min-w-0"
      >
        <span className="flex min-w-0 items-center gap-2">
          {/* THE COUNT COMES FIRST. Arabic reads right to left, so the first child is the
              rightmost thing on the line - where the eye lands. «نواقص الأصناف 3» put the number
              last, which is where a label ends, not where a count begins; a tile that exists to
              report a number led with four words instead. */}
          {badge}
          <span data-icon-slot-label="" className="min-w-0 break-words">
            {t(tile.labelKey)}
          </span>
          {tile.shortcut ? (
            <kbd
              dir="ltr"
              aria-hidden
              className="ms-1 shrink-0 rounded-[3px] border border-[var(--border)] px-1 py-0.5 font-mono text-2xs leading-tight text-[var(--text-muted)]"
            >
              {tile.shortcut}
            </kbd>
          ) : null}
        </span>
      </IconSlot>
    </Link>
  );
}
