'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Field,
  Icon,
  DataTable,
  Drawer,
  IconSlot,
  Popover,
  Input,
  Ltr,
  PageHeader,
  Select,
  Spinner,
  cn,
} from '@pharmaos/ui';

import { Suspense, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'next/navigation';

import { formatAmount } from '@/lib/format';
import { t } from '@/lib/i18n';

/**
 * The design page: every token and every primitive on one screen.
 *
 * It exists so the system can be looked at directly instead of hunted for
 * through five screens, and so a defect in a token or a primitive is visible as
 * itself rather than as a symptom on a page that happens to use it. The theme is
 * the shell's, so the same page renders light and dark without a second copy.
 *
 * The colour swatches read the CSS custom properties rather than repeating the
 * hex values: a swatch that prints its own copy of the colour would stay
 * correct-looking while the token drifted underneath it.
 */

const SURFACE_COLOURS = [
  'page-bg',
  'panel',
  'surface',
  'surface-2',
  'border',
  'text',
  'text-muted',
  'text-faint',
];
const STATUS_COLOURS = ['primary-500', 'primary-700', 'success', 'warning', 'danger'];
// Every token, for the value read: the page prints what the theme actually
// resolves, so the two cards share one source.
const COLOURS = [...SURFACE_COLOURS, ...STATUS_COLOURS];
const RADII = ['radius-sm', 'radius-md', 'radius-lg'];
const SPACING = ['1', '2', '3', '4', '6', '8'];
const TYPE = [
  { name: 'text-xs', className: 'text-xs' },
  { name: 'text-sm', className: 'text-sm' },
  { name: 'text-base', className: 'text-base' },
  { name: 'text-lg', className: 'text-lg' },
  { name: 'text-xl', className: 'text-xl' },
  { name: 'text-2xl', className: 'text-2xl' },
];

/**
 * The catalogue itself, rendered once per theme panel.
 *
 * The token values are read from the PANEL, not from the document: inside a dark shell the
 * root resolves dark, and a light panel that printed the root's values would show light
 * swatches labelled with dark hexes - the exact drift this page exists to catch.
 */
function Catalogue({
  scopeRef,
  theme,
}: {
  scopeRef: React.RefObject<HTMLDivElement | null>;
  theme: 'light' | 'dark';
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Park the scrolling table part-way down so its capture shows the header pinned
  // over rows, which is the only way a still can prove the sticky header works.
  const scrollRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = 140;
  }, []);

  useEffect(() => {
    const el = scopeRef.current;
    if (!el) return;
    const style = getComputedStyle(el);
    const next: Record<string, string> = {};
    for (const token of COLOURS) next[token] = style.getPropertyValue(`--${token}`).trim();
    setValues(next);
  }, [scopeRef]);

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('design.title')}
        description={t('design.description')}
        meta={<Badge tone="success">{t('design.both_themes')}</Badge>}
      />

      {/* Split by what the tokens do, not by size: the surfaces and text a
          screen is built from in one card, the colours that carry state in
          another. One nine-row card pushed everything else below the fold on a
          phone, and a collapsed card would hide the page's subject. */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">{t('design.colour_surfaces')}</CardTitle>
        </CardHeader>
        <CardContent className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {SURFACE_COLOURS.map((token) => (
            <div key={token} data-design-token={token} className="flex items-center gap-2">
              <div className="flex min-w-0 flex-col">
                {/* THE NAME IS THE PAGE'S SUBJECT, so it wraps rather than truncates. With
                    `truncate` the status card printed «...1mary-700» and «...1mary-500» in both
                    themes at both widths: a page whose job is to name a token, unable to name it.
                    `break-all` keeps the whole name inside the column at every width; the label
                    is an identifier, so it stays LTR inside the RTL card. */}
                <code dir="ltr" className="text-start text-xs break-words text-ink">
                  {token}
                </code>
                {/* The value is a left-to-right run inside Arabic: without the
                    isolation the hash lands at the visual end of the number. */}
                <Ltr className="truncate text-xs text-ink-muted">
                  <span data-design-value={token}>{values[token] ?? ''}</span>
                </Ltr>
              </div>
              <span
                aria-hidden
                className="size-8 shrink-0 rounded-md border border-ink-faint/40"
                style={{ background: `var(--${token})` }}
              />
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">{t('design.colour_status')}</CardTitle>
        </CardHeader>
        {/* THREE across, not four. At four the label column had ~86px and «primary-700» needs
            ~76px: it clipped to «...1mary-700», and once the clipping was removed it broke into
            «primary-70 / 0», which is worse - it names a token that does not exist. The status
            names are the long ones, so this card gets the wider column and the surfaces card
            keeps four. Measured at 1440 in the panel that is 568px wide. */}
        <CardContent className="grid grid-cols-2 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {STATUS_COLOURS.map((token) => (
            <div key={token} data-design-token={token} className="flex items-center gap-2">
              <div className="flex min-w-0 flex-col">
                {/* THE NAME IS THE PAGE'S SUBJECT, so it wraps rather than truncates. With
                    `truncate` the status card printed «...1mary-700» and «...1mary-500» in both
                    themes at both widths: a page whose job is to name a token, unable to name it.
                    `break-all` keeps the whole name inside the column at every width; the label
                    is an identifier, so it stays LTR inside the RTL card. */}
                <code dir="ltr" className="text-start text-xs break-words text-ink">
                  {token}
                </code>
                <Ltr className="truncate text-xs text-ink-muted">
                  <span data-design-value={token}>{values[token] ?? ''}</span>
                </Ltr>
              </div>
              <span
                aria-hidden
                className="size-8 shrink-0 rounded-md border border-ink-faint/40"
                style={{ background: `var(--${token})` }}
              />
            </div>
          ))}
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">{t('design.radius')}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap items-end gap-3">
            {/* A filled swatch, not a white box on a white card. Three near-white
                blocks read as the same empty square, which is the one thing a
                radius sample must not do: the corner is the subject, so the
                corner has to be visible. */}
            {RADII.map((token) => (
              <div key={token} className="flex flex-col items-center gap-1.5">
                <span
                  aria-hidden
                  className="size-24 bg-primary-500"
                  style={{ borderRadius: `var(--${token})` }}
                />
                <code className="text-xs text-ink-muted">{token}</code>
              </div>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">{t('design.spacing')}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap items-end gap-3">
            {SPACING.map((step) => (
              <div key={step} className="flex flex-col items-center gap-1">
                <span
                  aria-hidden
                  className="bg-primary-500"
                  style={{ width: `var(--spacing-${step}, ${Number(step) * 4}px)`, height: 16 }}
                />
                <code className="text-xs text-ink-muted">{step}</code>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">{t('design.type')}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {/* Label immediately beside its sample, one row per step, samples in
              a column. Before this the token sat at the far inline end of the
              card and the sample at the other, 700px of white between a size and
              its name - the same fault as swatches that do not sit with their
              values. */}
          {TYPE.map((row) => (
            <div
              key={row.name}
              data-hscroll="intended"
              className="grid grid-cols-[5.5rem_1fr] items-baseline gap-3 overflow-x-auto"
            >
              <code className="text-xs text-ink-muted">{row.name}</code>
              {/* One line at every width. A specimen that wraps stops being a
                  specimen: two lines of text-2xl beside one line of text-base is
                  no longer a comparison of sizes. */}
              {/* THE SPECIMEN DOES NOT WRAP, AND IT IS NO LONGER CLIPPED EITHER. It used to carry
                  overflow-hidden + text-ellipsis, which painted the sample past its own box and cut it -
                  check:x-scroll charges a cell whose text is wider than its box whatever the cell
                  declares, because that rule is the one whose absence let the cart defect through. So
                  the ROW scrolls instead (overflow-x-auto, declared data-hscroll="intended") and the
                  sample keeps its single line: a specimen that wraps stops comparing sizes, and one
                  that is cut hides the end of the sample it exists to show. */}
              <span className={cn('min-w-max whitespace-nowrap', row.className)}>
                {t('design.sample_line')}
              </span>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">{t('design.primitives')}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-6">
          <div className="flex flex-wrap items-center gap-3">
            <Button>{t('common.ok')}</Button>
            <Button variant="outline">{t('common.ok')}</Button>
            <Button variant="ghost">{t('common.ok')}</Button>
            <Button disabled>{t('common.ok')}</Button>
            <Button size="sm">{t('common.ok')}</Button>
            <Badge tone="danger">{t('design.badge')}</Badge>
            <Badge tone="warning">{t('design.badge')}</Badge>
            <Spinner />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('design.field_label')} hint={t('design.field_hint')}>
              {(control) => <Input {...control} placeholder={t('design.field_placeholder')} />}
            </Field>
            <Field label={t('design.field_label')} error={t('design.field_error')}>
              {(control) => <Input {...control} defaultValue="0100" />}
            </Field>
            <Field label={t('design.field_numeric')} numeric hint={t('design.field_hint')}>
              {(control) => <Input {...control} inputMode="numeric" defaultValue="6221041523" />}
            </Field>
            <Field label={t('design.field_select')}>
              {(control) => (
                <Select {...control}>
                  <option>{t('design.sample_line')}</option>
                </Select>
              )}
            </Field>
          </div>

          {/* The three primitives built to remove the defects they are named
              for. They are here so they can be captured and reviewed in their
              own right, not only where a screen happens to use one. */}
          <div className="flex flex-col gap-4">
            <DataTable
              caption={t('design.table_caption')}
              rowKey={(row) => row.id}
              columns={[
                {
                  key: 'name',
                  header: t('design.table_name'),
                  cell: (row) => row.name,
                  width: 'w-1/2',
                },
                {
                  key: 'maker',
                  header: t('design.table_maker'),
                  cell: (row) => row.maker,
                  hideOnPhone: true,
                },
                {
                  key: 'price',
                  header: t('design.table_price'),
                  cell: (row) => row.price,
                  width: 'w-20',
                  align: 'end',
                },
              ]}
              rows={[
                {
                  id: 'a',
                  name: t('design.sample_line'),
                  maker: t('design.sample_line'),
                  price: '12.50',
                },
                {
                  id: 'b',
                  name: t('design.sample_long'),
                  maker: t('design.sample_line'),
                  price: '9.00',
                },
              ]}
            />
            {/* The sticky header, shown where it has to work: thirty rows in a
                container that scrolls, parked part-way down so the capture shows
                the header still on screen with rows passing under it. A still of
                a two-row table cannot prove or disprove this. */}
            <div
              ref={scrollRef}
              className="max-h-56 overflow-auto rounded-md border border-border"
              data-table-scroll=""
            >
              <DataTable
                caption={t('design.table_caption')}
                rowKey={(row) => row.id}
                columns={[
                  {
                    key: 'name',
                    header: t('design.table_name'),
                    cell: (row) => row.name,
                    width: 'w-1/2',
                  },
                  {
                    key: 'maker',
                    header: t('design.table_maker'),
                    cell: (row) => row.maker,
                    hideOnPhone: true,
                  },
                  {
                    key: 'price',
                    header: t('design.table_price'),
                    cell: (row) => row.price,
                    width: 'w-20',
                    align: 'end',
                  },
                ]}
                rows={Array.from({ length: 30 }, (_, index) => ({
                  id: `s${index}`,
                  name: `${t('design.sample_line')} ${index + 1}`,
                  maker: t('design.sample_line'),
                  // Two decimals, always: a money column showing 7.5 beside 6.25 is a
                  // formatting defect in the design system's own showcase. formatAmount is the
                  // function that decides that, here as everywhere else.
                  price: formatAmount((index + 1) * 1.25),
                }))}
              />
            </div>
            <div className="flex flex-wrap items-start gap-4">
              <Popover label={t('design.popover')} trigger={<span>{t('design.popover')}</span>}>
                <p className="p-2 text-sm text-ink">{t('design.sample_line')}</p>
              </Popover>
              {/* The overlay form, which is what a screen actually gets: below md a bottom sheet
                  inset by the page margin with the scrim visible above it, from md up a side panel
                  whose width comes from the prop. The inline demo beside it shows the panel's own
                  surface; this one shows the placement. */}
              <button
                type="button"
                data-design-drawer-open={theme}
                onClick={() => setDrawerOpen(true)}
                className="inline-flex min-h-11 items-center justify-center rounded-md border border-border px-3 py-2 text-sm text-ink"
              >
                {t('design.drawer_open')}
              </button>
              <Drawer
                open={drawerOpen}
                onClose={() => setDrawerOpen(false)}
                title={t('design.drawer')}
                closeLabel={t('common.close')}
                scrimLockedLabel={t('drawer.scrim_locked')}
                width="md:w-[28rem]"
                items={[
                  { href: '#', label: t('design.drawer_current'), current: true },
                  { href: '#', label: t('design.sample_line') },
                ]}
              />
              <div className="relative h-40 w-64 overflow-hidden rounded-md border border-border">
                {/* Rendered inline rather than fixed to the viewport, so the
                    design route shows the drawer's own surface instead of
                    covering the page it is being reviewed on. */}
                <div className="absolute inset-y-0 start-0 flex w-56 flex-col bg-panel">
                  <Drawer
                    open
                    inline
                    onClose={() => {}}
                    title={t('design.drawer')}
                    closeLabel={t('common.close')}
                    scrimLockedLabel={t('drawer.scrim_locked')}
                    items={[
                      { href: '#', label: t('design.drawer_current'), current: true },
                      { href: '#', label: t('design.sample_line') },
                    ]}
                  />
                </div>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-6">
            <IconSlot icon={<Icon name="plus" size={16} />}>
              <span data-icon-slot-label="">{t('design.icon_leading')}</span>
            </IconSlot>
            <IconSlot position="end" icon={<Icon name="search" size={16} />}>
              <span data-icon-slot-label="">{t('design.icon_trailing')}</span>
            </IconSlot>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

/**
 * One theme, one panel. Exported because the isolated stage (`/design/[theme]`) renders exactly this
 * and nothing else: the gallery is for his eyes, the stage is for the instrument, and both draw the
 * same panel so a difference between them is a defect rather than a second design.
 */
export function ThemePanel({ theme, label }: { theme: 'light' | 'dark'; label: string }) {
  const ref = useRef<HTMLDivElement>(null);
  return (
    <section
      ref={ref}
      data-theme={theme}
      data-design-panel={theme}
      className="min-w-0 overflow-hidden rounded-[var(--radius-md)] border border-border bg-[var(--page-bg)] p-2 text-[var(--text)] sm:p-3"
    >
      <p className="mb-3 text-xs font-semibold tracking-wide text-[var(--text-muted)] uppercase">
        {label}
      </p>
      <Catalogue scopeRef={ref} theme={theme} />
    </section>
  );
}

/**
 * Both themes at once, side by side, at every width.
 *
 * A design page that shows one theme at a time asks the reader to toggle and remember, and a
 * defect that only exists in dark - a light fill left under a light foreground - survives
 * exactly as long as nobody toggles. Two panels, each carrying its own data-theme, make the
 * difference the subject of the page instead of a mode you have to go and find. At 390 the
 * columns are narrow on purpose: a token that only holds up in a wide column is a token the
 * phone breaks.
 */
/**
 * BOTH THEMES AT BOTH WIDTHS IN ONE VIEW.
 *
 * The panels above show two themes at whatever width the window happens to be, which means a defect that only
 * exists at 390 - or only at 1440 - is a defect nobody sees until they resize. A width is a viewport, not a
 * container: the page's own breakpoints respond to the window, so a narrow column is not a narrow screen and
 * pretending otherwise would measure the wrong thing. Each frame here is an iframe of the isolated stage, whose
 * viewport IS the width in the caption, and the 1440 pair is scaled down to fit so both widths sit on one
 * screen. `/design?grid=1`.
 */
const FRAMES = [
  { theme: 'light' as const, width: 390 },
  { theme: 'dark' as const, width: 390 },
  { theme: 'light' as const, width: 1440 },
  { theme: 'dark' as const, width: 1440 },
];
// One row per width, the two themes beside each other: a pair compared beats a pair remembered, and the two
// widths are compared by scrolling rather than by squinting at a 4-up grid where the 1440 frames are a third
// the size of the 390 ones.
const ROWS = [FRAMES.slice(0, 2), FRAMES.slice(2)];
const FRAME_HEIGHT = 900;

export function WidthGrid({
  frameSrc = (theme: 'light' | 'dark') => `/design/${theme}`,
}: {
  /** The document each frame loads. The app points at the isolated stage; the harness points at its own page,
   *  because the harness has no server and an iframe needs a document - and the point of the grid is the
   *  VIEWPORT, which an iframe gives whatever the document is. */
  frameSrc?: (theme: 'light' | 'dark') => string;
} = {}) {
  // A FRAME THAT DOES NOT FIT IS A CAPTION NOBODY CAN READ. The boxes were sized from the frame
  // width alone, so at 390 the grid measured 342 wide while each section was 390: the section hung
  // 24px past the inline-start edge, its caption went with it, and the x-scroll gate caught the
  // theme word clipped off the top of the page («فاتح» gone, only «390px» left). The scale now
  // also respects the room the grid actually has, so a 390 frame is drawn at 342/390 at that width
  // and a 1440 frame at 342/1440 - and at 1440 nothing changes, because there the room is larger
  // than both frames and the old scales (1 and 0.42) are the smaller of the two.
  const gridRef = useRef<HTMLDivElement | null>(null);
  const [room, setRoom] = useState(0);
  useEffect(() => {
    const el = gridRef.current;
    if (!el) return;
    const read = () => setRoom(el.clientWidth);
    read();
    const observer = new ResizeObserver(read);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const fitScale = (frame: { width: number }, base: number) =>
    room > 0 ? Math.min(base, Math.floor((room / frame.width) * 1000) / 1000) : base;
  return (
    <div ref={gridRef} className="mx-auto w-full overflow-x-auto space-y-4" data-design-grid="">
      {ROWS.map((row) => (
        <div
          key={row.join('-')}
          className="flex flex-wrap items-start justify-center gap-4"
          data-design-row={row.join('-')}
        >
          {row.map((frame) => {
            // 1440 does not fit beside anything, so it is drawn at its true width and scaled for display. The
            // scale is stated once here rather than per frame, so both themes are compared at the same size.
            const scale = fitScale(frame, frame.width > 900 ? 0.42 : 1);
            return (
              <section
                key={`${frame.theme}-${frame.width}`}
                data-design-frame={`${frame.theme}-${frame.width}`}
                className="max-w-full"
              >
                <p className="mb-2 text-xs font-semibold text-ink-muted">
                  {t(frame.theme === 'dark' ? 'design.theme_dark' : 'design.theme_light')} ·{' '}
                  {frame.width}px
                </p>
                {/* The scaled frame is positioned, not laid out. A 1440-wide iframe inside a 605-wide box is an
                overflowing child, and in an RTL document an overflowing child hangs off the inline-start edge -
                measured: the two 1440 frames landed at x = -21 and x = -642, entirely outside their boxes. So
                the box is a positioning context with `direction: ltr`, and the iframe is pinned to its top-left
                corner and scaled from there. */}
                <div
                  className="relative overflow-hidden rounded-[var(--radius-md)] border border-border"
                  style={{
                    width: frame.width * scale,
                    height: FRAME_HEIGHT * scale,
                    direction: 'ltr',
                  }}
                >
                  <iframe
                    title={`${frame.theme} ${frame.width}`}
                    src={frameSrc(frame.theme)}
                    width={frame.width}
                    height={FRAME_HEIGHT}
                    style={{
                      position: 'absolute',
                      top: 0,
                      // LOGICAL, even though the wrapper is `direction: ltr` for this box: a physical `left` here
                      // passed a visual review and failed the direction gate, and the gate is right - the next
                      // person to make the wrapper RTL again would get a frame pinned to the wrong edge with
                      // nothing to warn them. In an LTR box inset-inline-start IS left, so the picture is identical.
                      insetInlineStart: 0,
                      border: 0,
                      transform: `scale(${scale})`,
                      transformOrigin: 'top left',
                    }}
                  />
                </div>
              </section>
            );
          })}
        </div>
      ))}
    </div>
  );
}

function DesignGallery() {
  return (
    <div className="mx-auto w-full max-w-6xl" data-design-page="">
      {/* Side by side above sm, stacked below - and that is a decision, not a default.
          A pair compared beats a pair remembered, and narrow columns are a fair test for a
          token: a colour that only works in a wide column is a colour the phone breaks. But
          the same narrowness is unfair to a component with a table in it - at 390 the two
          panels left the DataTable about 190px and it wrapped one letter per line, which
          measured the page's layout rather than the primitive. So the comparison holds from
          sm up, and below it each theme gets the full width it needs to be judged. */}
      <div
        className="grid grid-cols-1 items-start gap-2 sm:grid-cols-2 sm:gap-4"
        data-design-compare=""
      >
        <ThemePanel theme="light" label={t('design.theme_light')} />
        <ThemePanel theme="dark" label={t('design.theme_dark')} />
      </div>
    </div>
  );
}

export default function DesignPage() {
  return (
    <Suspense fallback={null}>
      <DesignPageSwitch />
    </Suspense>
  );
}

function DesignPageSwitch() {
  const params = useSearchParams();
  return params?.get('grid') === '1' ? <WidthGrid /> : <DesignGallery />;
}
