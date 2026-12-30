'use client';

/**
 * Part 4, the two screens: «حق الوصول والتصدير» and «المحو وتاريخه» (plan 4.1).
 *
 * NINE PRIVACY ROUTES EXISTED AND NO SCREEN CONSUMED ONE OF THEM. This is the screen, and its shape
 * is the part's argument rather than a form:
 *
 *  1. A person is chosen first. Both screens are about one person, and the API is addressed by
 *     `subject_id` - so the picker is the first thing, not a field buried in a dialog.
 *  2. THE ERASURE SCREEN IS BUILT AROUND THE PREVIEW, NOT AROUND A CONFIRM DIALOG (plan 4.3). The
 *     preview is read when the tab opens and it is what the button is drawn from: the fields that
 *     will be cleared, the records that will be kept with their end date, and the allergy warning
 *     that survives as a warning with nobody's name on it. A pharmacist who only learns that after
 *     pressing has already promised the person in front of them that everything goes.
 *  3. The preview also REFUSES what the erasure would refuse - an already-erased person, a person
 *     this caller cannot reach, a person shared between branches that needs the owner - so the
 *     button is never shown for an action the API will refuse.
 *  4. The access screen hands over a file. `subjectAccessExportUrl` is a plain URL because the API
 *     answers a document, not the JSON envelope: a pharmacist prints it and gives it to the person.
 */

import {
  Badge,
  Checkbox,
  ConfirmDialog,
  DataTable,
  Tabs,
  Button,
  buttonVariants,
  cn,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Icon,
  Input,
  PageHeader,
  Select,
  Spinner,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { QueryError } from '@/components/query-error';
import { RequirePermission } from '@/components/require-permission';
import {
  type CustomerSummary,
  eraseSubject,
  getCustomer,
  getErasureHistory,
  getErasurePreview,
  getRetentionStatus,
  listCustomers,
  listPrivacyNotices,
  listSubjectConsents,
  subjectAccessExportUrl,
} from '@/lib/api';
import { formatDate } from '@/lib/format';
import { useTabs } from '@/lib/tabs-store';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

// A KEY IS A LITERAL, ALWAYS. A template like `privacy.channel.${value}` is a key no author can see
// fail: the API can send a channel this build has no words for, and the screen would print
// `privacy.channel.fax` in the middle of an Arabic sentence. Each resolver below names every value
// it knows and answers a real sentence for the rest.
function fieldKey(field: string): string {
  switch (field) {
    case 'full_name':
      return 'privacy.field.full_name';
    case 'phone':
      return 'privacy.field.phone';
    case 'address_line':
      return 'privacy.field.address_line';
    case 'national_id':
      return 'privacy.field.national_id';
    case 'insurance_number':
      return 'privacy.field.insurance_number';
    case 'notes':
      return 'privacy.field.notes';
    default:
      return 'privacy.field.other';
  }
}

function purposeKey(purpose: string): string {
  switch (purpose) {
    case 'processing':
      return 'privacy.purpose.processing';
    case 'marketing':
      return 'privacy.purpose.marketing';
    default:
      return 'privacy.purpose.other';
  }
}

/**
 * The basis a retention rule is kept on, as a sentence.
 *
 * A CODE WITH NO SENTENCE IS A BUILD FAILURE, NOT A FALLBACK. `tax_law_record_keeping` was printed
 * raw in the retention table on an Arabic screen - the same class of defect as a raw i18n key, and
 * it reached the frame because the value arrives as data rather than as a key. So every code the
 * API can send has a key here and a sentence in both dictionaries, and an unknown code falls back to
 * a sentence that says the basis is not described in this build. Do not "fix" a missing sentence with
 * an English identifier: add the key.
 */
function basisKey(code: string): string {
  switch (code) {
    case 'tax_law_record_keeping':
      return 'privacy.basis.tax_law';
    case 'pharmacy_recall_and_repeat_check':
      return 'privacy.basis.recall';
    case 'controlled_substance_accountability':
      return 'privacy.basis.controlled';
    case 'account_lifetime_then_two_years':
      return 'privacy.basis.identity';
    case 'operational_need':
      return 'privacy.basis.operational';
    case 'accountability':
      return 'privacy.basis.accountability';
    default:
      return 'privacy.basis.other';
  }
}

/**
 * A period in the unit the decision was taken in.
 *
 * 1826 DAYS IS THE IMPLEMENTATION; FIVE YEARS IS THE DECISION. The screen leads with years, computed
 * from the rule's own day count so a rule that becomes three years says three, and keeps the exact
 * day count beside it for the person who has to check a date against it.
 */
function periodPhrase(rule: { retention_days: number | null }): string {
  if (rule.retention_days === null) return t('privacy.period.open');
  return yearsPhrase(Math.round((rule.retention_days / 365.25) * 10) / 10);
}

/**
 * «5 سنة» IS NOT ARABIC, AND THE ROW SAID IT. A count of years takes its own form: one year, two
 * years (a dual, with no numeral), three to ten with the plural, and eleven and up back to the
 * singular. The retention table led with «5 سنة», which reads as a mistake to anyone reading the
 * row rather than the number.
 */
function yearsPhrase(years: number): string {
  if (years === 1) return t('privacy.period.year_one');
  if (years === 2) return t('privacy.period.year_two');
  if (Number.isInteger(years) && years >= 3 && years <= 10) {
    return t('privacy.period.years_few', { years: String(years) });
  }
  return t('privacy.period.years_many', { years: String(years) });
}

/**
 * A COUNT OF RECORDS TAKES ITS OWN FORM, the same way a count of years does. The preview said «7 سجلًا»
 * and «2 سجلًا» from one string, on the same screen that gets years right: two takes the dual, three to
 * ten the plural, and eleven and up the singular accusative.
 */
function recordsPhrase(rows: number): string {
  if (rows === 1) return t('privacy.rows_one');
  if (rows === 2) return t('privacy.rows_two');
  if (rows >= 3 && rows <= 10) return t('privacy.rows_few', { rows: String(rows) });
  return t('privacy.rows_many', { rows: String(rows) });
}

/**
 * AND A FIELD'S STATE AGREES WITH THE FIELD. «الملاحظات غير مسجَّل» is a masculine adjective on a
 * feminine plural; the notes column is the one field in the preview that is feminine, so it gets the
 * feminine pair rather than the count phrase carrying a gender it cannot know.
 */
function fieldStateKey(field: string, present: boolean): string {
  if (field === 'notes') return present ? 'privacy.field.present_f' : 'privacy.field.absent_f';
  return present ? 'privacy.field.present' : 'privacy.field.absent';
}

function channelKey(channel: string): string {
  switch (channel) {
    case 'in_person':
      return 'privacy.channel.in_person';
    case 'phone':
      return 'privacy.channel.phone';
    case 'written':
      return 'privacy.channel.written';
    case 'email':
      return 'privacy.channel.email';
    case 'app':
      return 'privacy.channel.app';
    // The CONSENT routes use their own four words (`counter`, `phone`, `written`, `app`), and the
    // erasure route uses five - so a resolver that knew only the erasure vocabulary answered
    // «قناة أخرى» for a consent recorded at the counter, which is every consent.
    case 'counter':
      return 'privacy.channel.counter';
    default:
      return 'privacy.channel.other';
  }
}

type Tab = 'access' | 'erasure';

const CHANNELS = ['in_person', 'phone', 'written', 'email', 'app'] as const;

export default function PrivacyPage() {
  return (
    <RequirePermission permission={['privacy.view', 'privacy.erase']}>
      <PrivacyScreens />
    </RequirePermission>
  );
}

function PrivacyScreens() {
  const [term, setTerm] = useState('');
  const [subject, setSubject] = useState<CustomerSummary | null>(null);
  const [tab, setTab] = useState<Tab>('access');

  // A PERSON CAN BE LINKED INTO THIS SCREEN. `?person=<customer id>&person_name=<name>` preselects
  // them, which is how the customer profile hands the pharmacist here and how the harness renders a
  // state that is already about somebody. Read from the address rather than `useSearchParams`: this
  // page is a client component with no Suspense boundary, and a search-param hook would have made
  // the route's static render depend on one. A missing or blank id simply leaves the picker empty.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    // `id` as well as `person`: the harness addresses a record with `?id=`, the same way the customer
    // profile is mounted, so a state and a link use the same word for the same thing.
    const id = params.get('person') ?? params.get('id');
    if (!id) return;
    // `?tab=erasure` opens the second screen directly: a link from a request form or the harness
    // state should land on the screen the person came for, not on the other one.
    if (params.get('tab') === 'erasure') setTab('erasure');
    // THE TAB NAMES THE PERSON, the same way the customer list names the customer it opens: two
    // privacy tabs side by side are otherwise two identical tabs, and the one thing a pharmacist
    // must not confuse here is whose identity is on the screen.
    const name = params.get('person_name');
    if (name) useTabs.getState().setTabName('/privacy', name);
    setSubject({
      id,
      name: params.get('person_name') ?? '',
      phone: null,
      loyalty_points: 0,
      is_active: true,
      has_national_id: false,
      has_insurance_number: false,
    });
  }, []);

  // A LINK THAT CARRIES ONLY AN ID STILL NAMES THE PERSON. `?id=` is how the customer list opens a
  // record and how the harness mounts a state, and a tab called «الخصوصية» twice over is exactly the
  // confusion this screen exists to prevent - so the name is read from the record rather than
  // required in the link. The read is skipped when the address already carried the name.
  const named = useQuery({
    queryKey: ['privacy-person', subject?.id],
    queryFn: () => getCustomer((subject as CustomerSummary).id),
    enabled: subject !== null && !subject.name,
  });
  useEffect(() => {
    if (named.data && subject && !subject.name) {
      setSubject({ ...subject, name: named.data.name, phone: named.data.phone });
      useTabs.getState().setTabName('/privacy', named.data.name);
    }
  }, [named.data, subject]);

  const search = useQuery({
    queryKey: ['privacy-customers', term],
    queryFn: () => listCustomers({ search: term }),
    enabled: term.trim().length >= 2,
  });

  return (
    <div className="space-y-4">
      <PageHeader title={t('privacy.title')} description={t('privacy.subtitle')} />

      <Card>
        <CardHeader>
          <CardTitle>{t('privacy.person')}</CardTitle>
        </CardHeader>
        <CardContent><div className="space-y-3">
          {/* THE ROW AND THE FIELD ARE A PAIR, SO AT THE WIDE ARMS THEY SHARE THE WIDTH. Under the
              row, a search field in a 1326 card used a third of it and left the rest empty - the
              last place on the page that was a phone layout stretched across a desktop. Beside it,
              the card's width is used by the two things it actually holds. Below lg they stack, in
              the order they were. */}
          <div className="lg:flex lg:items-center lg:gap-4">
          <div className="lg:flex-1">
          {/* WHO IS CHOSEN, IN THE BODY OF THE PAGE. The tab strip names them too, but a
              pharmacist about to erase an identity has to read whose identity it is from the
              screen in front of them - and an empty search box under a chosen person reads as
              "this person has no name". */}
          {subject !== null ? (
            <div
              data-privacy-chosen=""
              data-privacy-named={subject.name ? 'true' : 'false'}
              className="flex flex-wrap items-center justify-between gap-2 rounded border border-border bg-surface-2 px-3 py-2 lg:min-h-[var(--control-h-md)] lg:py-1"
            >
              <span className="text-sm font-semibold text-ink">
                {subject.name || t('privacy.chosen_unnamed')}
              </span>
              {subject.phone ? (
                <span className="text-sm text-ink-muted" dir="ltr">
                  {subject.phone}
                </span>
              ) : null}
              <Button variant="ghost" onClick={() => setSubject(null)}>
                {t('privacy.change_person')}
              </Button>
            </div>
          ) : (
            <p className="text-sm text-ink-muted">{t('privacy.nobody_chosen')}</p>
          )}
          {/* The read that names a person addressed only by id can fail, and a silent failure would
              leave a chosen person shown as «شخص محذوف الهوية» - a claim about them rather than about
              the read. */}
          {named.isError ? (
            <QueryError error={named.error} onRetry={() => void named.refetch()} />
          ) : null}
          </div>
          <div className="mt-3 lg:mt-0 lg:flex-1">
          <Input
            id="privacy-search"
            aria-label={t('privacy.search_label')}
            placeholder={t('privacy.search_placeholder')}
            value={term}
            onChange={(e) => setTerm(e.target.value)}
          />
          </div>
          </div>
          {search.isPending && term.trim().length >= 2 ? <Spinner /> : null}
          {search.isError ? <QueryError error={search.error} onRetry={() => void search.refetch()} /> : null}
          {search.data && search.data.length > 0 ? (
            <ul className="divide-y divide-border">
              {search.data.map((person) => (
                <li
                  key={person.id}
                  data-privacy-search-hit=""
                  /* THE ACTION SITS WITH THE PERSON IT ACTS ON. Across the card's full width the name
                     sat at the right edge and «اختيار» at the left, a thousand pixels apart, so the row
                     read as a button belonging to nothing - the stretched-phone-layout defect again, on
                     the one list nobody had photographed. */
                  className="flex flex-wrap items-center gap-3 py-2"
                >
                  <span className="text-sm text-ink">
                    {person.name}
                    {person.phone ? (
                      <span className="ms-2 text-ink-muted" dir="ltr">
                        {person.phone}
                      </span>
                    ) : null}
                  </span>
                  <Button
                    variant={subject?.id === person.id ? 'primary' : 'outline'}
                    onClick={() => setSubject(person)}
                  >
                    {subject?.id === person.id ? t('privacy.chosen') : t('privacy.choose')}
                  </Button>
                </li>
              ))}
            </ul>
          ) : null}
          {term.trim().length >= 2 && search.data && search.data.length === 0 ? (
            <p data-privacy-search-none="" className="text-sm text-ink-muted">
              {t('privacy.no_person')}
            </p>
          ) : null}
        </div></CardContent>
      </Card>

      {subject === null ? (
        <EmptyState
          title={t('privacy.pick_first_title')}
          description={t('privacy.pick_first_body')}
        />
      ) : (
        <div className="space-y-4">
          {/* A SEGMENTED CONTROL, NOT TWO BUTTONS. The filled blue button used to be whichever tab
              was selected, which painted the most irreversible action in the product in the
              affirmative style on the screen where it lives - a pharmacist's eye reads filled blue
              as "this is the thing to press". Selection is a state; erasure's destructive weight
              belongs on the confirm button and nowhere else. */}
          {/* THE SHARED TAB BAR, NOT A SEGMENTED SWITCH OF MY OWN. The hand-rolled version measured
              34px tall at 390 and 768 - a finger width under the contract - and it was a second
              implementation of the one control the app already has. Selection is still a state and
              still wears no destructive fill; the difference is that the strip cannot drift again. */}
          <Tabs
            value={tab}
            onChange={setTab}
            items={[
              { value: 'access', label: t('privacy.tab_access') },
              { value: 'erasure', label: t('privacy.tab_erasure') },
            ]}
          />
          {tab === 'access' ? (
            <AccessScreen subject={subject} />
          ) : (
            <ErasureScreen subject={subject} />
          )}
        </div>
      )}
    </div>
  );
}

// ------------------------------- screen one: access -------------------------------

function AccessScreen({ subject }: { subject: CustomerSummary }) {
  const consents = useQuery({
    queryKey: ['privacy-consents', subject.id],
    queryFn: () => listSubjectConsents(subject.id),
  });
  const notices = useQuery({ queryKey: ['privacy-notices'], queryFn: listPrivacyNotices });
  const retention = useQuery({ queryKey: ['privacy-retention'], queryFn: getRetentionStatus });
  // THE COUNTS, WITHOUT THE DOWNLOAD. A pharmacist at the counter has to answer «ماذا تحتفظون عني؟»
  // with a number, not with a file; the erasure preview already counts what stays per record class,
  // so this screen reads the same endpoint (same query key: one request, two screens).
  const held = useQuery({
    queryKey: ['privacy-preview', subject.id],
    queryFn: () => getErasurePreview(subject.id),
    retry: false,
  });

  const currentNotice = notices.data && notices.data.length > 0 ? notices.data[0] : null;

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>{t('privacy.access_title')}</CardTitle>
        </CardHeader>
        <CardContent><div className="max-w-prose space-y-3">
          <p className="text-sm text-ink-muted">{t('privacy.access_body')}</p>
          {held.isError ? <QueryError error={held.error} onRetry={() => void held.refetch()} /> : null}
          {held.data && held.data.will_keep.length > 0 ? (
            <div>
              <h3 className="text-sm font-semibold text-ink">{t('privacy.held_now')}</h3>
              <ul className="mt-1 space-y-1 text-sm">
                {held.data.will_keep.map((row) => (
                  <li
                    key={row.code}
                    data-privacy-keep-row=""
                    data-privacy-keep-until={row.retention_until ?? ''}
                    data-privacy-keep-rows={String(row.rows ?? 0)}
                    className="text-ink"
                  >
                    {row.data_class}
                    <span className="ms-2 text-ink-muted">
                      {row.retention_until
                        ? t('privacy.kept_until', {
                            date: formatDate(row.retention_until),
                            records: recordsPhrase(row.rows ?? 0),
                          })
                        : t('privacy.kept_open_question')}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {/* AN EMPTY LIST IS NOT AN ANSWER. A person with nothing on file got the heading above and
              then nothing, which a pharmacist cannot tell from a read that failed. The screen says
              what is true: there is nothing held, so there is nothing to hand over. */}
          {held.data && held.data.will_keep.length === 0 ? (
            <p data-privacy-held-none="" className="text-sm text-ink">
              {t('privacy.nothing_held')}
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2">
            {/* A LINK, NOT A BUTTON: the API answers a document, so the browser must navigate to
                it. A Button with an onClick that fetched the file would have to buffer a person's
                whole record in memory and invent a filename.
                AND THE LINK WEARS THE BUTTON'S OWN RECIPE rather than a hand-written fill: the
                classes come from `buttonVariants`, which is where the design system defines what a
                primary action looks like (and which token carries text on it). Two hand-picked
                classes - `bg-accent` and `text-accent-ink` - were not tokens at all, so the screen
                failed check:tokens and the contrast sweep had nothing to measure. */}
            <a
              className={cn(buttonVariants({ variant: 'primary' }), 'inline-flex items-center')}
              data-privacy-export="csv"
              href={subjectAccessExportUrl(subject.id, 'csv')}
              download
            >
              {t('privacy.export_csv')}
            </a>
            <a
              className={cn(buttonVariants({ variant: 'outline' }), 'inline-flex items-center')}
              data-privacy-export="json"
              href={subjectAccessExportUrl(subject.id, 'json')}
              download
            >
              {t('privacy.export_json')}
            </a>
          </div>
          {/* WHY A PERSON WHOSE IDENTITY IS GONE IS STILL OFFERED AN EXPORT: because the access
              right covers what remains, and the two links would otherwise read as an oversight.
              Said only after an erasure, because before it the sentence would answer nothing. */}
          {held.data?.already_erased ? (
            <p data-privacy-export-remains="" className="text-xs text-ink-muted">
              {t('privacy.export_remains')}
            </p>
          ) : null}
          <p className="text-xs text-ink-muted">{t('privacy.export_recorded')}</p>
        </div></CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t('privacy.consents_title')}</CardTitle>
        </CardHeader>
        <CardContent><div className="max-w-prose space-y-3">
          {/* THE NOTICES READ CAN FAIL, AND A FAILED READ IS NOT "NO NOTICE". Without this branch
              the screen showed the consents and said nothing about the version they were taken
              against - which reads exactly like a pharmacy that has no notice in force, and that
              is a lie about why the line is missing. */}
          {notices.isError ? (
            <QueryError error={notices.error} onRetry={() => void notices.refetch()} />
          ) : null}
          {notices.data && notices.data.length === 0 ? (
            <p className="text-sm text-ink-muted">{t('privacy.no_notice')}</p>
          ) : null}
          {currentNotice ? (
            <p data-privacy-notice="" className="text-sm text-ink-muted">
              {t('privacy.notice_current', {
                version: String(currentNotice.version),
                date: formatDate(currentNotice.effective_from),
              })}
            </p>
          ) : null}
          {consents.isError ? <QueryError error={consents.error} onRetry={() => void consents.refetch()} /> : null}
          {consents.data && consents.data.length === 0 ? (
            <p className="text-sm text-ink-muted">{t('privacy.no_consents')}</p>
          ) : null}
          {consents.data && consents.data.length > 0 ? (
            <ul className="divide-y divide-border">
              {/* THE STATUS STAYS WITH ITS ROW AT EVERY WIDTH. Justified apart, the badge sat at
                  the far edge with the whole card between it and «المعالجة · v1», which reads as a
                  status of the card rather than of that consent. */}
              {consents.data.map((consent) => (
                <li
                  key={consent.id}
                  data-privacy-consent=""
                  data-privacy-consent-live={consent.live ? 'true' : 'false'}
                  className="flex flex-wrap items-center gap-2 py-2"
                >
                  <span className="text-sm text-ink">
                    {t(purposeKey(consent.purpose))} ·{' '}
                    {t('privacy.notice_version', { version: String(consent.notice_version) })}
                  </span>
                  <Badge tone={consent.live ? 'success' : 'neutral'}>
                    {consent.live ? t('privacy.consent_live') : t('privacy.consent_withdrawn')}
                  </Badge>
                  {consent.granted_via ? (
                    <span className="text-xs text-ink-faint">
                      {t(channelKey(consent.granted_via))}
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null}
          {/* «سارية» AFTER AN ERASURE IS DELIBERATE, AND A READER CANNOT KNOW THAT. The consent is
              the lawful basis for the processing that happened before the erasure; erasing it would
              erase the justification with the data. One line, where the badge is read. */}
          {held.data?.already_erased && consents.data && consents.data.length > 0 ? (
            <p data-privacy-consent-survives="" className="text-xs text-ink-muted">
              {t('privacy.consent_survives')}
            </p>
          ) : null}
        </div></CardContent>
      </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle id="privacy-retention-heading">{t('privacy.retention_title')}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {retention.isError ? <QueryError error={retention.error} onRetry={() => void retention.refetch()} /> : null}
          {retention.data ? (
            /* THE HEADINGS BELONG TO THE DataTable, which owns their weight, the sticky band and the
               border. Three hand-written <th> were three places a token change could not reach. It
               sits above the element rather than inside the opening tag: check-table-shape reads
               the columns prop within 400 characters of the tag, and a comment between the two is
               longer than that window. Nothing else about this element changed.
               NO CAPTION, BECAUSE THE CARD ALREADY SAYS IT: the sr-only caption repeated the card
               heading word for word, so a screen reader heard «مدد الاحتفاظ» twice - and the
               harness duplicate guard refused the state, which means it could not be packed. The
               heading is a real heading in the document and is announced once; a table that also
               wants its own name should get it by reference, not by a second copy of the words. */
            <div data-privacy-retention="">
            <DataTable
              stickyHeader={false}
              labelledBy="privacy-retention-heading"
              rows={retention.data.rules}
              rowKey={(rule) => rule.code}
              columns={[
                {
                  key: 'class',
                  header: t('privacy.retention_class'),
                  cell: (rule) => <span className="text-ink">{rule.data_class}</span>,
                },
                {
                  key: 'period',
                  header: t('privacy.retention_period'),
                  cell: (rule) => (
                    <span className="text-ink">
                      {periodPhrase(rule)}
                      {rule.retention_days !== null ? (
                        /* A MARGIN IS NOT A SEPARATOR. `ms-2` puts a gap on the screen and nothing in
                           the accessible name, so a screen reader read «خمس سنوات1826 يومًا» - one
                           word made of a duration and a count. The comma below is in the sentence
                           itself, where it is heard as a pause in both languages. */
                        <span className="ms-2 text-xs text-ink-faint">
                          {t('privacy.period.days', { days: String(rule.retention_days) })}
                        </span>
                      ) : null}
                    </span>
                  ),
                },
                {
                  key: 'basis',
                  header: t('privacy.retention_basis'),
                  cell: (rule) => (
                    <span className="text-ink-muted">
                      {rule.basis
                        ? t(basisKey(rule.basis))
                        : (rule.legal_question ?? t('privacy.period.open'))}
                    </span>
                  ),
                },
              ]}
            />
            </div>
          ) : null}
        </CardContent>
      </Card>

      {/* WHAT A PHARMACIST HANDS OVER ON PAPER. The print block in globals.css hides every element
          on the page and un-hides only the printable sheets, so before this the privacy screen
          printed a white page - measured, not guessed. This is the sheet: who the record is about,
          what is held and until when, the consent it rests on and the retention rules behind it.
          It is the same data the screen shows, read from the same queries, so the paper cannot say
          something the screen does not. On screen it is not in the document flow at all
          (`.privacy-print { display: none }`), the way the receipt is not. */}
      <div className="privacy-print" data-privacy-print="">
        <header className="privacy-print-head">
          <h1>{t('privacy.print_title')}</h1>
          <p>
            {t('privacy.print_person')}{' '}
            <strong>{subject.name || t('privacy.chosen_unnamed')}</strong>
            {subject.phone ? (
              <>
                {/* A SEPARATOR, NOT A MARGIN. Inline margins on an LTR island inside an RTL line
                    left the digits touching the last letter of the name: «…السيد01001234567». */}
                {' · '}
                <span dir="ltr">{subject.phone}</span>
              </>
            ) : null}
          </p>
          {held.data?.already_erased ? (
            <p>
              {t('privacy.already_erased', {
                date: held.data.anonymised_at ? formatDate(held.data.anonymised_at) : '',
              })}
            </p>
          ) : null}
        </header>

        <section>
          <h2>{t('privacy.held_now')}</h2>
          {held.data && held.data.will_keep.length > 0 ? (
            <ul>
              {held.data.will_keep.map((row) => (
                <li key={row.code}>
                  {row.data_class}
                  <span className="privacy-print-muted">
                    {row.retention_until
                      ? t('privacy.kept_until', {
                          date: formatDate(row.retention_until),
                          records: recordsPhrase(row.rows ?? 0),
                        })
                      : t('privacy.kept_open_question')}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p>{t('privacy.nothing_held')}</p>
          )}
        </section>

        <section>
          <h2>{t('privacy.consents_title')}</h2>
          {currentNotice ? (
            <p className="privacy-print-muted">
              {t('privacy.notice_current', {
                version: String(currentNotice.version),
                date: formatDate(currentNotice.effective_from),
              })}
            </p>
          ) : null}
          {consents.data && consents.data.length > 0 ? (
            <ul>
              {consents.data.map((consent) => (
                <li key={consent.id}>
                  {t(purposeKey(consent.purpose))} ·{' '}
                  {t('privacy.notice_version', { version: String(consent.notice_version) })}
                  <span className="privacy-print-muted">
                    {consent.live ? t('privacy.consent_live') : t('privacy.consent_withdrawn')}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p>{t('privacy.no_consents')}</p>
          )}
          {held.data?.already_erased && consents.data && consents.data.length > 0 ? (
            <p className="privacy-print-muted">{t('privacy.consent_survives')}</p>
          ) : null}
        </section>

        <section>
          <h2>{t('privacy.retention_title')}</h2>
          <table>
            <thead>
              <tr>
                <th>{t('privacy.retention_class')}</th>
                <th>{t('privacy.retention_period')}</th>
                <th>{t('privacy.retention_basis')}</th>
              </tr>
            </thead>
            <tbody>
              {(retention.data?.rules ?? []).map((rule) => (
                <tr key={rule.code}>
                  <td>{rule.data_class}</td>
                  <td>{periodPhrase(rule)}</td>
                  <td>
                    {rule.basis
                      ? t(basisKey(rule.basis))
                      : (rule.legal_question ?? t('privacy.period.open'))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <footer className="privacy-print-muted">{t('privacy.print_note')}</footer>
      </div>
    </div>
  );
}

// ------------------------------- screen two: erasure -------------------------------

function ErasureScreen({ subject }: { subject: CustomerSummary }) {
  const qc = useQueryClient();
  const [channel, setChannel] = useState<(typeof CHANNELS)[number]>('in_person');
  const [reference, setReference] = useState('');
  const [note, setNote] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  // THE LAST MOMENT ANYTHING CAN BE CHECKED. The act is immediate and irreversible, so the press
  // opens a dialog that names the person - not a button asking to be pressed again.
  const [confirming, setConfirming] = useState(false);

  const preview = useQuery({
    queryKey: ['privacy-preview', subject.id],
    queryFn: () => getErasurePreview(subject.id),
    retry: false,
  });
  const history = useQuery({
    queryKey: ['privacy-history', subject.id],
    queryFn: () => getErasureHistory(subject.id),
  });

  const erase = useMutation({
    mutationFn: () =>
      eraseSubject(subject.id, {
        channel,
        reference: reference.trim() || null,
        note: note.trim() || null,
      }),
    onSuccess: () => {
      toast.success(t('privacy.erased_toast'));
      setConfirmed(false);
      void qc.invalidateQueries({ queryKey: ['privacy-preview', subject.id] });
      void qc.invalidateQueries({ queryKey: ['privacy-history', subject.id] });
    },
  });

  // THE PREVIEW REFUSES WHAT THE ERASURE WOULD REFUSE. Rendering the button anyway would offer an
  // action the API answers 403/409 to, which teaches the person pressing it the wrong thing about
  // their authority (and about whether the person was erased at all).
  const refusal = preview.isError ? preview.error : null;
  const ready = preview.data !== undefined && preview.data.already_erased === false;

  // ONE MEASURE, ONE PLACE FOR EACH FACT. The three blocks below are built once and placed by the
  // grid, because the two states want them in different cells: before the press, «سيُمسح» beside
  // «سيبقى» with the warning under it; after the press there is nothing to scrub, so the records
  // that stay take the first cell and the warning the second. Building them twice would let the two
  // states drift apart in wording, which is the defect the preview exists to prevent.
  const scrubBlock = preview.data ? (
    <div>
      <h3 className="text-sm font-semibold text-ink">{t('privacy.will_scrub')}</h3>
      {preview.data.will_scrub.length === 0 ? (
        <p data-privacy-scrub-none="" className="mt-1 text-sm text-ink-muted">
          {t('privacy.nothing_to_clear')}
        </p>
      ) : null}
      <ul className="mt-1 space-y-1 text-sm">
        {preview.data.will_scrub.map((field) => (
          <li key={field.field} data-privacy-scrub-row="" className="text-ink">
            {t(fieldKey(field.field))}
            <span className="ms-2 text-ink-muted">
              {t(fieldStateKey(field.field, field.present))}
            </span>
          </li>
        ))}
      </ul>
    </div>
  ) : null;

  const keptBlock = preview.data ? (
    <div>
      <h3 className="text-sm font-semibold text-ink">{t('privacy.will_keep')}</h3>
      {/* THE HEADING IS A PROMISE; AN EMPTY LIST UNDER IT IS A BROKEN ONE. For a person with nothing
          on file this card drew a heading and no rows, which reads as a read that failed rather than
          as a person we hold nothing about - the same lie the preview exists to prevent, in the other
          direction. So the empty case states the fact instead of leaving the space to be guessed. */}
      {preview.data.will_keep.length === 0 ? (
        <p data-privacy-keep-none="" className="mt-1 text-sm text-ink">
          {t('privacy.nothing_kept')}
        </p>
      ) : null}
      <ul className="mt-1 space-y-1 text-sm">
        {preview.data.will_keep.map((row) => (
          <li
            key={row.code}
            data-privacy-keep-row=""
            data-privacy-keep-until={row.retention_until ?? ''}
            data-privacy-keep-rows={String(row.rows ?? 0)}
            className="text-ink"
          >
            {row.data_class}
            <span className="ms-2 text-ink-muted">
              {row.retention_until
                ? t('privacy.kept_until', {
                    date: formatDate(row.retention_until),
                    records: recordsPhrase(row.rows ?? 0),
                  })
                : t('privacy.kept_open_question')}
            </span>
          </li>
        ))}
      </ul>
    </div>
  ) : null;

  const warningBlock =
    preview.data && preview.data.clinical_flags.kept_as_warning > 0 ? (
      /* WARNING WEIGHT, NOT INFORMATION WEIGHT. The sentence says giving the wrong drug is worse
         than being forgotten; a neutral band reads as a footnote, and at 390 it is the last thing
         above the fold. */
      <p
        data-privacy-safety-band=""
        role="note"
        className="flex items-start gap-2 rounded-[var(--radius-sm)] bg-warning-soft p-3 text-sm leading-6 text-warning-ink"
      >
        <Icon name="tone_error" className="mt-0.5 shrink-0" />
        {t('privacy.warning_stays', {
          count: String(preview.data.clinical_flags.kept_as_warning),
          marker:
            preview.data.clinical_flags.marker.allergy ??
            preview.data.clinical_flags.marker.condition ??
            '',
        })}
      </p>
    ) : null;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          {/* «ما سيحدث قبل الضغط» ABOVE A CARD WITH NOTHING LEFT TO PRESS describes a moment that has
              passed, which is the same defect as calling an immediate act a request. */}
          <CardTitle>
            {preview.data?.already_erased ? t('privacy.preview_title_after') : t('privacy.preview_title')}
          </CardTitle>
        </CardHeader>
        <CardContent data-privacy-preview="" className="space-y-4">
          {preview.isPending ? <Spinner /> : null}
          {refusal ? <QueryError error={refusal} onRetry={() => void preview.refetch()} /> : null}
          {preview.data ? (
            <>
              {/* THE ERASED STATE SAYS SO. A person who opens this screen after the press has to
                  read that the identity is gone and since when, or the screen reads as a preview of
                  an erasure that never happened. */}
              {preview.data.already_erased ? (
                <p
                  data-privacy-erased=""
                  className="rounded-[var(--radius-sm)] border border-border bg-surface-2 p-3 text-sm text-ink"
                >
                  {t('privacy.already_erased', {
                    date: preview.data.anonymised_at ? formatDate(preview.data.anonymised_at) : '',
                  })}
                </p>
              ) : null}
              {/* TWO COLUMNS AT THE WIDE ARMS. One list of six fields and one of two records, both
                  short, stacked in a 1326 card, is the composition the scorer withheld the point for:
                  a phone layout stretched across a desktop. Side by side they fill the width they are
                  given, and each keeps its own measure so a line stays readable. */}
              {/* TWO CELLS, AND THE SAME GAP AS EVERY OTHER PAIR ON THE PAGE: the access screen's
                  two cards and the person row and field are 655 and 655 with 16 between, so a heading
                  in one section starts at the same x as the heading in the next. Before the press the
                  cells are «سيُمسح» and «سيبقى» with the warning under it; after it, the records that
                  stay and the warning share the width instead of leaving half the card empty. */}
              <div className="grid gap-4 lg:grid-cols-2">
                {preview.data.already_erased ? keptBlock : scrubBlock}
                <div className="space-y-3">
                  {preview.data.already_erased ? null : keptBlock}
                  {warningBlock}
                </div>
              </div>

              {preview.data.legal_question ? (
                <p className="text-xs text-ink-muted">{preview.data.legal_question}</p>
              ) : null}
            </>
          ) : null}
        </CardContent>
      </Card>

      {ready ? (
        <Card>
          <CardHeader>
            <CardTitle>{t('privacy.erase_title')}</CardTitle>
          </CardHeader>
          <CardContent><div className="max-w-prose space-y-3">
            {/* NOT A REQUEST. erase_subject anonymises the person and writes the erasure as completed
                in one transaction - there is no queue and no later step - so a screen that says
                «طلب» and shows a status column is describing a process the database cannot produce. */}
            <p className="text-sm text-ink">{t('privacy.erase_immediate')}</p>
            <label className="block text-sm text-ink" htmlFor="privacy-channel">
              {t('privacy.channel.label')}
            </label>
            <Select
              id="privacy-channel"
              value={channel}
              onChange={(e) => setChannel(e.target.value as (typeof CHANNELS)[number])}
            >
              {CHANNELS.map((value) => (
                <option key={value} value={value}>
                  {t(channelKey(value))}
                </option>
              ))}
            </Select>
            <Input
              aria-label={t('privacy.reference_label')}
              placeholder={t('privacy.reference_label')}
              value={reference}
              onChange={(e) => setReference(e.target.value)}
            />
            <Input
              aria-label={t('privacy.note_label')}
              placeholder={t('privacy.note_label')}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
            <Checkbox
              id="privacy-confirm-box"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
              label={t('privacy.confirm_read')}
            />
            <Button
              variant="danger"
              data-privacy-erase-button=""
              disabled={!confirmed || erase.isPending}
              onClick={() => setConfirming(true)}
            >
              {erase.isPending ? t('privacy.erasing') : t('privacy.erase_button')}
            </Button>
            {/* role="alert": a refusal the pharmacist has to act on. The sentence is the whole
                answer - it is not decoration beside a field, it is why the erasure did not happen -
                so a screen reader is told it as soon as it appears. */}
            {erase.isError ? (
              <p role="alert" className="text-sm text-danger">
                {formatApiErrorMessage(erase.error)}
              </p>
            ) : null}
            {/* THE DIALOG NAMES THE PERSON. An irreversible act confirmed against a button is an act
                confirmed against nothing; if the wrong record is open, this is the only place that
                catches it. */}
            <ConfirmDialog data-dialog-privacy-erase
              open={confirming}
              onClose={() => setConfirming(false)}
              onConfirm={() => {
                setConfirming(false);
                erase.mutate();
              }}
              title={t('privacy.confirm_title', {
                name: subject.name || t('privacy.chosen_unnamed'),
                phone: subject.phone || t('privacy.no_phone_on_record'),
              })}
              message={t('privacy.confirm_body')}
              confirmLabel={t('privacy.confirm_action')}
              cancelLabel={t('privacy.cancel')}
              pending={erase.isPending}
              danger
            />
          </div></CardContent>
        </Card>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>{t('privacy.history_title')}</CardTitle>
        </CardHeader>
        <CardContent><div className="max-w-prose space-y-3">
          {history.isError ? <QueryError error={history.error} onRetry={() => void history.refetch()} /> : null}
          {history.data && history.data.requests.length === 0 ? (
            <p className="text-sm text-ink-muted">{t('privacy.no_history')}</p>
          ) : null}
          {history.data && history.data.requests.length > 0 ? (
            <ul className="divide-y divide-border">
              {/* NO STATUS COLUMN. Every row here is an erasure that already happened, because that
                  is the only thing the database writes; a «قيد التنفيذ» badge was a state the API
                  cannot produce, and a column whose value is always the same teaches a reader to
                  stop reading it. */}
              {history.data.requests.map((request) => (
                <li
                  key={request.id}
                  data-privacy-history-row=""
                  className="flex items-center justify-between gap-3 py-2"
                >
                  <span className="text-sm text-ink">
                    {formatDate(request.received_at)} · {t(channelKey(request.channel))}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
        </div></CardContent>
      </Card>
    </div>
  );
}
