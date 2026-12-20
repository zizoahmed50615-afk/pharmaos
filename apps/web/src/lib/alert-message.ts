/**
 * Render an alert's message: the API ships a rule key plus params, never a
 * localized string, so the text is built here from the catalogue.
 *
 * Numeric params lose DECIMAL padding (240.000 -> 240) and ISO dates reformat to
 * dd/mm/yyyy, because an ISO date in an Arabic sentence is exactly the run that
 * reverses when a neutral character takes the paragraph direction.
 *
 * Extracted from the alerts page so the dashboard strip can say the same words
 * about the same alert. Two renderings of one message is how a count and its
 * content drift apart.
 */
import type { AlertRow } from './api';
import {
  ATTEMPTS,
  counted,
  DAYS,
  HOURS,
  MINUTES,
  PRODUCTS,
  type CountedNoun,
  type NounCase,
} from './arabic-count';
import { formatDateTime, formatQty } from './format';
import { getLocale, t } from './i18n';

/**
 * The params a sentence is allowed to interpolate, named one by one.
 *
 * This is an ALLOWLIST and the direction is the whole point. The first version of
 * this rule named what it excluded - first_problem and diagnostic - so it had to
 * be right about every name a diagnostic would ever carry, and it was already
 * wrong: `detail` on backup_failed shipped a backup path or a Python exception
 * verbatim inside an Arabic sentence, the same defect one rename over. A rule
 * that lists what it excludes misses the one that is named differently; a rule
 * that lists what it permits fails closed.
 *
 * Anything not named here is a support artifact - a server sentence, a path, a
 * stack fragment, an enum token - and is exposed through alertDiagnostic()
 * instead of being printed. Adding a name is the statement that its value is the
 * pharmacy's own copy in both languages.
 */
export const USER_SAFE_PARAMS = [
  // The drug or entity the row is about, and the people in it.
  'name',
  'username',
  'actor',
  'role_name',
  'from_role',
  'to_role',
  'ip',
  // Quantities, money and percentages.
  'quantity',
  'reorder_point',
  'discrepancy',
  'discount',
  'max_percent',
  'cached',
  'truth',
  'free_gb',
  'free_percent',
  // Counts, durations and windows.
  'count',
  // The oldest row's DATE in an ereceipt_rejected sentence ("the oldest is ..."). The API ships
  // `oldest.date().isoformat()` - a date the pharmacy's own rows produced - and the renderer already reformats ISO
  // dates for a sentence, so this is copy rather than a diagnostic. It was missing from this allowlist while the
  // message named it, which meant the sentence would have printed a raw {oldest} to the user.
  'oldest',
  'broken_links',
  'failed_anchors',
  'anchor_log_problems',
  'attempts',
  'denials',
  'failures',
  'remaining_codes',
  'retries',
  'window_minutes',
  'hours',
  'days',
  // Timestamps and dates the API formats itself.
  'expiry_date',
  'used_at',
  'changed_at',
  'restored_at',
  // Documents and files the pharmacy named.
  'invoice_number',
  'backup_name',
] as const;

const USER_SAFE = new Set<string>(USER_SAFE_PARAMS);

/**
 * The params that are a counted noun in ONE RULE and a label in another.
 *
 * `count` is the case that needed this. In `ereceipt_backlog` the sentence is
 * «فواتير إلكترونيّة معلّقة أكثر من {hours}: {count}» - the count is a label after a
 * colon and no agreement applies. In `missing_location` the same token is the subject
 * of the sentence: «يوجد {count} بمخزون بلا مكان مسجل», which at two has to be
 * «يوجد صنفان», and a blanket rule on the token name would have made the first
 * sentence say «: صنفان» after a colon with nothing counting it.
 *
 * So the noun is keyed by RULE and token: the place that knows the sentence's
 * grammar decides, which is the same reason the duration branch lives here and not
 * in each template.
 */
const COUNTED_PARAM_BY_RULE: Readonly<
  Record<string, Readonly<Record<string, { noun: CountedNoun; grammaticalCase: NounCase }>>>
> = {
  // «يوجد صنفان بمخزون بلا مكان مسجل» - the subject of يوجد, so nominative.
  missing_location: { count: { noun: PRODUCTS, grammaticalCase: 'nominative' } },
  // «بعد أكثر من محاولتين» - after أكثر من, so the dual is oblique.
  tt_report_failed: { retries: { noun: ATTEMPTS, grammaticalCase: 'oblique' } },
};

/** A param map as the API ships it: strings, plus the numbers and flags a rule
 * sends for a count or for a "this never happened" marker. */
export type AlertParams = Record<string, string | number | boolean | null | undefined>;

/**
 * Fill a catalogue template, interpolating only allowlisted params.
 *
 * A token that is not on the allowlist is removed rather than filled: the
 * sentence keeps its shape and the server's own text stays out of it. That puts
 * the burden on the template, which is where it belongs - a sentence written to
 * end on a label ("First problem:") is a template bug, and
 * alert-message.test.ts fails one rather than letting it ship.
 */
export function renderAlertTemplate(
  template: string,
  params: AlertParams,
  ruleKey?: string,
): string {
  // A duration is a COUNTED NOUN, and the templates used to write the noun
  // themselves - "{hours} ساعة" - which is right at eleven and wrong at one, two and
  // three: "أكثر من 3 ساعة" and "منذ 1 يوماً" are broken Arabic, and 3 يوماً is wrong
  // twice over, since three takes the plural genitive and يوماً is the accusative
  // singular. The templates now take the whole phrase and this is where it is built,
  // so every alert message with a duration inherits the fix rather than each one
  // remembering it.
  const duration = (token: string, noun: typeof HOURS): string | null => {
    const raw = params[token];
    if (raw === null || raw === undefined || raw === '') return null;
    const n = Number(raw);
    if (!Number.isFinite(n)) return null;
    // Oblique: every one of these sentences puts the duration after a preposition -
    // «أكثر من», «أقدم من», «منذ» - so two takes ساعتين / يومين, not ساعتان / يومان.
    return counted(n, noun, getLocale(), 'oblique');
  };
  return (
    template
      .replace(/\{(\w+)\}/g, (_, token: string) => {
        if (!USER_SAFE.has(token)) return '';
        const value = params[token];
        if (value === null || value === undefined) return '—';
        const asDuration =
          token === 'hours'
            ? duration('hours', HOURS)
            : token === 'days'
              ? duration('days', DAYS)
              : token === 'window_minutes'
                ? duration('window_minutes', MINUTES)
                : null;
        if (asDuration !== null) return asDuration;
        // A count that the sentence counts rather than labels, decided by rule.
        const asCounted = ruleKey ? COUNTED_PARAM_BY_RULE[ruleKey]?.[token] : undefined;
        if (asCounted !== undefined) {
          const n = Number(value);
          if (Number.isFinite(n)) {
            return counted(n, asCounted.noun, getLocale(), asCounted.grammaticalCase);
          }
        }
        const text = String(value);
        const isoDate = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
        if (isoDate) return `${isoDate[3]}/${isoDate[2]}/${isoDate[1]}`;
        // A full timestamp is an INSTANT, and the ISO form of one inside an Arabic
        // sentence is the same run-reversing defect as the diagnostic this file
        // exists to withhold: «تغيّرت في 2026-12-17T09:00:00+00:00» is not a date a
        // person reads. Render it the way every other screen prints an instant -
        // long month, local time, Latin digits - and leave an unparseable value
        // alone rather than inventing one.
        if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(text)) return formatDateTime(text);
        return formatQty(text);
      })
      // A withheld token leaves the space that framed it; collapse the gap rather
      // than let the sentence show a double space where a diagnostic used to be.
      .replace(/[ \t]{2,}/g, ' ')
      .trim()
  );
}

/**
 * The support artifact behind an alert: every param the sentence refuses, in the
 * API's own order and under the API's own names, for whoever supports the
 * pharmacy. A path, an exception, an enum token. Never rendered as copy.
 */
/** JSON for a param that is not a scalar, and never a throw. */
function safeJson(value: unknown): string {
  try {
    const text = JSON.stringify(value);
    if (text === undefined) return '';
    return text.length > 240 ? `${text.slice(0, 240)}…` : text;
  } catch {
    return '';
  }
}

export function alertDiagnostic(alert: AlertRow): string | null {
  const withheld: string[] = [];
  for (const [key, value] of Object.entries(alert.params)) {
    if (USER_SAFE.has(key)) continue;
    if (value === null || value === undefined) continue;
    // NOT String(value): a param that is an object printed as «[object Object]» - the scorer found
    // exactly that in the panel on the audit-chain alert. A support artifact has to be readable by
    // the person supporting, so a structured value is serialised and capped.
    const raw = typeof value === 'object' && value !== null ? safeJson(value) : String(value);
    const text = raw.trim();
    if (text === '') continue;
    withheld.push(`${key}: ${text}`);
  }
  return withheld.length > 0 ? withheld.join(' · ') : null;
}

export function renderAlertMessage(alert: AlertRow): string {
  return renderAlertTemplate(t(`alerts.msg.${alert.rule_key}`), alert.params, alert.rule_key);
}

/**
 * Just the subject of an alert: the drug or entity the row is about, with none
 * of the detail. A phone row has room for one short run, and a truncated full
 * message ends in an ellipsis that reads as a broken line; the name alone fits
 * and is what the operator would act on. Falls back to the full message when the
 * rule carries no name param.
 */
export function renderAlertSubject(alert: AlertRow): string {
  const name = alert.params['name'];
  if (name === null || name === undefined || String(name).trim() === '') {
    return renderAlertMessage(alert);
  }
  return String(name);
}

/** The most urgent row in a list: critical before danger before the rest. */
export function mostUrgent(rows: readonly AlertRow[]): AlertRow | null {
  const rank = (row: AlertRow) =>
    row.severity === 'critical' ? 0 : row.severity === 'danger' ? 1 : 2;
  let best: AlertRow | null = null;
  for (const row of rows) {
    if (!best || rank(row) < rank(best)) best = row;
  }
  return best;
}

/**
 * The reason without the name in front of it.
 *
 * Every message template opens with the entity - "{name}: on hand 2, at/below
 * reorder point (10)" - because a row can appear anywhere with no heading. The
 * phone strip is the one place the name is already drawn, on the line above, so
 * carrying it twice reads as two alerts stacked. When the message does start
 * with the subject, the subject and its separator are dropped; when it does not,
 * the whole sentence is the reason and comes back unchanged.
 */
export function renderAlertReason(alert: AlertRow): string {
  const message = renderAlertMessage(alert);
  const subject = renderAlertSubject(alert);
  if (subject === message) return message;
  if (!message.startsWith(subject)) return message;
  const rest = message.slice(subject.length);
  const trimmed = rest.replace(/^[\s:\u060C\u061B\u2013-]+/, '');
  return trimmed === '' ? message : trimmed;
}

/**
 * Keep a number and its unit on one line.
 *
 * «ديموفلكساريل 250 مجم/مل» truncated at 320 read «ديموفلكساريل 250 م» - neither mg nor ml, and a
 * dose that is not a dose. The space between a number and the token that follows it becomes a
 * no-break space, so a wrapped or clamped line can end before the unit but never inside it.
 */
export function protectUnits(text: string): string {
  return text.replace(/(\d)\s+(?=[^\s\d])/g, '$1\u00A0');
}
