'use client';

/**
 * THE PRESCRIPTION AS PAPER. In an Egyptian pharmacy the prescription is a document: the patient
 * carries it to the counter, the pharmacist dispenses against it, and the pharmacy keeps it on file.
 * A screen that cannot produce that document is a register, not a prescription system - and the
 * controlled-substance register makes it worse, because a controlled dispense with no printable
 * authorisation is the one a pharmacist cannot defend to an inspector.
 *
 * Two papers, because that is what a pharmacy has: 80mm for the roll in the receipt printer, A5 for
 * a sheet that goes into a file. Everything on it is read off the payload - the patient, the
 * prescriber and the licence, the date as DD/MM/YYYY (the form the Egyptian prescription is written
 * in, not the long Arabic month the screens use), and each medicine with its strength and its
 * quantity in words and figures.
 *
 * THE REFERENCE IS ON THE PAPER NOW. A prescription used to have no human reference anywhere in
 * the product - the only identifier was a UUID - so nothing on this sheet could be quoted to a
 * doctor or written on a form, and the sheet printed a UUID fragment labelled as a record id. The
 * API allocates one per branch (RX-YYYYMMDD-NNNN) and the sheet prints it; `reference` stays
 * optional so an older payload still renders, labelled as the record id it then is.
 */
import type { PrescriptionDetail } from '@/lib/api';
import { counted, PACKS } from '@/lib/arabic-count';
import { formatAmount, formatDateTimeAbsolute } from '@/lib/format';
import { t } from '@/lib/i18n';

/**
 * A COUNT IS NOT AN AMOUNT. `formatAmount` prints two decimals because it formats money, so a
 * prescription read «2.00» boxes - a dispensing system talking to itself on a document a person
 * reads. A whole count prints whole; a fraction (half a tablet is a real quantity) keeps its
 * decimals. The words beside it are unchanged: «علبتان» is the line a person reads.
 */
function figure(qty: string): string {
  const n = Number(qty);
  const shown = formatAmount(qty);
  if (!Number.isFinite(n) || !Number.isInteger(n)) return shown;
  return shown.replace(/[.\u066b]\s*[0\u0660]{2}$/u, '');
}

/**
 * ONE SHEET, ONE NUMERAL SYSTEM. The catalogue's trade names carry Arabic-Indic digits inside the
 * string («أوجمنتين ١ جم») and the product's own formatter prints Western ones («2»), so a printed
 * line read «١ جم ... 2». Neither value is wrong alone and the pair is. The catalogue is a data
 * source we do not own and its digits are part of a name, so the conversion happens HERE, at the
 * display boundary, on the way to paper: the sheet prints the product's own numerals and the
 * catalogue's name keeps its own digits in the data.
 */
function west(value: string): string {
  return value.replace(/[\u0660-\u0669\u06f0-\u06f9]/g, (d) => String(d.charCodeAt(0) & 0xf));
}

/**
 * The bands where a digit has to be printed beside the noun: the counted form carries the number
 * only for the dual and the singular. 3-10 and 11+ need the figure in front.
 */
const SHOW_DIGIT = (n: number) => !(n === 1 || n === 2);

/**
 * A PRINTED DOCUMENT NEVER CARRIES A RELATIVE TIME. The sheet said «طُبعت في: أمس 10:12 ص», because
 * `formatDateTime` is written for a screen - and a screen is always now. Paper is not: the
 * prescription is read tomorrow, next week and at an audit in two years, and on that paper
 * «أمس» is not vague, it is FALSE the next morning. Absolute date and time, with the year, in the
 * product's own numerals.
 */
// The absolute stamp lives in lib/format now: one module decides formatting, and the sheet's own
// Intl.DateTimeFormat was the same fact decided in a second place.

function stamp(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? dmy(iso) : formatDateTimeAbsolute(d);
}

/** DD/MM/YYYY from an ISO date, read off the string: no Date parsing, so no timezone can move it. */
function dmy(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${m[3]}/${m[2]}/${m[1]}` : iso;
}

export function PrescriptionPrintSheet({
  detail,
  pharmacy,
  branch,
  patient,
  reference,
  paper = '80mm',
}: {
  detail: PrescriptionDetail;
  /** The pharmacy's own name, from the branch record. */
  pharmacy: string;
  branch?: string;
  patient: string | null;
  /** The prescription's own number, RX-YYYYMMDD-NNNN, as the API allocates it. */
  reference?: string | null;
  paper?: '80mm' | '58mm' | 'a5';
}) {
  const wide = paper === 'a5';
  const narrow = paper === '58mm';
  return (
    <div
      className={`receipt-print bg-print-paper mx-auto leading-relaxed text-print-ink ${
        wide
          ? 'w-[148mm] p-3 text-[11px]'
          : narrow
            ? 'w-[52mm] p-1.5 text-[10px]'
            : 'w-[72mm] p-3 text-[11px]'
      }`}
      dir="rtl"
      data-rx-print={paper}
    >
      <header className="border-b border-black pb-2 text-center">
        <p className="text-[13px] font-bold">{pharmacy}</p>
        {branch ? <p>{branch}</p> : null}
        <p className="mt-1 text-[12px] font-bold">{t('prescriptions.print_title')}</p>
        <p>
          {t('prescriptions.date')}:{' '}
          <span className="tabular-nums">{dmy(detail.prescription_date)}</span>
        </p>
      </header>

      <dl className="mt-2 space-y-0.5">
        <div className="flex gap-1">
          <dt className="font-bold">{t('prescriptions.patient')}:</dt>
          <dd>{patient ?? t('prescriptions.patient_missing')}</dd>
        </div>
        <div className="flex gap-1">
          <dt className="font-bold">{t('prescriptions.doctor_name')}:</dt>
          <dd>{detail.doctor_name}</dd>
        </div>
        <div className="flex gap-1">
          <dt className="font-bold">{t('prescriptions.doctor_license')}:</dt>
          <dd>{detail.doctor_license_no ?? '—'}</dd>
        </div>
        <div className="flex gap-1">
          <dt className="font-bold">
            {reference ? t('prescriptions.ref') : t('prescriptions.record_id')}:
          </dt>
          <dd className="tabular-nums">
            <span dir="ltr">{reference ?? detail.id.slice(0, 8).toUpperCase()}</span>
          </dd>
        </div>
      </dl>

      <table className="mt-2 w-full border-collapse text-[11px]">
        <thead>
          <tr className="border-y border-black">
            <th className="py-1 text-start">{t('prescriptions.medication')}</th>
            <th className="py-1 text-start">{t('prescriptions.quantity')}</th>
          </tr>
        </thead>
        <tbody>
          {detail.items.map((item) => (
            <tr key={item.id} className="border-b border-black/40">
              <td className="py-1">
                {west(item.trade_name_ar ?? item.trade_name)}
                <span className="block text-[10px]">({west(item.packaging_name_ar)})</span>
              </td>
              <td className="py-1">
                {/* FIGURES AND WORDS, because the words are what a person reads at the counter and
                    the figures are what a person counts. */}
                {/* AGREEMENT, NOT A DIGIT BESIDE A WORD. In Arabic the dual carries its own number
                    («علبتان») and so does the singular («علبة واحدة»), so «2 علبتان» says two twice
                    and «1 علبة واحدة» says one twice. The digit is printed only in the bands where
                    the word does not carry it - 3 to 10 («3 علب») and 11 and up («11 علبة») - and
                    `counted` supplies the form. Both renderings are in the pack for the owner's
                    call, because his market's convention is his to set. */}
                {SHOW_DIGIT(Number(item.prescribed_qty)) ? (
                  <span className="tabular-nums">{figure(item.prescribed_qty)}</span>
                ) : null}
                <span
                  className={
                    SHOW_DIGIT(Number(item.prescribed_qty)) ? 'block text-[10px]' : 'tabular-nums'
                  }
                >
                  {counted(Number(item.prescribed_qty), PACKS)}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {detail.notes && (
        <p className="mt-2">
          <span className="font-bold">{t('prescriptions.notes')}:</span> {detail.notes}
        </p>
      )}

      <footer className="mt-3 border-t border-black pt-2">
        <p>{t('prescriptions.signature')}</p>
        <p className="mt-2 text-[10px]">
          {t('prescriptions.printed_at')}:{' '}
          <span className="tabular-nums">{stamp(detail.created_at)}</span>
        </p>
      </footer>
    </div>
  );
}
