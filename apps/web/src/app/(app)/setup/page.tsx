'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Ltr,
  Spinner,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';

import { CopyButton } from '@/components/copy-button';
import { LicenseUploadButton } from '@/components/license-upload';
import {
  ApiRequestError,
  configurePrinter,
  discoverPrinters,
  confirmPrinterTest,
  createTill,
  finishSetup,
  getCurrentTill,
  getLicenseStatus,
  getPrinterState,
  getSetupReadiness,
  importCatalog,
  listBranches,
  testPrinter,
  type CatalogImportReport,
  type DiscoveredPrinter,
  type PrinterTestState,
  type ReadinessAction,
  type ReadinessCheck,
} from '@/lib/api';
import { ITEMS, counted } from '@/lib/arabic-count';
import { useAuth } from '@/lib/auth-store';
import { t } from '@/lib/i18n';
import {
  SETUP_STEP_KEYS,
  isReachable,
  resolveStep,
  shouldClearPick,
  stepForNextAction,
  stepIndex,
  type SetupStepKey,
} from '@/lib/setup-steps';
import { toast } from '@/lib/toast-store';

/**
 * Counter setup — the screen a pharmacy owner runs once, with no developer.
 *
 * Design rules from the brief, applied literally:
 *   * Arabic first, one action per step. The step shown is the FIRST thing the
 *     device says is missing, so nobody has to work out the order.
 *   * No codes, no file paths, no commands on screen. Errors are sentences that
 *     say what to do next (the code only goes to the console).
 *   * No green unless the device verified it. The last step reads the same
 *     readiness report the finish gate uses, and "finish" is refused while
 *     anything blocking is open — the button and the server agree.
 *
 * The printer step is the one that cannot be finished by software: it prints a
 * real Arabic sheet and asks the person holding it. That answer is recorded, and
 * a new test clears it, because a confirmation is about the paper it was given.
 */

/* THE ACTION IS A KEY, AND THE MAP IS TOTAL OVER THE API'S OWN UNION.
 *
 * This was `t(`setup.action.${check.action}`)`, and `t()` returns its own key when the dictionary
 * has no entry - so when the server grew `repair_database`, the check that only appears when the
 * database itself fails printed «setup.action.repair_database» where a sentence belongs. No pack
 * saw it because that row needs a failing database to render, and every frame of this screen was
 * taken on a healthy one.
 *
 * A `Record<ReadinessAction, string>` makes the same omission a compile error instead of a Latin
 * key in Arabic: the next action the server adds fails typecheck here until it has words. The
 * strings are literal, so check:i18n can prove each one exists in both dictionaries.
 */
const SETUP_ACTION_COPY: Record<ReadinessAction, string> = {
  activate_license: 'setup.action.activate_license',
  repair_database: 'setup.action.repair_database',
  create_owner: 'setup.action.create_owner',
  create_branch: 'setup.action.create_branch',
  create_till: 'setup.action.create_till',
  set_printer: 'setup.action.set_printer',
  test_print: 'setup.action.test_print',
  import_catalog: 'setup.action.import_catalog',
  export_backup_key: 'setup.action.export_backup_key',
  contact_supplier: 'setup.action.contact_supplier',
};

function errorText(error: unknown): string {
  if (error instanceof ApiRequestError) {
    const key = `errors.${error.code}`;
    const translated = t(key);
    // t() returns the key itself when it has no entry.
    return translated === key ? t('setup.errors.generic') : translated;
  }
  return t('setup.errors.generic');
}

function StatusBadge({ status }: { status: ReadinessCheck['status'] }) {
  const tone =
    status === 'verified'
      ? 'success'
      : status === 'warning'
        ? 'warning'
        : status === 'failed'
          ? 'danger'
          : 'neutral';
  return <Badge tone={tone}>{t(`setup.status.${status}`)}</Badge>;
}

// HOW MANY REJECTIONS THE PREVIEW PRINTS. A file can carry hundreds, and a screen that lists them
// all buries the count that matters; the remainder is stated as a number so nothing looks complete
// when it is not.
const REJECTIONS_SHOWN = 5;

export default function SetupPage() {
  const qc = useQueryClient();
  const canFinish = useAuth((s) => s.hasPermission('settings.users'));
  const canViewSettings = useAuth((s) => s.hasPermission('settings.view'));
  const [label, setLabel] = useState('');
  const [host, setHost] = useState('');
  const [port, setPort] = useState('9100');
  // THE PREVIEW AND THE RESULT ARE THE SCREEN'S STATE, NOT A JOB'S. The import is synchronous
  // now (POST /catalog/import): a dry run answers what the file would do, an apply answers what it
  // did, and there is no background job to resume - which is why the interrupted/recover branch
  // this screen used to carry is gone rather than re-pointed at a new URL. A file that will not
  // parse returns its reasons in the same response.
  const [preview, setPreview] = useState<CatalogImportReport | null>(null);
  const [applied, setApplied] = useState<CatalogImportReport | null>(null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  // The address fields are the fallback, not the first thing on screen: they
  // open only when the scan did not find the printer.
  const [manualPrinter, setManualPrinter] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const readinessQuery = useQuery({ queryKey: ['setup-readiness'], queryFn: getSetupReadiness });
  // THE DEVICE CODE THE LICENCE IS ISSUED AGAINST. Step 1 asks for a licence file and this screen
  // never showed what a person has to send to get one: an owner who has just installed the product
  // has the file on a vendor's desk, not on the disk, and the one value that request needs is the
  // hardware id - which the settings screen shows and the first-run step did not. Read here, not
  // copied from the settings page, because a screen that shows a value must own the read that
  // produced it.
  const licenseQuery = useQuery({
    queryKey: ['license-status'],
    queryFn: getLicenseStatus,
    enabled: stepForNextAction(readinessQuery.data?.next_action) === 'license',
  });
  const printerQuery = useQuery({ queryKey: ['printer-state'], queryFn: getPrinterState });
  const tillQuery = useQuery({ queryKey: ['current-till'], queryFn: getCurrentTill });
  // The scan takes a few seconds and changes nothing, so it is cached and re-run
  // only when the person asks. Nothing is marked ready from it: finding a printer
  // is not printing on it.
  const discovery = useQuery({
    queryKey: ['printer-discovery'],
    queryFn: discoverPrinters,
    staleTime: 60_000,
  });

  const report = readinessQuery.data;
  // THE STRIP IS NAVIGATION, so the screen needs a place to keep what the owner
  // picked. `derived` is the step the server's one outstanding action belongs to - the
  // furthest the wizard has reached - and every step up to it is reachable, whether or
  // not it is finished, because the reason an owner goes back is usually that something
  // in it was wrong. A step ahead of it stays text: the wizard cannot jump someone to a
  // step the device is not at yet.
  const derived = stepForNextAction(report?.next_action);
  const [pickedStep, setPickedStep] = useState<SetupStepKey | null>(null);
  // The rule lives in lib/setup-steps.ts so it is tested without a DOM: a clamp that
  // exists only inside a click handler is a rule nothing can assert.
  const step = resolveStep(derived, pickedStep);
  const current = stepIndex(step) + 1;
  // When the server moves the wizard PAST the step the owner went back to, the detour is over and
  // the wizard shows where the device now is. A readiness change that does not pass their step
  // leaves them where they are: a background refresh is not a reason to move a person who is
  // halfway through correcting something. The rule is pure and tested in lib/setup-steps.ts.
  const previousDerived = useRef<SetupStepKey | null>(null);
  useEffect(() => {
    if (shouldClearPick(previousDerived.current, derived, pickedStep)) setPickedStep(null);
    previousDerived.current = derived;
  }, [derived, pickedStep]);

  // A stable identity, because the import poll below depends on it: a fresh function every render
  // would restart the 1.5s interval on every render, which is a poll that never fires.
  const refresh = useCallback(() => {
    void qc.invalidateQueries({ queryKey: ['setup-readiness'] });
    void qc.invalidateQueries({ queryKey: ['printer-state'] });
    void qc.invalidateQueries({ queryKey: ['current-till'] });
  }, [qc]);

  // Prefill the printer fields with what the device already has, so a person
  // fixing a typo does not retype the address.
  const printer = printerQuery.data;
  // THE PRINTER'S TARGET IS A SECOND HOP THE PAYLOAD MAY NOT CARRY. `printer?.target.configured`
  // stopped at the payload, so a 200 whose body carried no `target` threw in the prefill effect below
  // and again on the test button - the HALF shape the sweep's header describes, and the one a reader
  // passes over because the `?.` is there. Bound once, here, where the read is.
  const printerConfigured = printer?.target?.configured ?? false;
  useEffect(() => {
    const target = printer?.target ?? null;
    if (target?.configured && !host) {
      setHost(target.host ?? '');
      setPort(String(target.port ?? 9100));
    }
  }, [printer, host]);

  const saveTill = useMutation({
    mutationFn: () => createTill({ label: label.trim() || undefined }),
    onSuccess: () => {
      toast.success(t('setup.till.saved'));
      setLabel('');
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });

  const savePrinter = useMutation({
    mutationFn: () =>
      configurePrinter({ printer_host: host.trim(), printer_port: Number(port) || 9100 }),
    onSuccess: () => {
      toast.success(t('setup.printer.saved'));
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });

  const choosePrinter = useMutation({
    mutationFn: (found: DiscoveredPrinter) => {
      const target = found.raw_port ?? 9100;
      setHost(found.host);
      setPort(String(target));
      return configurePrinter({ printer_host: found.host, printer_port: target });
    },
    onSuccess: () => {
      toast.success(t('setup.printer.saved'));
      refresh();
      void qc.invalidateQueries({ queryKey: ['printer-discovery'] });
    },
    onError: (e) => toast.error(errorText(e)),
  });

  const printTest = useMutation({
    mutationFn: testPrinter,
    onSuccess: (result) => {
      toast.success(t('setup.printer.sent'));
      if (result.unsupported_chars > 0) {
        // Characters the printer has no glyph for print as boxes: the sheet is
        // not right even though the bytes went out.
        toast.error(t('setup.printer.why.owner_said_no'));
      }
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });

  const confirm = useMutation({
    mutationFn: (printedOk: boolean) => confirmPrinterTest(printedOk),
    onSuccess: (_result, printedOk) => {
      if (printedOk) {
        toast.success(t('setup.printer.verified'));
      } else {
        toast.error(t('setup.printer.why.owner_said_no'));
      }
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });

  // THE BRANCH IS NAMED ON SCREEN, NOT ASSUMED. The old route resolved the branch from the
  // device; this one takes a branch_id, and an import into the wrong branch is stock in the wrong
  // place. The setup flow has exactly one branch at this point, so the screen says which one it is
  // and refuses to import until it knows.
  const branchesQuery = useQuery({ queryKey: ['setup-branches'], queryFn: listBranches });
  const importBranch = (branchesQuery.data ?? [])[0] ?? null;

  const previewImport = useMutation({
    mutationFn: (file: File) => {
      if (!importBranch) throw new Error('no branch');
      return importCatalog(file, importBranch.id, true);
    },
    onSuccess: (result) => setPreview(result),
    onError: (e) => toast.error(errorText(e)),
  });

  const applyImport = useMutation({
    mutationFn: (file: File) => {
      if (!importBranch) throw new Error('no branch');
      return importCatalog(file, importBranch.id, false);
    },
    onSuccess: (result) => {
      setApplied(result);
      setPreview(null);
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });

  const finish = useMutation({
    mutationFn: finishSetup,
    onSuccess: () => {
      toast.success(t('setup.ready.finished'));
      refresh();
    },
    onError: (e) => {
      // The server refuses to finish while something blocking is open, and says
      // which keys. A generic "something went wrong" would leave the owner with
      // no idea what to do, so name the open items in his own words instead.
      const open = (report?.checks ?? []).filter(
        (check) => check.blocking && (check.status === 'pending' || check.status === 'failed'),
      );
      if (open.length > 0) {
        toast.error(
          t('setup.ready.not_yet', {
            items: open.map((check) => t(`setup.check.${check.key}`)).join('، '),
          }),
        );
        return;
      }
      toast.error(errorText(e));
    },
  });

  const onFile = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    setPendingFile(file);
    setPreview(null);
    setApplied(null);
    previewImport.mutate(file);
  };

  const test = printer?.test;

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">{t('setup.title')}</h1>
        <p className="mt-1 text-sm text-ink-muted">{t('setup.intro')}</p>
      </div>

      {/* No separator glyph between steps. There were five dashes for five steps,
          so one always labelled nothing, and because the dash sat inside the last
          step of each line it stranded at the end of a wrapped line at 390 with
          the step it was separating starting the next one. The numbers already
          say the order; the gap says where one step ends. */}
      <ol className="flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-ink-muted">
        {SETUP_STEP_KEYS.map((key, index) => {
          const done = index < stepIndex(step);
          const active = index === stepIndex(step);
          const reached = isReachable(derived, key);
          const face = (
            <>
              <span
                className={
                  'flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs font-bold ' +
                  (done
                    ? 'border-success bg-success-soft text-success-ink'
                    : active
                      ? 'border-primary-500 bg-primary-50 text-primary-700'
                      : 'border-border bg-panel text-ink-faint')
                }
              >
                {done ? '✓' : index + 1}
              </span>
              {/* CURRENT VERSUS UPCOMING IS NOT COLOUR ALONE. Both carry a number; the difference
                  used to be hue and tint. The current step's label is underlined and bold, which is
                  a shape, so it survives a monochrome screen and a reader who cannot tell the two
                  tints apart. */}
              <span
                className={
                  active ? 'font-semibold text-ink underline decoration-2 underline-offset-4' : ''
                }
              >
                {t(`setup.step.${key}`)}
              </span>
            </>
          );
          return (
            <li key={key} className="flex items-center">
              {reached ? (
                // A BUTTON, NOT A PICTURE OF ONE. The strip drew five spans, so a first-run
                // owner who mistyped the counter name could not go back and the only route
                // to a correction was a support call. The 44px floor comes from min-h-11 /
                // min-w-11, the same pair the top bar uses, so the pressable area is a
                // finger's even though the visible face is two lines of small text.
                <button
                  type="button"
                  onClick={() => setPickedStep(key)}
                  aria-current={active ? 'step' : undefined}
                  className="flex min-h-11 min-w-11 items-center gap-2 rounded-[var(--radius-sm)] px-1 text-start focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none"
                >
                  {face}
                </button>
              ) : (
                // Not reachable yet: text, with the reason in words rather than in a
                // cursor. A span that looks like the four buttons beside it and does
                // nothing reads as broken, so it says what it is.
                <span className="flex min-h-11 items-center gap-2 px-1">
                  {face}
                  <span className="sr-only">{t('setup.step.not_yet')}</span>
                </span>
              )}
            </li>
          );
        })}
      </ol>

      {readinessQuery.isPending && (
        <Card>
          <CardContent className="flex items-center gap-3 pt-6 text-sm text-ink-muted">
            <Spinner /> {t('setup.loading')}
          </CardContent>
        </Card>
      )}

      {/* 1 — the licence */}
      {step === 'license' && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              {t('setup.step_of', { n: current, total: SETUP_STEP_KEYS.length })} ·{' '}
              {t('setup.step.license')}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 pt-0">
            <p className="text-sm text-ink-muted">{t('setup.license.body')}</p>
            <div className="rounded-[var(--radius-md)] border border-border bg-surface p-3 text-center">
              <div className="text-xs text-ink-muted">{t('setup.license.hwid_label')}</div>
              {licenseQuery.isLoading ? (
                <div className="flex items-center justify-center gap-2 py-2 text-ink-muted">
                  <Spinner />
                </div>
              ) : licenseQuery.data?.hwid ? (
                <div className="mt-1 flex flex-wrap items-center justify-center gap-2">
                  <Ltr>
                    <span className="text-lg font-bold tracking-wider text-ink tabular-nums">
                      {licenseQuery.data.hwid}
                    </span>
                  </Ltr>
                  <CopyButton value={licenseQuery.data.hwid} label={t('setup.license.hwid_copy')} />
                </div>
              ) : (
                <div className="mt-1 space-y-2">
                  <p className="text-sm text-danger">{t('setup.license.hwid_unavailable')}</p>
                  <Button variant="outline" size="sm" onClick={() => void licenseQuery.refetch()}>
                    {t('common.retry')}
                  </Button>
                </div>
              )}
              <p className="mt-2 text-xs leading-6 text-ink-muted">
                {t('setup.license.hwid_help')}
              </p>
            </div>
            <LicenseUploadButton onActivated={refresh} />
          </CardContent>
        </Card>
      )}

      {/* 2 — the counter */}
      {step === 'till' && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              {t('setup.step_of', { n: current, total: SETUP_STEP_KEYS.length })} ·{' '}
              {t('setup.step.till')}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 pt-0">
            <p className="text-sm text-ink-muted">{t('setup.till.body')}</p>
            {tillQuery.data?.till ? (
              <p className="text-sm text-success">
                {t('setup.till.exists', { label: tillQuery.data.till.label })}
              </p>
            ) : (
              <>
                <div className="space-y-2">
                  <Label htmlFor="till-label">{t('setup.till.label')}</Label>
                  <Input
                    aria-label={t('setup.till.label')}
                    id="till-label"
                    value={label}
                    placeholder={t('setup.till.placeholder')}
                    onChange={(e) => setLabel(e.target.value)}
                  />
                </div>
                <Button size="lg" disabled={saveTill.isPending} onClick={() => saveTill.mutate()}>
                  {saveTill.isPending ? <Spinner /> : null}
                  {t('setup.till.save')}
                </Button>
              </>
            )}
          </CardContent>
        </Card>
      )}

      {/* 3 — the printer: found, not typed */}
      {step === 'printer' && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              {t('setup.step_of', { n: current, total: SETUP_STEP_KEYS.length })} ·{' '}
              {t('setup.step.printer')}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 pt-0">
            <p className="text-sm text-ink-muted">{t('setup.printer.find_body')}</p>

            {discovery.isPending ? (
              <p className="flex items-center gap-2 text-sm text-ink-muted">
                <Spinner /> {t('setup.printer.searching')}
              </p>
            ) : null}

            {discovery.data ? (
              discovery.data.reason === 'no_local_network' ? (
                <p className="rounded-md bg-warning-soft p-3 text-sm text-warning-ink">
                  {t('setup.printer.no_network')}
                </p>
              ) : discovery.data.printers.length === 0 ? (
                <div className="rounded-md bg-warning-soft p-3 text-sm text-warning-ink">
                  <p className="font-medium">{t('setup.printer.none_title')}</p>
                  <p className="mt-1">{t('setup.printer.none_help')}</p>
                </div>
              ) : (
                <ul className="divide-y divide-border">
                  {discovery.data.printers.map((found) => (
                    <li
                      key={found.host}
                      className="flex flex-wrap items-center justify-between gap-3 py-3"
                    >
                      <div className="min-w-0">
                        <p className="truncate font-medium text-ink">
                          {found.name ?? t('setup.printer.unnamed', { host: found.host })}
                        </p>
                        <p className="text-xs text-ink-muted">
                          {found.state === 'ready'
                            ? t('setup.printer.state_ready')
                            : t('setup.printer.state_needs_driver')}
                          {found.is_configured ? ` · ${t('setup.printer.current')}` : ''}
                        </p>
                      </div>
                      <Button
                        size="sm"
                        variant={found.is_configured ? 'outline' : 'primary'}
                        disabled={
                          found.state !== 'ready' || choosePrinter.isPending || found.is_configured
                        }
                        onClick={() => choosePrinter.mutate(found)}
                      >
                        {choosePrinter.isPending && choosePrinter.variables?.host === found.host ? (
                          <Spinner />
                        ) : null}
                        {found.is_configured
                          ? t('setup.printer.chosen')
                          : t('setup.printer.choose')}
                      </Button>
                    </li>
                  ))}
                </ul>
              )
            ) : null}

            {discovery.data ? (
              <Button
                variant="ghost"
                size="sm"
                disabled={discovery.isFetching}
                onClick={() => void discovery.refetch()}
              >
                {discovery.isFetching ? <Spinner /> : null}
                {t('setup.printer.rescan')}
              </Button>
            ) : null}

            {manualPrinter ? (
              <div className="space-y-3 border-t border-border pt-4">
                <p className="text-sm text-ink-muted">{t('setup.printer.manual_help')}</p>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <div className="space-y-2 sm:col-span-2">
                    <Label htmlFor="printer-host">{t('setup.printer.host')}</Label>
                    <Input
                      aria-label={t('setup.printer.host')}
                      id="printer-host"
                      value={host}
                      dir="ltr"
                      placeholder="192.168.1.50"
                      onChange={(e) => setHost(e.target.value)}
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="printer-port">{t('setup.printer.port')}</Label>
                    <Input
                      aria-label={t('setup.printer.port')}
                      id="printer-port"
                      value={port}
                      dir="ltr"
                      onChange={(e) => setPort(e.target.value)}
                    />
                  </div>
                </div>
                <Button
                  variant="outline"
                  disabled={savePrinter.isPending || !host.trim()}
                  onClick={() => savePrinter.mutate()}
                >
                  {savePrinter.isPending ? <Spinner /> : null}
                  {t('setup.printer.save')}
                </Button>
              </div>
            ) : (
              // A CONTROL THAT READS AS A STATUS LINE. This is the only route to typing the
              // printer's address, and it was a ghost button labelled «لم أجد الطابعة» - a sentence
              // a person reads as the result of the search, not as something to press - while the
              // loudest thing on the step was «اطبع ورقة تجربة», which cannot work on a printer
              // that was never configured. An outline button with a verb. (This fix was written at
              // c8c6dcdf and the union brought the old control back; it is re-applied here.)
              <Button variant="outline" size="sm" onClick={() => setManualPrinter(true)}>
                {t('setup.printer.enter_manually')}
              </Button>
            )}

            <div className="border-t border-border pt-4">
              <Button
                size="lg"
                disabled={printTest.isPending || !printerConfigured}
                onClick={() => printTest.mutate()}
              >
                {printTest.isPending ? <Spinner /> : null}
                {printTest.isPending ? t('setup.printer.testing') : t('setup.printer.test')}
              </Button>

              {test && (
                <TestOutcome
                  test={test}
                  onAnswer={(ok) => confirm.mutate(ok)}
                  busy={confirm.isPending}
                />
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {/* 4 — the item file */}
      {step === 'catalog' && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              {t('setup.step_of', { n: current, total: SETUP_STEP_KEYS.length })} ·{' '}
              {t('setup.step.catalog')}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 pt-0">
            <p className="text-sm text-ink-muted">{t('setup.catalog.body')}</p>
            {/* WHAT THE FILE MUST CONTAIN. The step asked for an Excel file and said nothing about
                its shape, while `docs/cutover-export-format.md` states it exactly - a sheet named
                `Items`, `TradeName` and `Qty`, and cost, lot and expiry on every row with stock.
                A pharmacist arriving from another system has that workbook in hand and no way to
                tell whether it fits. */}
            <p className="text-xs leading-6 text-ink-muted">{t('setup.catalog.columns')}</p>
            {/* THE OTHER PATH, NAMED WHERE THE OPERATOR IS STANDING. A catalogue workbook fills the
                catalogue; the stock that gets dispensed arrives through the Cutover Import, and the
                two are one sentence apart so nobody reads a demo quantity as their opening stock. */}
            <div className="rounded-md border border-ink-muted/30 p-3">
              <p className="text-sm font-semibold text-ink">{t('setup.catalog.cutover_title')}</p>
              <p className="mt-1 text-sm text-ink-muted">{t('setup.catalog.cutover_body')}</p>
              <p className="mt-1 text-xs text-ink-muted" dir="ltr">
                {t('setup.catalog.cutover_command')}
              </p>
              <p className="mt-1 text-xs text-ink-muted">{t('setup.catalog.cutover_format')}</p>
            </div>
            {/* THE PREVIEW COMES FROM THE SAME CALL AS THE IMPORT. A dry run is this route with
                dry_run=true, so the preview and the commit cannot disagree about what a row means;
                the reader sees the rejections with their spreadsheet row numbers while the file is
                still only a file. */}
            {preview && preview.outcome === 'preview' && (
              <div className="space-y-3">
                <p className="text-sm font-semibold text-ink">{t('setup.catalog.preview_title')}</p>
                <ul className="space-y-1 text-sm text-ink-muted">
                  <li>{t('setup.catalog.preview_rows', { total: String(preview.total) })}</li>
                  <li>
                    {t('setup.catalog.preview_plan', {
                      create: String(preview.to_create ?? 0),
                      update: String(preview.to_update ?? 0),
                    })}
                  </li>
                  {(preview.batches ?? 0) > 0 && (
                    <li>
                      {t('setup.catalog.preview_batches', {
                        count: String(preview.batches),
                        qty: preview.quantity_total,
                      })}
                    </li>
                  )}
                  {(preview.requires_prescription_defaulted ?? 0) > 0 && (
                    <li className="text-warning">
                      {t('setup.catalog.defaulted_prescription', {
                        count: String(preview.requires_prescription_defaulted ?? 0),
                      })}
                    </li>
                  )}
                </ul>
                {preview.rejected.length > 0 && (
                  <div className="space-y-1">
                    <p className="text-sm text-danger">
                      {t('setup.catalog.rejected_title', {
                        count: String(preview.rejected.length),
                      })}
                    </p>
                    <ul className="space-y-1 text-xs text-ink-muted">
                      {preview.rejected.slice(0, REJECTIONS_SHOWN).map((row) => (
                        <li key={row.row}>
                          {t('setup.catalog.rejected_row', {
                            row: String(row.row),
                            reason: row.reason,
                          })}
                        </li>
                      ))}
                    </ul>
                    {preview.rejected.length > REJECTIONS_SHOWN && (
                      <p className="text-xs text-ink-muted">
                        {t('setup.catalog.rejected_more', {
                          count: String(preview.rejected.length - REJECTIONS_SHOWN),
                        })}
                      </p>
                    )}
                  </div>
                )}
                <div className="flex flex-wrap gap-3">
                  <Button
                    size="lg"
                    disabled={
                      applyImport.isPending ||
                      (preview.to_create ?? 0) + (preview.to_update ?? 0) === 0
                    }
                    onClick={() => pendingFile && applyImport.mutate(pendingFile)}
                  >
                    {applyImport.isPending ? <Spinner /> : null}
                    {t('setup.catalog.apply')}
                  </Button>
                  <Button
                    variant="outline"
                    disabled={applyImport.isPending}
                    onClick={() => fileRef.current?.click()}
                  >
                    {t('setup.catalog.rechoose')}
                  </Button>
                </div>
              </div>
            )}

            {applied && applied.outcome === 'applied' && (
              <ul className="space-y-1 text-sm text-ink-muted">
                <li className="font-semibold text-success">
                  {t('setup.catalog.applied', {
                    created: String(applied.created ?? 0),
                    updated: String(applied.updated ?? 0),
                  })}
                </li>
                {(applied.batches ?? 0) > 0 && (
                  <li>
                    {t('setup.catalog.preview_batches', {
                      count: String(applied.batches),
                      qty: applied.quantity_total,
                    })}
                  </li>
                )}
                {(applied.batches_skipped ?? 0) > 0 && (
                  <li>
                    {t('setup.catalog.batches_skipped', {
                      count: String(applied.batches_skipped ?? 0),
                    })}
                  </li>
                )}
                {(applied.requires_prescription_defaulted ?? 0) > 0 && (
                  <li className="text-warning">
                    {t('setup.catalog.defaulted_prescription', {
                      count: String(applied.requires_prescription_defaulted ?? 0),
                    })}
                  </li>
                )}
                {applied.rejected.length > 0 && (
                  <li className="text-danger">
                    {t('setup.catalog.rejected_title', {
                      count: String(applied.rejected.length),
                    })}
                  </li>
                )}
              </ul>
            )}

            {applied && applied.outcome === 'aborted' && (
              <div className="space-y-2">
                <p className="text-sm text-danger">{t('setup.catalog.aborted')}</p>
                <ul className="space-y-1 text-xs text-ink-muted">
                  {applied.rejected.slice(0, REJECTIONS_SHOWN).map((row) => (
                    <li key={row.row}>
                      {t('setup.catalog.rejected_row', {
                        row: String(row.row),
                        reason: row.reason,
                      })}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {previewImport.isPending && (
              // A div, not a p: Spinner renders a div, and a block inside a paragraph is invalid
              // markup that the DOM parser reparents - the same shape this screen had before.
              <div className="flex items-center gap-2 text-sm text-ink-muted">
                <Spinner /> {t('setup.catalog.reading')}
              </div>
            )}

            {!preview && !applied && (
              // THREE STATES, because "no branch" and "could not read the branches" are different
              // facts and only one of them is the owner's to fix. The old step had no branch query
              // at all - the route resolved it server-side - so this sentence is new, and a blank
              // where a branch name belongs would read as a bug in the file, not in the connection.
              <p className="text-xs text-ink-muted">
                {branchesQuery.isLoading
                  ? t('setup.catalog.branch_loading')
                  : branchesQuery.isError
                    ? t('setup.catalog.branch_failed')
                    : importBranch
                      ? t('setup.catalog.branch', { branch: importBranch.name })
                      : t('setup.catalog.branch_unknown')}
              </p>
            )}

            <input
              ref={fileRef}
              type="file"
              accept=".xlsx,.csv"
              className="hidden"
              onChange={onFile}
            />
            {!preview && !applied && (
              <Button
                size="lg"
                disabled={previewImport.isPending || !importBranch}
                onClick={() => fileRef.current?.click()}
              >
                {previewImport.isPending ? <Spinner /> : null}
                {t('setup.catalog.choose')}
              </Button>
            )}
          </CardContent>
        </Card>
      )}

      {/* 5 — the verdict */}
      {step === 'ready' && report && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              {t('setup.step_of', { n: current, total: SETUP_STEP_KEYS.length })} ·{' '}
              {t('setup.step.ready')}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 pt-0">
            <p
              className={
                'text-lg font-bold ' +
                (report.overall === 'ready'
                  ? 'text-success'
                  : report.overall === 'ready_with_warnings'
                    ? 'text-warning'
                    : 'text-danger')
              }
            >
              {report.overall === 'ready'
                ? t('setup.ready.all_good')
                : report.overall === 'ready_with_warnings'
                  ? t('setup.ready.with_warnings')
                  : t('setup.ready.not_ready')}
            </p>

            <ul className="divide-y divide-border">
              {(report.checks ?? []).map((check) => {
                // THE NEXT STEP UNDER ITS OWN ROW, and the count the API already sends.
                // A row that reads «تنبيه» and nothing else makes the reader hunt the page
                // for what to do, and a tick with no number asks them to trust it: the
                // readiness API sends `action` and `facts` for exactly these two reasons.
                const facts = (check.facts ?? {}) as Record<string, unknown>;
                // The count goes through the counted() helper, not through a template with a
                // noun in it: Arabic picks the form from the number (صنف واحد, صنفان, 3 أصناف,
                // 11 صنفاً), and a copy string with «{count} صنفًا» is wrong for most of them.
                const count =
                  typeof facts.medications === 'number'
                    ? counted(facts.medications, ITEMS, undefined, 'nominative', { group: true })
                    : typeof facts.users === 'number'
                      ? t('setup.facts.users', { count: String(facts.users) })
                      : typeof facts.branches === 'number'
                        ? t('setup.facts.branches', { count: String(facts.branches) })
                        : null;
                const action = check.action ? t(SETUP_ACTION_COPY[check.action]) : null;
                const open = check.status !== 'verified';
                return (
                  <li key={check.key} className="py-2 text-sm">
                    <div className="flex items-center justify-between gap-3">
                      <span className="text-ink-muted">{t(`setup.check.${check.key}`)}</span>
                      <StatusBadge status={check.status} />
                    </div>
                    {count && <p className="mt-1 text-xs text-ink-muted">{count}</p>}
                    {open && action && (
                      // A HOOK FOR THE FRAME THAT FOUND THE RAW KEY. The row only exists when a
                      // check is open, and no pack had ever photographed one with the database
                      // failing - so `data-setup-action` lets a state assert the sentence it
                      // carries rather than search the whole page for Latin.
                      <p
                        className="mt-1 text-xs font-semibold text-ink"
                        data-setup-action={check.action}
                      >
                        {action}
                      </p>
                    )}
                  </li>
                );
              })}
            </ul>

            {(report.warnings ?? []).includes('tax_credentials') && (
              // TWO HALVES, NAMED. The check is the API's own and its action is
              // `contact_supplier` (first_run_readiness.py:226): the seal and the client
              // credentials are installed by the vendor, so there is nothing here for the
              // owner to type. But half of this is theirs - the ETA seller block - and it
              // lives in a settings card that exists. A warning that says only "ask your
              // supplier" is honest and leaves the owner with no to-do; this names both,
              // and links to the one he can act on.
              <div className="space-y-1 rounded-[var(--radius-md)] bg-warning-soft p-3 text-xs text-warning-ink">
                <p>{t('setup.warn.tax')}</p>
                <p>{t('setup.warn.tax_halves')}</p>
                {/* THE ROW DOES NOT OFFER WHAT IT CANNOT OPEN. The wizard is reachable by any
                    role that can see the nav item (nav-groups.ts:132 carries no permission),
                    while the card behind this link is gated at `settings.view`. A link that
                    refuses is the same defect as an empty state that instructs an action it
                    does not offer, one layer out - so a reader without the permission is told
                    who can open the card instead of being handed a dead route. */}
                {canViewSettings ? (
                  <Link
                    href="/settings#eta-seller"
                    // A LINK IS A TARGET: 168x19 as an inline-block. 44 tall now, text unmoved.
                    className="inline-flex min-h-11 items-center font-semibold underline"
                  >
                    {t('setup.warn.tax_open')}
                  </Link>
                ) : (
                  <p>{t('setup.warn.tax_ask_owner')}</p>
                )}
              </div>
            )}
            {(report.checks ?? []).some((c) => c.key === 'license' && c.status === 'warning') && (
              <p className="rounded-[var(--radius-md)] bg-warning-soft p-3 text-xs text-warning-ink">
                {t('setup.warn.license_expiring')}
              </p>
            )}
            {(report.open_blocking ?? []).includes('backup_key') && (
              <div className="space-y-2">
                <p className="text-sm text-ink-muted">{t('setup.backup_key.hint')}</p>
                <Link
                  href="/settings"
                  className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-700 underline"
                >
                  {t('setup.backup_key.open')}
                </Link>
              </div>
            )}

            {canFinish ? (
              // WHEN THE WIZARD IS DONE, THE CONTROL SELLS. It used to become a disabled button
              // reading «تم تجهيز نقطة البيع. يمكنك البيع الآن» - the product saying the work is
              // finished and giving no way to act on it, which is the same defect as a dead
              // control. The terminal state is the one screen where the next step is obvious.
              report.setup_complete ? (
                <div className="space-y-2">
                  {/* THE ANCHOR IS THE TARGET, so the anchor takes the floor: it measured 139x27 with a
                      size="lg" button inside it, because the button's own box is not what the browser
                      makes pressable. min-h-11 on the link makes the pressable box 44. */}
                  <Link href="/pos" className="inline-flex min-h-11 items-center">
                    <Button size="lg">{t('setup.ready.open_pos')}</Button>
                  </Link>
                  {/* «READY» IS TRUE AND INCOMPLETE, SO THE SCREEN SAYS BOTH. A sale
                      answers E-CSH-005 until a drawer is open, and a shift is opened
                      every morning rather than once - so it is not a readiness check
                      (a pharmacy that went home for the night is not un-ready), but a
                      green screen that stops at "you can sell now" leaves the first
                      refusal to be discovered at the pay button. */}
                  <p className="text-sm text-ink-muted">{t('setup.ready.shift_first')}</p>
                </div>
              ) : (
                <Button
                  size="lg"
                  // Pressable even while something is open: a dead button tells the
                  // owner nothing, while a refused press answers him in plain Arabic
                  // with the exact items still missing (and the server refuses
                  // anyway, so this cannot produce a green state).
                  disabled={finish.isPending}
                  onClick={() => finish.mutate()}
                >
                  {finish.isPending ? <Spinner /> : null}
                  {t('setup.ready.finish')}
                </Button>
              )
            ) : (
              <p className="text-sm text-ink-muted">{t('setup.ready.blocked')}</p>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

/** What the device knows about the last test sheet, and the one question left. */
function TestOutcome({
  test,
  onAnswer,
  busy,
}: {
  test: PrinterTestState;
  onAnswer: (ok: boolean) => void;
  busy: boolean;
}) {
  if (test.verified) {
    return (
      <p className="mt-4 flex items-center gap-2 text-sm text-success">
        <Badge tone="success">{t('setup.status.verified')}</Badge>
        {t('setup.printer.verified')}
        {test.arabic_mode && (
          <span className="text-xs text-ink-faint">
            {t(`setup.printer.mode.${test.arabic_mode}`)}
          </span>
        )}
      </p>
    );
  }
  const reason = test.reason ?? 'never_tested';
  return (
    <div className="mt-4 space-y-3 rounded-[var(--radius-md)] bg-surface p-3">
      <p className="text-sm text-ink-muted">
        {t('setup.printer.not_verified')} — {t(`setup.printer.why.${reason}`)}
      </p>
      {/* A SHEET THAT WAS NEVER SENT CANNOT BE CONFIRMED. With reason `send_failed` the attempt is
          recorded (so `sent_at` is set) but nothing reached the printer - and the page asked
          «هل ظهرت الورقة بعربية واضحة؟» with نعم/لا, a question about a sheet that does not exist.
          That is the confirmation-of-something-that-did-not-happen class, and it only showed up in
          the state no frame had ever been taken of. */}
      {test.sent_at && reason !== 'send_failed' && (
        <>
          <p className="text-sm font-semibold text-ink">{t('setup.printer.ask')}</p>
          <div className="flex flex-wrap gap-2">
            <Button disabled={busy} onClick={() => onAnswer(true)}>
              {t('setup.printer.yes')}
            </Button>
            <Button variant="outline" disabled={busy} onClick={() => onAnswer(false)}>
              {t('setup.printer.no')}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
