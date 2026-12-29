'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Ltr,
  Spinner,
} from '@pharmaos/ui';
import { useQuery } from '@tanstack/react-query';

import { getOperationalHealth, type OperationalHealth } from '@/lib/api';
import { formatCount, formatDateTime, formatPercent, formatQty } from '@/lib/format';
import { t, textForKey } from '@/lib/i18n';

// A `detail` IS A CODE, NOT A SENTENCE. The API sends identifiers - `printer_connect_failed`,
// `secondary_destination_missing` - so that a consumer can switch on them, and the screen owes the
// reader the words. Rendering the identifier raw put «الطابعة لا تستجيب — printer_connect_failed» in
// front of a pharmacy owner: legible, correct at the start, machine at the tail, and undecodable.
// A code renders as its sentence when the dictionary has one, and as itself only when it has none -
// the same rule as a placeholder: nothing machine-shaped reaches the screen when words exist.
function detailText(code: string | null | undefined): string | null {
  if (!code) return null;
  // Audit actions are dotted (`ereceipt.failed`), so their keys spell the dot as an underscore.
  const sentence =
    textForKey(`health.detail_${code}`) ?? textForKey(`health.detail_${code.replace(/\./g, '_')}`);
  return sentence ?? code;
}

// THE ENVIRONMENT IS AN ENUM TOO, and `production` is an English word in an Arabic row. Known values
// read in Arabic; an unknown one prints as it arrives, so a value this build does not know stays
// visible in a frame rather than going silent.
const ENVIRONMENT_KEY: Record<string, string> = {
  production: 'health.environment_production',
  staging: 'health.environment_staging',
  development: 'health.environment_development',
};

// THE API'S SERVICE `detail` IS A REASON WHEN SOMETHING IS WRONG AND AN ENGLISH SENTENCE WHEN NOTHING
// IS: a healthy simulator's detail reads "Real ETA credentials are configured." The fixture had been
// substituting Arabic for it, so every frame of this screen looked right while production showed
// English to a pharmacist. The healthy case is said here, from `mode` - which is an enum - and a
// failure is said from its reason. Nothing raw reaches the page either way.
function serviceNote(service: {
  mode: string;
  state: string;
  fail_closed_active: boolean;
  detail: string | null;
}): string | null {
  if (service.state === 'ready' && !service.fail_closed_active) {
    return textForKey(`health.service_note_${service.mode}`);
  }
  return detailText(service.detail);
}

/** Owner-facing operational health (Wave 1 §5).
 *
 * Every number here comes from one read-only API call that needs no internet:
 * database state, both backup destinations, disk, the two external queues (ETA
 * e-receipts, EDA track & trace), the printer, the app version and the newest
 * operational errors. The point is that the owner can answer "is my pharmacy's
 * system healthy?" without calling support. */

function formatHours(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  if (value < 1) return `${formatCount(Math.round(value * 60))} ${t('health.minutes_short')}`;
  // A FLOAT IS NOT A READING. Uptime arrived as 13.58333333333334 and the screen printed every
  // digit of it; hours are reported to one decimal, which is what a person can use.
  return `${formatQty(Math.round(value * 10) / 10)} ${t('health.hours_short')}`;
}

/** "512 MB / 1.5 GB (34%)": the pair is one run and it is isolated, the percent comes from the formatter. */
function DiskUsage({
  free,
  total,
  percent,
}: {
  free: number | null;
  total?: number | null;
  percent: number | null;
}) {
  // ONE UNIT SYSTEM ON ONE SCREEN. The card next door said «17.7 س» in Arabic while this one said
  // «4 ms» and «200 GB», and the percentage came before the figures it measures - three rules on one
  // page. Sizes read in Arabic units with the number first, and the percentage follows them.
  // THE PAIR IS ONE RUN. Two separate isolates let RTL put the total on the right, so the row read
  // «477 / 200» - total first - while the label promised free then total. One isolate keeps the order.
  return (
    <>
      <Ltr>
        {sizeAr(free)}
        {total === undefined || total === null ? null : <> / {sizeAr(total)}</>}
      </Ltr>{' '}
      ({formatPercent(percent, 0)})
    </>
  );
}

/** Bytes in Arabic units: the number is Latin and the unit is a word, so only the number is isolated. */
function sizeAr(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return '—';
  let size = bytes;
  let unit = 0;
  while (size >= 1024 && unit < 4) {
    size /= 1024;
    unit += 1;
  }
  const shown = size.toFixed(size >= 10 || unit === 0 ? 0 : 1);
  // A LITERAL PER UNIT, so check:i18n can prove each one exists. An array of key names read through a
  // variable is a key no author can see fail, which is the rule the dynamic-keys gate enforces.
  const label =
    unit === 0
      ? t('health.unit_b')
      : unit === 1
        ? t('health.unit_kb')
        : unit === 2
          ? t('health.unit_mb')
          : unit === 3
            ? t('health.unit_gb')
            : t('health.unit_tb');
  return `${shown} ${label}`;
}

// A STRETCHED PILL IS A CHART THAT SAYS ZERO PROGRESS. CardHeader is a column flex container, so its
// default `align-items: stretch` ran each state pill the full width of the card: four characters at one
// end of a long pale bar, which reads as a bar that has not filled rather than as a word. The pill is
// sized to its text, the way the users and roles screens draw «نشط».
function StateBadge({ ok, label }: { ok: boolean; label: string }) {
  return (
    <Badge tone={ok ? 'success' : 'danger'} className="self-start">
      {label}
    </Badge>
  );
}

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-border py-2 text-sm last:border-0">
      <span className="text-ink-muted">{label}</span>
      <span className="text-end font-medium text-ink">{value}</span>
    </div>
  );
}

// The API's job status is an enum; a screen that prints it raw says "(completed)" in the middle of
// an Arabic sentence. An unknown status is omitted rather than printed, so a value this build does
// not know cannot become visible copy.
const JOB_STATUS_KEY: Record<string, string> = {
  completed: 'health.job_completed',
  failed: 'health.job_failed',
  running: 'health.job_running',
};

function BackupCard({ data }: { data: OperationalHealth['backup'] }) {
  const primary = data.primary;
  const secondary = data.secondary;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('health.backup')}</CardTitle>
        <StateBadge ok={data.state === 'ok'} label={t(`health.backup_state_${data.state}`)} />
      </CardHeader>
      <CardContent>
        <Row
          label={t('health.backup_last_job')}
          value={
            data.last_job?.completed_at
              ? `${formatDateTime(data.last_job.completed_at)}${
                  data.last_job.status && JOB_STATUS_KEY[data.last_job.status]
                    ? ` (${t(JOB_STATUS_KEY[data.last_job.status]!)})`
                    : ''
                }`
              : t('health.backup_never')
          }
        />
        <Row
          label={t('health.backup_newest')}
          value={primary.newest_file ? primary.newest_file : t('health.backup_never')}
        />
        <Row label={t('health.backup_age')} value={formatHours(primary.newest_age_hours)} />
        <Row
          label={t('health.backup_checksum')}
          value={
            primary.newest_checksum_ok === null ? (
              '—'
            ) : (
              <StateBadge
                ok={primary.newest_checksum_ok}
                label={t(primary.newest_checksum_ok ? 'health.ok' : 'health.corrupt')}
              />
            )
          }
        />
        <Row
          label={t('health.backup_secondary')}
          value={
            secondary
              ? `${secondary.path} — ${secondary.backup_count} (${formatHours(
                  secondary.newest_age_hours,
                )})`
              : t('health.backup_secondary_none')
          }
        />
        {/* A WARNING SAID TWICE TEACHES THE READER TO SKIM BOTH. The API builds `verdicts` FROM these
            issues, so every issue here is already a line in the page's attention list above - the two
            banners carried the same sentence, one above the other. The page list is the one place that
            explains what is wrong; this card keeps its state badge and its rows. */}
      </CardContent>
    </Card>
  );
}

export default function SystemHealthPage() {
  const query = useQuery({
    queryKey: ['operational-health'],
    queryFn: getOperationalHealth,
    refetchInterval: 60_000,
  });

  if (query.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  if (query.isError || !query.data) {
    return (
      <div className="space-y-4 py-10 text-center">
        <p className="text-ink-muted">{t('health.load_error')}</p>
        <Button onClick={() => void query.refetch()}>{t('health.refresh')}</Button>
      </div>
    );
  }

  const data = query.data;
  const dbOk = data.database.status === 'ready';
  const external = data.external_operations;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{t('health.title')}</h1>
          <p className="text-sm text-ink-muted">{t('health.subtitle')}</p>
        </div>
        <div className="flex items-center gap-3">
          {/* THE BADGE IS NOT ALLOWED TO CONTRADICT THE BANNER. `overall` is 'ok' unless a verdict
              is critical (operational_health.py), so a warning verdict arrives with overall 'ok' and
              the page said «كل شيء سليم» directly above a box telling the owner to look at
              something. The badge now reads the verdicts it is drawn next to. */}
          {data.overall === 'ok' && data.verdicts.length > 0 ? (
            <Badge tone="warning">{t('health.attention')}</Badge>
          ) : (
            <StateBadge ok={data.overall === 'ok'} label={t(`health.overall_${data.overall}`)} />
          )}
          <Button variant="outline" onClick={() => void query.refetch()}>
            {t('health.refresh')}
          </Button>
        </div>
      </div>

      {data.verdicts.length > 0 && (
        <div className="rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3 text-sm text-warning-ink">
          <p className="mb-1 font-semibold">{t('health.attention')}</p>
          <ul className="space-y-1">
            {data.verdicts.map((verdict, index) => (
              <li key={`${verdict.code}-${index}`}>
                {(() => {
                  // The verdict's own sentence, then the detail's sentence only when it adds
                  // something. `printer_unreachable` with `printer_connect_failed` says the same
                  // thing twice, so the line reads once; a detail with words of its own still lands.
                  const sentence = t(`health.verdict_${verdict.code}`, verdict.context ?? {});
                  const extra = detailText(verdict.detail);
                  return extra && extra !== sentence ? `${sentence} — ${extra}` : sentence;
                })()}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t('health.database')}</CardTitle>
            <StateBadge
              ok={dbOk}
              label={t(dbOk ? 'health.database_ready' : 'health.database_unavailable')}
            />
          </CardHeader>
          <CardContent>
            {/* A MIGRATION ID IS NOT A READING. This row put `20261219000400 / 20261219000400` on a
                pharmacist's screen - fourteen digits, the same value twice, no explanation. The row says
                what it means: matched, or the two numbers when they do not match, because then the
                numbers are the evidence. */}
            <Row
              label={t('health.schema')}
              value={
                data.database.schema_version &&
                data.database.schema_version === data.database.expected_schema ? (
                  t('health.schema_match')
                ) : data.database.schema_version || data.database.expected_schema ? (
                  <Ltr>{`${data.database.schema_version ?? '—'} / ${data.database.expected_schema ?? '—'}`}</Ltr>
                ) : (
                  '—'
                )
              }
            />
            <Row
              label={t('health.latency')}
              value={
                data.database.latency_ms === null ? (
                  '—'
                ) : (
                  <Ltr>{`${formatCount(data.database.latency_ms)} ${t('health.unit_ms')}`}</Ltr>
                )
              }
            />
            {data.database.reason && (
              <Row label={t('health.reason')} value={detailText(data.database.reason)} />
            )}
          </CardContent>
        </Card>

        <BackupCard data={data.backup} />

        <Card>
          <CardHeader>
            <CardTitle>{t('health.disk')}</CardTitle>
            <StateBadge
              ok={(data.disk.backups.free_bytes ?? 0) >= data.disk.min_free_bytes}
              label={t('health.disk_state')}
            />
          </CardHeader>
          <CardContent>
            <Row
              label={t('health.disk_data')}
              value={
                <DiskUsage
                  free={data.disk.data.free_bytes}
                  total={data.disk.data.total_bytes}
                  percent={data.disk.data.free_percent}
                />
              }
            />
            <Row
              label={t('health.disk_backups')}
              value={
                <DiskUsage
                  free={data.disk.backups.free_bytes}
                  total={data.disk.backups.total_bytes}
                  percent={data.disk.backups.free_percent}
                />
              }
            />
            {data.disk.secondary && (
              <Row
                label={t('health.disk_secondary')}
                value={
                  <DiskUsage
                    free={data.disk.secondary.free_bytes}
                    percent={data.disk.secondary.free_percent}
                  />
                }
              />
            )}
            <Row
              label={t('health.disk_minimum')}
              value={<Ltr>{sizeAr(data.disk.min_free_bytes)}</Ltr>}
            />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>{t('health.external_ops')}</CardTitle>
            {/* A FAILURE IS NOT A PENDING COUNT. This badge read `total_pending === 0`, so three
                failed and nothing pending was a green badge saying «في الانتظار: 0» directly above a
                row reading 0 / 3 - success on the screen whose job is to say something is wrong.
                Failures decide the badge, and the number it shows is the non-zero one. */}
            <StateBadge
              ok={external.total_pending === 0 && (external.total_failed ?? 0) === 0}
              label={
                (external.total_failed ?? 0) > 0
                  ? t('health.external_failed', { count: external.total_failed ?? 0 })
                  : t('health.external_pending', { count: external.total_pending })
              }
            />
          </CardHeader>
          <CardContent>
            <Row
              label={t('health.eta_queue')}
              value={
                <Ltr>
                  {external.ereceipt.pending} / {external.ereceipt.failed}
                </Ltr>
              }
            />
            <Row
              label={t('health.eda_queue')}
              value={
                <Ltr>
                  {external.tt_events.pending} / {external.tt_events.failed}
                </Ltr>
              }
            />
            {external.ereceipt.last_error && (
              <Row label={t('health.last_error')} value={external.ereceipt.last_error} />
            )}
            {external.tt_events.last_error && (
              <Row label={t('health.last_error')} value={external.tt_events.last_error} />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>{t('health.services')}</CardTitle>
          </CardHeader>
          <CardContent>
            <Row
              label="ETA"
              value={
                <span className="flex items-center gap-2">
                  {t(`health.mode_${data.services.eta.mode}`)}
                  {data.services.eta.fail_closed_active && (
                    <Badge tone="danger">{t('health.fail_closed')}</Badge>
                  )}
                </span>
              }
            />
            <Row
              label="EDA"
              value={
                <span className="flex items-center gap-2">
                  {t(`health.mode_${data.services.eda.mode}`)}
                  {data.services.eda.fail_closed_active && (
                    <Badge tone="danger">{t('health.fail_closed')}</Badge>
                  )}
                </span>
              }
            />
            {(() => {
              // TWO SERVICES IN THE SAME MODE SAY THE SAME SENTENCE, and printing it twice is noise
              // a reader has to check for a difference that is not there. It is said once.
              const etaNote = serviceNote(data.services.eta);
              const edaNote = serviceNote(data.services.eda);
              const shared = etaNote !== null && etaNote === edaNote;
              return (
                <>
                  {etaNote && !shared && (
                    <p className="pt-2 text-xs leading-6 text-ink-muted">{etaNote}</p>
                  )}
                  {edaNote && (
                    <p className={`${shared ? 'pt-2' : ''} text-xs leading-6 text-ink-muted`}>
                      {edaNote}
                    </p>
                  )}
                </>
              );
            })()}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>{t('health.printer')}</CardTitle>
            <StateBadge
              ok={!data.printer.configured || data.printer.reachable === true}
              label={t(
                !data.printer.configured
                  ? 'health.printer_not_configured'
                  : data.printer.reachable
                    ? 'health.reachable'
                    : 'health.unreachable',
              )}
            />
          </CardHeader>
          <CardContent>
            <Row
              label={t('health.printer_address')}
              value={data.printer.configured ? `${data.printer.host}:${data.printer.port}` : '—'}
            />
            {data.printer.detail && (
              <Row label={t('health.detail')} value={detailText(data.printer.detail)} />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>{t('health.app')}</CardTitle>
          </CardHeader>
          <CardContent>
            <Row label={t('health.version')} value={data.app.version} />
            <Row
              label={t('health.environment')}
              value={
                ENVIRONMENT_KEY[data.app.environment]
                  ? t(ENVIRONMENT_KEY[data.app.environment]!)
                  : data.app.environment
              }
            />
            <Row label={t('health.uptime')} value={formatHours(data.app.uptime_seconds / 3600)} />
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{t('health.recent_errors')}</CardTitle>
        </CardHeader>
        <CardContent>
          {data.recent_errors.length === 0 ? (
            <p className="text-sm text-ink-muted">{t('health.no_errors')}</p>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-xs text-ink-muted">
                  <th className="py-1 text-start">{t('health.error_time')}</th>
                  <th className="py-1 text-start">{t('health.error_action')}</th>
                  <th className="py-1 text-start">{t('health.error_message')}</th>
                </tr>
              </thead>
              <tbody>
                {data.recent_errors.map((row, index) => (
                  <tr key={`${row.at}-${index}`} className="border-t border-border">
                    <td className="py-1 text-ink-muted">{row.at ? formatDateTime(row.at) : '—'}</td>
                    <td className="py-1 font-medium">{detailText(row.action)}</td>
                    <td className="py-1 text-ink-muted">{row.message ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
