// Render one real page with fixture data and capture it: two widths, two themes.
// No product build, no runner, no network.
import { ARM_WIDTHS, DEFAULT_WIDTHS, missingArms, REQUIRED_ARMS } from './pack-arms.mjs';
import { STATES } from './states.mjs';
import { execFileSync, spawn } from 'node:child_process';
import { URL } from 'node:url';
import { tmpdir } from 'node:os';
import {
  appendFileSync,
  mkdirSync,
  writeFileSync,
  existsSync,
  readFileSync,
  readdirSync,
  rmSync,
} from 'node:fs';
import { crc32 } from 'node:zlib';

import { PACK_EXPR } from './pack-expr.mjs';
import { assertFreshBundle } from './bundle-fresh.mjs';
import {
  matchesNamedTree,
  readBundleProvenance,
  renderVersion,
  sourceFingerprint,
  stampAppStylesheet,
  writeBundleProvenance,
} from './bundle-provenance.mjs';
import { validatePackText } from './pack-text-contract.mjs';
import {
  DELETE_UNDO_EXPR,
  FLOW_PARK_EXPR,
  FLOW_TABS_EXPR,
  ICON_ORDER_EXPR,
  SHELF_TRACK_EXPR,
  TOPBAR_EXPR,
} from './probes.mjs';
import { captureFrame, describeCapture } from './capture.mjs';
import { emulateForPage } from './print-only.mjs';
import { attachFetch } from './net.mjs';

// Timings. A capture that takes two minutes has to say WHERE the two minutes
// went; without this a report can only suspect a step. Every line prints elapsed
// milliseconds since the run started.
const STEP0 = Date.now();
const stamp = (label) => console.log(`  ${String(Date.now() - STEP0).padStart(6)}ms  ${label}`);

// Vite is resolved from the checkout's own node_modules first, so a fresh box
// with a different patch version still builds; the pinned pnpm path is only the
// fallback for this machine's exact lockfile.
const VITE_CANDIDATES = [
  new URL('../node_modules/vite/dist/node/index.js', import.meta.url).pathname,
  new URL('../../../node_modules/vite/dist/node/index.js', import.meta.url).pathname,
  '/tmp/ui/node_modules/vite/dist/node/index.js',
  '/tmp/ui/apps/web/node_modules/vite/dist/node/index.js',
  '/tmp/ui/node_modules/.pnpm/vite@8.3.5_@types+node@24.19.1_jiti@2.7.0_terser@5.51.4_yaml@2.6.1/node_modules/vite/dist/node/index.js',
];
const VITE = VITE_CANDIDATES.find((candidate) => existsSync(candidate));
if (!VITE) throw new Error(`vite not found; looked in ${VITE_CANDIDATES.join(', ')}`);
const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
// The font packages the app declares, read in build() and used by the font gate below: the gate's
// meaning depends on whether the product ships a face at all.
let appFontPackages = [];
const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';

stamp('vite module loaded');
const { build } = await import(VITE);
mkdirSync(OUT, { recursive: true });

// HARNESS_SKIP_BUILD=1 reuses the bundle already in OUT. The catalog build is
// over 100 seconds; a capture against an unchanged tree does not need to pay for
// it again, and a killed build leaves the process table full of chrome.
const CHROME_AT_START = countChrome();
const SKIP_BUILD = process.env.HARNESS_SKIP_BUILD === '1' && existsSync(`${OUT}/page.html`);
// HARNESS_PROBE=<javascript expression> evaluates in the loaded page before the
// shot and prints the JSON value it returns. A picture shows what something looks
// like; this is how a claim about the DOM - a computed direction, a rect, a
// clipped flag - gets measured instead of asserted. Runs once per width, in the
// same tab the screenshot comes from, so the numbers and the pixels describe the
// same page.
// A state is declared in states.mjs, parameters and assertion together. A run that names a
// state with no declaration is refused, and so is a run whose assertion does not hold: a
// capture whose state the probe did not confirm is not taken.
let ASSERTED = null;
const STATE = process.env.HARNESS_STATE ?? '';
const STATE_DEF = STATE ? STATES[STATE] : null;
// A state that has to be observed mid-flight - the cue appearing after a slow stock
// answer - carries its own stock mode, so the capture cannot be taken in a state the
// assertion did not name. The env var stays as the fallback for probe runs.
const STOCK = STATE_DEF?.stock ?? process.env.HARNESS_STOCK ?? '';
if (STATE && !STATE_DEF) {
  throw new Error(
    `no declaration for state "${STATE}" in harness/states.mjs: refusing to shoot a state with no assertion`,
  );
}
if (STATE_DEF) {
  // A STATE NAMES EVERYTHING THAT SELECTS IT: the cart, the panel, the answer variant (?query=), the window
  // (?range=), the permission (?role=), the page and the clicks. Both lists arrived separately - the reports
  // lane's query/range/role and the settings lane's page/clicks - and a state that cannot name its own
  // selectors could not be declared at all, so the sweeps walked a default state and reported NOT MEASURED.
  // A STATE THAT ASKS FOR BOTH IS A STATE THAT DOES NOT KNOW WHAT IT IS MEASURING. `plant` reuses the
  // `fail` path to say "answer this endpoint with an empty list" (entry.tsx), so a state naming both is
  // asking for a failure and a success at once - refused here rather than shot as whichever wins.
  if (String(STATE_DEF.error ?? '').trim() && String(STATE_DEF.plant ?? '').trim()) {
    throw new Error(
      `state "${STATE}" declares both error (${STATE_DEF.error}) and plant (${STATE_DEF.plant}): a state is either a failure or an empty answer, never both`,
    );
  }
  for (const key of [
    'cart',
    // THE IN-FLIGHT ARM. `?busy=<path>&busy_after=N` makes one endpoint answer the maintenance
    // gate's 503 with a Retry-After, which is how a sale's busy state can be photographed instead
    // of described. The template has read HARNESS_BUSY since it was built and no state could set
    // it, so the arm existed and was unreachable - measured 22 Dec 2026 by check:state-params.
    'busy',
    'open',
    'error',
    'plant',
    // THE PATH A PLANT APPLIES TO, WHICH IS NOT AN ERROR. A state used to carry the endpoint in
    // `error` when its plant needed one - an empty list is addressed by a path and the word `empty`
    // together - and a field named `error` that carries a success is what the guard below was
    // really reacting to. `plantPath` says what the field means, and `error` keeps its own.
    'plantPath',
    'drawer',
    'tab',
    'page',
    'query',
    'range',
    'role',
    'clicks',
    // ?parked= selects the parked-sales fixture variant (empty / hold / edge / many). A state
    // selector has to travel with the assertion that reads it, or a run shoots the default list
    // while its log claims the held-cart state. Added by the queue, which owns this file.
    'parked',
    'ddi',
    // A CHECK THAT IS STILL OUT. `ddiDelay` holds the fixture's answer back and records when it was
    // asked for and when it returned, so a state can prove the frame was taken WHILE the check was
    // outstanding - a `checking` frame is otherwise indistinguishable from a `checked` one.
    'ddiDelay',
    'scroll',
    // A READ THAT NEVER ANSWERS. ?hang=<path> is a state's own selector like any other - the silence a
    // pharmacist meets on a bad link - and a state that could not name it could not be declared, so the
    // loading branch of every screen stayed unphotographed.
    'hang',
    // A SCREEN THAT SELECTS ITS OWN STEPS. /returns drives one sequence of four states off
    // ?returns= (lookup, confirm, created, history), so the selector has to travel with the
    // state the same way `open` does - otherwise the assertion reads a state the frame never
    // asked for. `settle_ms` is the state's own settle beat: that sequence types into a form and
    // waits on the answer, and the default beat photographs the screen mid-lookup.
    'returns',
    'settle_ms',
    // THE RECORD THE PAGE READS, THE ROUTER, AND THE SCREEN IT STARTS ON. The customer profile is
    // mounted with `?id=` (the harness's useParams reads it) and the strip names the tab from the
    // PATHNAME, which only exists in router mode - so a state that shows a named tab has to be able to
    // say all three. Without them the page rendered with an empty id, skipped its read and published
    // no name, which is exactly how the composition gate ended up with no subject.
    'id',
    'router',
    'route',
    // A STATE THAT IS LEGITIMATELY NAMELESS. The composition gate refuses a run with no record name
    // in a tab because `0 mismatched` over an empty population is not a pass. But one state has no
    // name to carry on purpose: the person it renders has had their identity erased, so the tab is
    // «الخصوصية» and the record name is gone from the database. Without a way to say that, the gate
    // cannot tell a state that abstains from one that has nothing to judge, and the only way past it
    // would be to give the erased person a name back - which is the defect.
    'nameless',
    // A DIALOG THE STATE OPENS BY CLICKING ITS TRIGGER. entry.tsx has read `dialog=` since the dialog-reach
    // gate was written, and no state could reach it, so a dialog could be declared in dialogs.json and
    // photographed by nobody. Same class as the nameless arm: a selector that cannot travel is a state that
    // cannot be reached.
    'dialog',
  ]) {
    const value = STATE_DEF[key];
    if (value === undefined) continue;
    const env = `HARNESS_${key.toUpperCase()}`;
    if (value === '') delete process.env[env];
    else process.env[env] = value;
  }
}
const NAMED_PROBE = {
  icons: ICON_ORDER_EXPR,
  topbar: TOPBAR_EXPR,
  shelf: SHELF_TRACK_EXPR,
  flowtabs: FLOW_TABS_EXPR,
  park: FLOW_PARK_EXPR,
  deleteundo: DELETE_UNDO_EXPR,
}[process.env.HARNESS_PROBE_NAME ?? ''];
const PROBE = NAMED_PROBE ?? process.env.HARNESS_PROBE ?? '';
// HARNESS_PACK=<dir> writes the measurement pack beside each capture, from the
// same tab and viewport as the screenshot (lens L0.3).
const PACK_DIR = process.env.HARNESS_PACK ?? '';
// A FLAG THAT REPORTS SUCCESS BY DOING NOTHING IS WORSE THAN NO FLAG. The duplicate scan lives in the pack
// writer, so HARNESS_DUPLICATE_SELFTEST=1 on its own runs no scan at all and exits 0 - which reads exactly
// like a plant that was caught. It cost four runs to notice on 2026-12-19, so it now refuses.
if (process.env.HARNESS_DUPLICATE_SELFTEST === '1' && !PACK_DIR) {
  throw new Error(
    'HARNESS_DUPLICATE_SELFTEST=1 needs HARNESS_PACK=<dir>: the duplicate scan lives in the pack writer, so without it this flag would run nothing and report success by doing nothing',
  );
}
if (PACK_DIR) mkdirSync(PACK_DIR, { recursive: true });
// A FRAME WITHOUT ITS MEASUREMENT IS NOT A CHEAPER FRAME. The roles lane shot 96 frames with `HARNESS_PACK`
// unset, so every screenshot was written and every sidecar went nowhere: the shoot succeeded, the frames looked
// right, and the pack was hollow. That is worse than a lane that has not got to the instrument, because a lane
// that has not got to it knows it has not; an unset variable is a lane that thinks it has. So the writer
// refuses - one guard at the point of writing beats any number of checks at the point of reading, and it is
// the third of the three that now close this: the shoot cannot make a hollow pack, `verify-pack` refuses one,
// and `finalize` will not emit one.
if (!PACK_DIR && process.env.HARNESS_ALLOW_BARE_FRAMES !== '1') {
  console.error(
    'REFUSING: HARNESS_PACK is not set, so every frame this run writes would carry no measurement. Set HARNESS_PACK=<dir> for a pack, or HARNESS_ALLOW_BARE_FRAMES=1 for a probe that wants a picture and knows it is not evidence.',
  );
  process.exit(78);
}
// THE TREE THIS HARNESS PHOTOGRAPHS IS THE TREE THIS HARNESS LIVES IN. This block used to name
// /tmp/ui in six places - the vite root, five aliases and the rollup input - so a build started from
// any other checkout silently bundled that one instead, and the frame was a picture of a tree nobody
// named. Measured tonight: three builds from three different working trees produced one bundle hash,
// and the page they photographed was an older checkout that predates the patch under review.
const APP_ROOT = new URL('..', import.meta.url).pathname.replace(/\/$/, '');
const REPO_ROOT = new URL('../../../', import.meta.url).pathname.replace(/\/$/, '');
const SOURCE_FINGERPRINT = sourceFingerprint(REPO_ROOT);
const RENDER_VERSION = renderVersion(REPO_ROOT, OUT);

// THE CHECK THIS HEADER CARRIES, in the gallery's phrasing: not "the build succeeded" but "the bundle
// contains the code this tree has and nothing it does not". A build that exits 0 proves nothing about
// which tree it read - three different working trees produced one bundle before the paths above were
// derived - so the emitted module ids are compared against APP_ROOT and REPO_ROOT, and one module from
// anywhere else stops the run. Proven both ways: 626 modules all under this tree passes, and with the
// build paths pointed back at another checkout it reports "120 module(s) came from outside".
let buildResult = null;
// A BUILD-TIME VALUE INLINED BY NEXT IS `undefined` HERE, AND THE SCREEN THAT PRINTS IT IS /about.
// next.config.ts sets NEXT_PUBLIC_BUILD_ID from the commit (`generateBuildId` = `git rev-parse --short=12
// HEAD`, plus `-dirty` when the tracked tree has changes). This vite build runs with `configFile: false`
// and therefore has no define block, so without this the only photographable state of that card is the
// one a real installer is never in: "not determined". The value is derived the same way Next derives it,
// so the frame carries a true build id and a modified tree still says so.
const HARNESS_BUILD_ID = (() => {
  try {
    const sha = execFileSync('git', ['rev-parse', 'HEAD'], { cwd: REPO_ROOT, encoding: 'utf8' })
      .toString()
      .trim();
    const dirty = execFileSync('git', ['status', '--porcelain', '--untracked-files=no'], {
      cwd: REPO_ROOT,
      encoding: 'utf8',
    })
      .toString()
      .trim();
    return sha.slice(0, 12) + (dirty ? '-dirty' : '');
  } catch {
    // No git in this tree: the same answer next.config.ts gives, rather than an invented id.
    return 'nogit';
  }
})();
if (!SKIP_BUILD)
  buildResult = await build({
    root: APP_ROOT,
    configFile: false,
    define: {
      'process.env.NEXT_PUBLIC_BUILD_ID': JSON.stringify(HARNESS_BUILD_ID),
    },
    logLevel: 'warn',
    oxc: { jsx: { runtime: 'automatic' } },
    resolve: {
      // The workspace packages are aliased to their SOURCE, not left to node
      // resolution. With pnpm's symlinked layout they happen to resolve to one
      // copy of React; under a hoisted install they can resolve to a second copy,
      // which throws "Invalid hook call" and paints a blank page rather than
      // failing the build. Aliasing plus dedupe makes the build independent of how
      // the box installed its dependencies.
      alias: {
        'next/link': `${APP_ROOT}/harness/shims/next-link.tsx`,
        'next/image': `${APP_ROOT}/harness/shims/next-image.tsx`,
        'next/navigation': `${APP_ROOT}/harness/shims/next-navigation.ts`,
        '@pharmaos/ui': `${REPO_ROOT}/packages/ui/src/index.ts`,
        '@pharmaos/shared': `${REPO_ROOT}/packages/shared/src/index.ts`,
        '@': `${APP_ROOT}/src`,
      },
      dedupe: ['react', 'react-dom'],
    },
    build: {
      outDir: OUT,
      emptyOutDir: true,
      minify: false,
      rollupOptions: {
        input: `${APP_ROOT}/harness/entry.tsx`,
        output: { format: 'iife', inlineDynamicImports: true },
      },
    },
  });
if (buildResult) {
  const ids = (Array.isArray(buildResult) ? buildResult : [buildResult])
    .flatMap((out) => out?.output ?? [])
    .flatMap((chunk) => Object.keys(chunk.modules ?? {}));
  if (ids.length === 0) {
    throw new Error(
      'the build reported no module ids, so the bundle cannot be tied to a tree: refusing to capture',
    );
  }
  const foreign = ids.filter(
    (id) =>
      !id.startsWith('\0') &&
      !id.startsWith('virtual:') &&
      !id.includes('/node_modules/') &&
      !id.startsWith(APP_ROOT) &&
      !id.startsWith(REPO_ROOT),
  );
  if (foreign.length > 0) {
    throw new Error(
      `the bundle is not of this tree: ${foreign.length} module(s) came from outside ${REPO_ROOT}, ` +
        `first: ${foreign.slice(0, 3).join(', ')} - the harness must photograph the tree it lives in`,
    );
  }
  stamp(`bundle is of this tree: ${ids.length} modules, all under ${REPO_ROOT}`);
}
stamp('vite build done');

const files = execFileSync('ls', [`${OUT}/assets`])
  .toString()
  .trim()
  .split('\n')
  .map((f) => `assets/${f}`);

// Which build the pixels came from. A development bundle and a production bundle render the
// same component tree differently in ways no reviewer can see by looking, so the stamp names
// the mode instead of leaving it to be assumed. Measured from the emitted bundle rather than
// from an environment variable: a bundle carrying react-dom.development is a development
// build whatever NODE_ENV said when it was built.
const BUNDLE = execFileSync(
  'cat',
  files.map((f) => `${OUT}/${f}`),
  {
    maxBuffer: 64 * 1024 * 1024,
  },
).toString();
const DEV_MARKERS = ['react-dom.development', 'This is a development build of React'];
const BUILD_MODE = DEV_MARKERS.some((marker) => BUNDLE.includes(marker)) ? 'dev' : 'prod';
// THE BUILD, NOT ONLY THE TREE. A stale server keeps the same tree and differs only in the bytes it
// serves, so a pack that names its commit and not its build cannot say what the pixels came from: the
// same commit built twice produced two different Next ids on 2026-12-19, and a frame that quotes one is
// quoting a value a reader has to trust. This id is derived from the artefacts themselves - the emitted
// bundle and the compiled app stylesheet - so the frame carries the fingerprint of the exact bytes that
// painted it, and a re-run of the same tree reproduces it.
const js = files.find((f) => f.endsWith('.js'));
const css = files.find((f) => f.endsWith('.css'));
if (!js) throw new Error('no bundle produced');
console.log('bundle:', js, 'css:', css ?? 'NONE');

// The stylesheet the product actually ships.
//
// The vite build's own CSS is a PARTIAL Tailwind compile - 136 class tokens
// against the 497 in the app's stylesheet - so a capture rendered only against
// it is a picture of the harness, not of PharmaOS. That is how a missing
// .text-end looked like a product defect: it was absent from the harness CSS
// and present in the app's. Compile globals.css through the app's own postcss
// pipeline (postcss.config.mjs) and link the result first, so the partial
// bundle CSS can only restate it.
const APP_CSS = `${OUT}/app.css`;
if (SKIP_BUILD) {
  if (!existsSync(APP_CSS))
    throw new Error(`HARNESS_SKIP_BUILD=1 but no app stylesheet at ${APP_CSS}`);
  console.log('app stylesheet: reused from the existing bundle');
} else {
  try {
    // Resolved by absolute path: the harness runs from apps/web/harness, where a
    // bare specifier cannot see the workspace's pnpm layout.
    // The stylesheet step still imported postcss and the tailwind plugin from /tmp/ui - a path on a
    // different machine's checkout. Same defect as the six the vite build had, one step later, and it
    // only shows on a box where /tmp/ui does not exist. Resolve them out of THIS tree's store instead,
    // so the same derivation covers the bundle and the stylesheet.
    const STORE = `${REPO_ROOT}/node_modules/.pnpm`;
    const storeModule = (prefix) => {
      const hit = readdirSync(STORE)
        .filter((d) => d.startsWith(prefix))
        .sort()
        .pop();
      if (!hit)
        throw new Error(`harness: no ${prefix}* in ${STORE} - cannot compile the stylesheet`);
      return `${STORE}/${hit}/node_modules`;
    };
    const postcss = (await import(`${storeModule('postcss@')}/postcss/lib/postcss.mjs`)).default;
    const tailwind = (
      await import(`${storeModule('@tailwindcss+postcss@')}/@tailwindcss/postcss/dist/index.mjs`)
    ).default;
    const appRoot = APP_ROOT;
    const globalsPath = `${appRoot}/src/app/globals.css`;
    // The plugin resolves its automatic source scan from the WORKING DIRECTORY,
    // not from `from`. Run from harness/ it scans harness/ and yields 137 class
    // tokens instead of the app's 497 - which is exactly how every capture this
    // harness has produced came to be rendered against a fraction of the
    // stylesheet. Compile from the app root, then come back.
    const cwd = process.cwd();
    process.chdir(appRoot);
    let built;
    try {
      built = await postcss([tailwind()]).process(readFileSync(globalsPath, 'utf8'), {
        from: globalsPath,
      });
    } finally {
      process.chdir(cwd);
    }
    // The app's own fonts, which the harness had never loaded. globals.css names 'Cairo Variable'
    // and 'Inter Variable', but the @font-face rules live in layout.tsx's @fontsource imports, and
    // a harness page has no layout to pull them in - so every capture was laid out in the system
    // fallback. Measured on the capture page: document.fonts.size === 0.
    //
    // Inlined rather than linked: a file:// page has a null origin and Chrome refuses a font
    // request across it (CORS), so the first attempt registered 10 faces and loaded 0.
    //
    // THE LIST IS THE APP'S, NOT THE HARNESS'S. It used to name two packages by hand, and when the
    // Arabic one was removed from apps/web the harness kept importing it and every build died with
    // ENOENT reported as a missing dependency rather than as a list that had outlived the package.
    // So it is read from apps/web/package.json: the harness inlines exactly the font packages the app
    // declares, and removing one from the app removes it here in the same commit.
    const fontPackages = Object.keys(
      JSON.parse(readFileSync(`${appRoot}/package.json`, 'utf8')).dependencies ?? {},
    ).filter((name) => name.startsWith('@fontsource'));
    if (fontPackages.length === 0) {
      // Not an error: the product may ship no self-hosted font at all, which is the state after the
      // Arabic stack moved to the system faces. It is said out loud so a capture that expects a face
      // can tell "the app ships none" from "the harness failed to inline one".
      console.log('fonts: the app declares no @fontsource package, so no face is inlined');
    }
    appFontPackages = fontPackages;
    const fontSheets = fontPackages
      .map((pkg) => `${pkg}/index.css`)
      .filter((rel) => existsSync(`${appRoot}/node_modules/${rel}`))
      .map((rel) => {
        const file = `${appRoot}/node_modules/${rel}`;
        const dir = file.slice(0, file.lastIndexOf('/'));
        return readFileSync(file, 'utf8').replace(
          /url\(\.\/files\/([^)]+)\)/g,
          (_m, name) =>
            `url(data:font/woff2;base64,${readFileSync(`${dir}/files/${name}`).toString('base64')})`,
        );
      })
      .join('\n');
    const appCss = `${fontSheets}\n${built.css}`;
    // THE PRODUCT'S OWN FACE, INLINED THE WAY THE FONTSOURCE SHEETS ARE. globals.css points at
    // /fonts/<file> in public/, which a file:// page cannot resolve - and a harness that falls back to
    // the machine's font measures a different product from the one that ships. That is how check:x-scroll
    // reported two rows clean on the build box and red on the runner for the same sha: the build box has
    // Noto Naskh installed, the runner does not. Inlining makes the capture measure the shipped face.
    const productFonts = [];
    // The minifier drops the quotes, so the pattern has to accept `url(/fonts/x)` and `url('/fonts/x')`.
    const withProductFonts = appCss.replace(/url\(['"]?\/fonts\/([^'")]+)['"]?\)/g, (match, name) => {
      const file = `${appRoot}/public/fonts/${name}`;
      if (!existsSync(file)) {
        console.log(`fonts: globals.css names ${name} and public/fonts/${name} does not exist - left as a URL`);
        return match;
      }
      productFonts.push(name);
      return `url(data:font/woff2;base64,${readFileSync(file).toString('base64')})`;
    });
    if (productFonts.length) {
      console.log(`fonts: inlined the product's own face(s): ${productFonts.join(', ')}`);
    }
    // A CAPTURE MUST NOT MEASURE A FACE THE PRODUCT DOES NOT SHIP. If the stylesheet still points at a
    // /fonts/ URL after the inlining above, the page would render in the machine's fallback and every
    // layout number from it would be a number about an unknown machine - which is exactly how the same
    // x-scroll rows came out clean on the build box and red on the runner. Refusing here is cheaper than
    // a verdict nobody can compare.
    const stillExternal = [...withProductFonts.matchAll(/url\(['"]?\/fonts\/[^'")]+['"]?\)/g)].map((m) => m[0]);
    if (stillExternal.length) {
      throw new Error(
        `harness stylesheet still points at ${stillExternal.join(', ')} - the capture would render in the machine's fallback face, not the product's`,
      );
    }
    const stampedAppCss = stampAppStylesheet(withProductFonts, SOURCE_FINGERPRINT);
    writeFileSync(APP_CSS, stampedAppCss);
    const tokens = new Set(
      [...built.css.matchAll(/\.(-?[a-zA-Z][a-zA-Z0-9_:[.\]\-/\\]*)\s*\{/g)].map((m) => m[1]),
    );
    // A capture harness that can silently render a different product than the one
    // that ships is the same class of defect as a gate that cannot prove it ran.
    // These are the utilities whose absence was invisible for a whole night.
    const required = [
      'text-end',
      'text-start',
      'bg-primary-50',
      'bg-surface-2',
      'tabular-nums',
      'antialiased',
    ];
    const absent = required.filter((c) => !tokens.has(c));
    if (absent.length) {
      throw new Error(
        `harness stylesheet is missing ${absent.join(', ')} - the capture would not be the product`,
      );
    }
    if (tokens.size < 450) {
      throw new Error(`harness stylesheet has only ${tokens.size} class tokens (expected ~497)`);
    }
    console.log(
      `app stylesheet compiled CSS: ${Buffer.byteLength(built.css)} bytes, ${tokens.size} class tokens; ` +
        `app.css artifact: ${Buffer.byteLength(stampedAppCss)} bytes including embedded fonts and source-fingerprint marker`,
    );
    stamp('app stylesheet compiled');
  } catch (error) {
    throw new Error(`could not compile the app stylesheet: ${error.message}`);
  }
}

// Every capture says which tree it came from and when. A picture that cannot
// be dated gets judged as if it were current - that is how a fixed defect came
// back as a fresh finding. The stamp is drawn into the image, so it survives
// being forwarded.
const gitOut = (args) => {
  try {
    return execFileSync('git', args, { cwd: REPO_ROOT, stdio: 'pipe' }).toString().trim();
  } catch {
    return '';
  }
};
const COMMIT = gitOut(['rev-parse', '--short', 'HEAD']) || 'unknown';

// A RUN'S FRAMES ARE ITS OWN. This path used to be /downloads/<state>-<page>-<width>-<theme>.png,
// so a second run of the same state OVERWROTE the first. That is how a round's before-frames
// disappeared when the round was re-shot after its fixes: the reviewer had read them, so the loss
// was caught by luck, and a lane that re-shot first and read later would have lost the evidence
// and never known. Nothing may overwrite. Every run writes into its own directory named for the
// commit and the run's start time; HARNESS_RUN_DIR names one explicitly when a lane wants to.
// A RUN DIRECTORY NAMED BY A CLOCK IS NOT UNIQUE. Two runs of the same state on the same commit in the
// same minute wrote the same paths, and the second silently overwrote the first - measured on 2026-12-19:
// a lane compared a "coarse" frame against a mouse frame and found ZERO changed pixels, because both files
// were the second render. The flag worked; the directory name did not. A path that claims to be a run and
// is a collision is the provenance family at the directory level, so the name now carries a suffix until it
// names something that does not exist. HARNESS_RUN_DIR still wins when a lane names one on purpose.
const BASE_RUN_DIR =
  process.env.HARNESS_RUN_DIR ||
  // A RUN DIRECTORY THAT EXISTS ON ONE MACHINE IS A GATE THAT RUNS ON ONE MACHINE. This defaulted to
  // /downloads/runs, a path that exists on the developer's box and nowhere else: on a GitHub runner the
  // receipt-print step died with "EACCES: permission denied, mkdir '/downloads/runs/20062f2-...'" before it
  // measured a single sheet - an instrument reporting on its own output path instead of on its subject.
  // The developer's box keeps /downloads; everywhere else the run lands in the OS temp directory, and
  // HARNESS_RUN_DIR still overrides both.
  `${existsSync('/downloads') ? '/downloads' : tmpdir()}/runs/${COMMIT}${gitOut(['status', '--porcelain']) ? '-dirty' : ''}-${new Date()
    .toISOString()
    .replace(/[:.]/g, '')
    .slice(0, 15)}`;
let RUN_DIR = BASE_RUN_DIR;
if (!process.env.HARNESS_RUN_DIR) {
  for (let n = 2; existsSync(RUN_DIR) && readdirSync(RUN_DIR).length > 0; n += 1) {
    RUN_DIR = `${BASE_RUN_DIR}-r${n}`;
  }
}
mkdirSync(RUN_DIR, { recursive: true });
console.log('run directory:', RUN_DIR);
const DIRTY = gitOut(['status', '--porcelain']) ? '+dirty' : '';
// A round's evidence is one render, one commit, one viewport. A capture taken from a
// working tree is not from a commit, and the stamp strip in the corner says so in
// pixels - measured: a dirty render differs from the clean one by 1,091 pixels inside
// the stamp, which is the only thing that changes and is exactly the thing a reviewer
// must not have to notice. Reporting it in a message is not a control; a person reading
// a stamp is the last line of defence and it failed once. So round evidence - a run
// that writes a measurement pack - refuses to run on a dirty tree.
if (DIRTY && process.env.HARNESS_PACK && process.env.HARNESS_ALLOW_DIRTY !== '1') {
  throw new Error(
    'refusing to write round evidence from a dirty tree: ' +
      (gitOut(['status', '--porcelain']) || '').trim().split('\n').slice(0, 5).join(' | ') +
      ' - commit it, or pass HARNESS_ALLOW_DIRTY=1 for a deliberate exploratory capture',
  );
}
// A FIELD CALLED Tree MUST HOLD A TREE, AND A HASH IS NOT A LABEL. HARNESS_TREE was handed a
// commit for two rounds and the slot recorded it verbatim, so every sidecar carried a commit
// under a tree's name while the bundle's own sourceTree disagreed - and a tree that matched
// neither was forwarded to four seats. A hash passed here is not a name for a tree, so it is
// ignored and the slot falls back to the bundle's own sourceTree, which is the value the
// freshness check compares against and the one SourceTree already carries.
const TREE_LABEL =
  process.env.HARNESS_TREE && !/^[0-9a-f]{7,40}$/.test(process.env.HARNESS_TREE)
    ? process.env.HARNESS_TREE
    : '';
const STAMP = `${TREE_LABEL || COMMIT}${DIRTY} · ${BUILD_MODE} · ${new Date().toISOString().slice(0, 16).replace('T', ' ')}Z`;
// NO STAMP IN THE PIXELS BY DEFAULT. A burned-in tree and timestamp is harness furniture inside a
// picture of the product: it reads as part of the screen to anyone outside this project, and a
// reviewer should not have to know which pixels are ours. Provenance lives in the pack and in the
// log line instead, both of which name the tree, the commit and the capture mode. HARNESS_STAMP=1
// draws it again for a round log that wants a visible corner; HARNESS_NO_STAMP=1 still means what it
// said. What the stamp SAYS is untouched - only when it is drawn.
const NO_STAMP = process.env.HARNESS_STAMP !== '1' || process.env.HARNESS_NO_STAMP === '1';

stamp('html ready');
// The viewport meta is not decoration: without it a phone-emulated capture lays
// out at Chrome's 980px fallback and the "390" image is a 980px page scaled into
// a 390px frame - a width nobody declared, measuring a layout no cashier sees.
const html = `<!doctype html><html dir="rtl" lang="ar"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
${css ? `<link rel="stylesheet" href="./${css}">` : ''}
<link rel="stylesheet" href="./app.css">
<style>html,body{margin:0;background:var(--page-bg,#fff)}
${
  NO_STAMP
    ? ''
    : `#stamp{position:fixed;inset-inline-start:0;bottom:0;z-index:9999;padding:2px 6px;font:11px/1.4 ui-monospace,monospace;
background:rgba(0,0,0,.62);color:#fff;pointer-events:none;letter-spacing:.02em}`
}</style>
</head><body><div id="root"></div>${NO_STAMP ? '' : `<div id="stamp">${STAMP}</div>`}<script src="./${js}"></script></body></html>`;
// One stylesheet, and it is the app's. A second sheet is how a partial compile
// silently won the cascade for a whole night (the hero's md:block lost to
// .hidden), so the harness refuses to build a page that carries two.
const sheetCount = (html.match(/rel="stylesheet"/g) ?? []).length;
if (sheetCount !== 1 || css) {
  throw new Error(
    `the capture page must carry exactly one stylesheet, the app's - found ${sheetCount} link(s) and ${css ? 'a bundle CSS asset' : 'no bundle CSS asset'}`,
  );
}
writeFileSync(`${OUT}/page.html`, html);

// Check the files Chrome will actually load. A reused build can rewrite this wrapper, so page.html
// alone is not evidence that its JS/CSS was compiled from the source in the named tree.
const FRESHNESS = assertFreshBundle({ root: REPO_ROOT, out: OUT });
const SOURCE_COMMIT = gitOut(['rev-parse', 'HEAD']) || null;
const SOURCE_TREE = gitOut(['rev-parse', 'HEAD^{tree}']) || null;
const SOURCE_DIRTY =
  SOURCE_COMMIT && SOURCE_TREE ? Boolean(gitOut(['status', '--porcelain'])) : null;
let BUNDLE_PROVENANCE;
if (SKIP_BUILD) {
  BUNDLE_PROVENANCE = readBundleProvenance(OUT);
  if (
    !matchesNamedTree({
      provenance: BUNDLE_PROVENANCE,
      commit: SOURCE_COMMIT || 'unknown',
      fingerprint: SOURCE_FINGERPRINT,
      treeLabel: TREE_LABEL,
    })
  ) {
    throw new Error(
      `refusing capture: bundle ${BUNDLE_PROVENANCE.buildId} was compiled from a different source tree ` +
        `(${BUNDLE_PROVENANCE.sourceCommit || 'no commit'}, ${BUNDLE_PROVENANCE.sourceFingerprint || 'no fingerprint'}); ` +
        `current tree is ${TREE_LABEL || COMMIT} (${SOURCE_FINGERPRINT}). Rebuild before capturing.`,
    );
  }
} else {
  BUNDLE_PROVENANCE = writeBundleProvenance(OUT, {
    commit: SOURCE_COMMIT,
    tree: SOURCE_TREE,
    dirty: SOURCE_DIRTY,
    fingerprint: SOURCE_FINGERPRINT,
    renderVersion: RENDER_VERSION,
  });
}
const REBUILT_FROM_NAMED_TREE = matchesNamedTree({
  provenance: BUNDLE_PROVENANCE,
  commit: SOURCE_COMMIT || 'unknown',
  fingerprint: SOURCE_FINGERPRINT,
  treeLabel: TREE_LABEL,
});
if (!REBUILT_FROM_NAMED_TREE) {
  throw new Error(
    `refusing capture: bundle ${BUNDLE_PROVENANCE.buildId} cannot be tied to named tree ${TREE_LABEL || COMMIT}`,
  );
}
stamp(
  `bundle provenance id=${BUNDLE_PROVENANCE.buildId.slice(0, 16)} sourceCommit=${BUNDLE_PROVENANCE.sourceCommit || 'unknown'} ` +
    `matchesNamedTree=${REBUILT_FROM_NAMED_TREE}; oldestAsset=${FRESHNESS.bundle.path}`,
);

// HARNESS_BUILD_ONLY=1 stops after writing page.html. CI needs the built page
// for the DOM checks (the icon-side check reads rects, not pixels) and must not
// pay for a screenshot, which is the slow half and the half that hangs.
if (process.env.HARNESS_BUILD_ONLY === '1') {
  console.log('build-only: page.html written, no captures');
  process.exit(0);
}

const shots = [];
// THE COMPOSITION GATE'S POPULATION, COUNTED FOR THE WHOLE RUN. A gate that reports "0 mismatched" on a
// run whose frames carried no record name has reported on nothing - the sixth time this tree produced an
// instrument whose subject was absent. So the counts are carried to the end of the pass and the pass
// FAILS when no frame carried one, rather than printing a zero that reads as a pass.
let composeFrames = 0;
let composeNamedFrames = 0;
let composeNamedChips = 0;
const PAGE = process.env.HARNESS_PAGE ?? 'home';
const SCROLL = process.env.HARNESS_SCROLL ?? '';
// HARNESS_WIDTHS lets one build serve a whole capture set - the bar's five
// widths, for instance - instead of paying for a build per width. The build is
// the expensive half; each launch is a couple of seconds when the machine can
// fork at all.
// Every entry must be w:h:label. An entry without its height used to pass
// "1440,undefined" to Chrome as the viewport, which it did not reject: the
// capture kept whatever size the tab already had, so a 390 capture was laid out
// at 1440 and a table that hides three columns below 640px looked broken. Two
// "widths" produced byte-identical measurements, which is what gave it away.
// A malformed entry is a harness bug, so it stops the run instead of rendering.
const WIDTHS = (process.env.HARNESS_WIDTHS ?? DEFAULT_WIDTHS).split(',').map((entry) => {
  const parts = entry.split(':');
  if (parts.length !== 3 || !parts[0] || !parts[1] || !parts[2]) {
    throw new Error(
      `HARNESS_WIDTHS entry "${entry}" is not w:h:label - every entry needs all three, e.g. 390:844:narrow`,
    );
  }
  const [w, h, name] = parts;
  if (!Number(w) || !Number(h)) {
    throw new Error(`HARNESS_WIDTHS entry "${entry}" has a non-numeric width or height`);
  }
  return [name, `${w},${h}`];
});
// A RUN THAT OMITS A REQUIRED ARM IS NOT A PACK OF THE SCREEN. Measured 2026-12-20: 55 run directories held 88
// `-desktop-` frames and 0 at 768 or 1024, and the first look at 768/1024 on the home screen found a real defect.
// Refused here, before a frame exists, because a pack missing an arm cannot say so afterwards - the frames look
// complete and the arm nobody shot is the one nobody checked. Every arm in REQUIRED_ARMS is required, and
// 768 portrait (arm `tablet`) joined them on 2026-12-20 as the counter tablet - per pack-arms.mjs.
{
  const missing = missingArms(WIDTHS.map(([name]) => name));
  if (missing.length) {
    throw new Error(
      `this run omits required arm(s) ${missing.join(', ')} - every pack covers ${REQUIRED_ARMS.join(', ')} ` +
        `(${REQUIRED_ARMS.map((a) => `${a}=${ARM_WIDTHS[a]}`).join(', ')}). Set HARNESS_WIDTHS to include them, ` +
        `or use the default "${DEFAULT_WIDTHS}". A width nobody shoots is a width where a layout defect lives ` +
        `undisturbed: 88 desktop frames against 0 at 768/1024 on 2026-12-20.`,
    );
  }
}
// Chrome's own --screenshot + --virtual-time-budget path hangs at 390 wide on
// this box and returns in 1.9s at 1440 with the same page and flag (budget 500,
// 2000 and 6000 all time out at 390; no running animations at either width).
//
// Do not put --virtual-time-budget back thinking it makes a capture faster or
// steadier. Measured, same page, 16 Dec:
//   --window-size=1440,900 --virtual-time-budget=2000  -> exit 0, 105,939 bytes, 1.9s
//   --window-size=390,844  --virtual-time-budget=500   -> exit 124 (never returns)
//   --window-size=390,844  --virtual-time-budget=2000  -> exit 124 (never returns)
//   --window-size=390,844  --virtual-time-budget=6000  -> exit 124 (never returns)
//   --window-size=390,844  (no flag)                   -> exit 0, 47,412 bytes
// The stall is inside Chrome's virtual-time clock at narrow widths, not in the
// page: document.getAnimations() is empty at both widths. CDP capture is
// width-independent, so that is what this harness uses.
// So the capture goes through CDP, which is width-independent: one process per
// shot, one screenshot request, the same viewport the CLI flag would have used.
// An instrument that degrades the machine it measures on is not measuring a clean machine.
// 182 chrome processes accumulated as zombies in one evening, chrome startup went from 3.7s to
// 34s, and two captures then failed their own assertion because the page had not settled. So
// every chrome this harness spawns is tracked, killed on the way out through any exit path, and
// the pack records how many were running when the run started and when it ended.
const SPAWNED = new Set();
function countChrome() {
  try {
    const dirs = readdirSync('/proc').filter((d) => /^\d+$/.test(d));
    let n = 0;
    for (const d of dirs) {
      try {
        const comm = readFileSync(`/proc/${d}/comm`, 'utf8').trim();
        if (comm !== 'chrome' && comm !== 'chrome_crashpad') continue;
        // Only live ones count. A killed chrome whose parent never waited on it becomes a zombie,
        // and zombies are unreapable from here - counting them would make every run look like it
        // leaked and hide whether the reaper works at all.
        const stat = readFileSync(`/proc/${d}/stat`, 'utf8');
        const state = stat.slice(stat.lastIndexOf(')') + 2, stat.lastIndexOf(')') + 3);
        if (state === 'Z') continue;
        n += 1;
      } catch {
        /* the process went away between readdir and read, which is the good case */
      }
    }
    return n;
  } catch {
    return null;
  }
}
function reapChrome() {
  for (const child of SPAWNED) {
    try {
      if (child.exitCode === null && child.signalCode === null) child.kill('SIGKILL');
    } catch {
      /* already gone */
    }
  }
  SPAWNED.clear();
}
process.on('exit', reapChrome);
for (const sig of ['SIGINT', 'SIGTERM', 'SIGHUP']) {
  process.on(sig, () => {
    reapChrome();
    process.exit(1);
  });
}
process.on('uncaughtException', (err) => {
  reapChrome();
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});

/**
 * WHICH POINTER AN ARM IS SHOT UNDER, DECLARED AND THEN VERIFIED IN THE TAB.
 *
 * Every capture in this harness enabled touch emulation unconditionally, so every arm reported
 * `pointerRule: coarse` - including 1440 - and the target floor that keys on the pointer was applied to
 * desktop frames as if a finger were on them. That is an instrument state, not a device class, and a
 * report that reads it as one measures the wrong rule. The arms say what they are: 390, 768 and 320 are
 * finger widths; 1024 and 1440 are pointer screens. Each launch sets Blink's own pointer enums and the
 * tab is asked afterwards, because a flag that silently did not take is a frame with the wrong label.
 */
const FINGER_ARMS = new Set(['narrow', 'small', 'tablet', 'desktop-coarse']);
function pointerModeFor(label) {
  if (process.env.HARNESS_COARSE_POINTER === '1') return 'coarse';
  if (process.env.HARNESS_HOVER_MEDIA === '1') return 'fine';
  return FINGER_ARMS.has(String(label).split('/')[0]) ? 'coarse' : 'fine';
}

async function captureViaCdp(size, url, png, label) {
  const width = Number(size.split(',')[0]);
  const height = Number(size.split(',')[1]);
  const pointerMode = pointerModeFor(label);
  // A CAPTURE MUST NOT INHERIT THE PREVIOUS ONE'S BROWSER STATE. The cart is client
  // state and it survives in this profile, so the same command produced different
  // frames depending on what ran before it - and a frame named "empty" could hold a
  // sale. Auth is not in the profile: entry.tsx answers /api/v1/auth/me from the
  // fixture, so wiping it costs nothing and makes every capture hermetic.
  const profileDir = `/tmp/chrome-harness-${width}x${height}-${label.replace(/\W/g, '-')}`;
  rmSync(profileDir, { recursive: true, force: true });
  const chrome = spawn(
    CHROME,
    [
      '--headless=new',
      '--disable-gpu',
      '--no-sandbox',
      '--hide-scrollbars',
      '--allow-file-access-from-files',
      '--remote-debugging-port=0',
      `--user-data-dir=${profileDir}`,
      `--window-size=${size}`,
      // A hover-capable pointer is a property of the BROWSER, not of a capture, and it is decided at
      // launch. Measured by experiment on this Chrome - six candidate flag sets, each launched and
      // asked matchMedia in its own tab: without these, (hover: hover), (any-hover: hover),
      // (pointer: fine) and (any-pointer: fine) are all false; with this set all four are true. The
      // numbers are Blink's own enums - hover none 1 / hover 2, pointer none 1 / coarse 2 / fine 4 -
      // and they are verified in the tab below rather than trusted, because a wrong number would
      // produce a frame labelled hover with no hover style in it.
      // Blink's enums: hover none 1 / hover 2, pointer none 1 / coarse 2 / fine 4.
      ...(pointerMode === 'fine'
        ? [
            '--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4',
          ]
        : [
            '--blink-settings=primaryHoverType=1,availableHoverTypes=1,primaryPointerType=2,availablePointerTypes=2',
          ]),
      // THE OTHER POINTER. The same launch property, set the other way: no hover, and a COARSE pointer -
      // Blink's enums are hover none 1 / hover 2, pointer none 1 / coarse 2 / fine 4. Without a coarse path
      // every capture in this harness has been a mouse capture, so a `@media (pointer: coarse)` block was
      // never rendered by any frame and the target-size floor that depends on it was never applied to a
      // touch frame. Verified in the tab below, like the hover set, because a wrong number would produce a
      // frame labelled coarse with mouse metrics in it.
      ...(process.env.HARNESS_COARSE_POINTER === '1'
        ? [
            '--blink-settings=primaryHoverType=1,availableHoverTypes=1,primaryPointerType=2,availablePointerTypes=2',
          ]
        : []),
      'about:blank',
    ],
    { stdio: ['ignore', 'ignore', 'pipe'] },
  );
  SPAWNED.add(chrome);
  chrome.on('exit', () => SPAWNED.delete(chrome));
  let wsUrl = '';
  let stderr = '';
  const devtools = new Promise((resolve, reject) => {
    chrome.stderr.on('data', (chunk) => {
      stderr += String(chunk);
      const m = /DevTools listening on (ws:\/\/\S+)/.exec(stderr);
      if (m && !wsUrl) {
        wsUrl = m[1];
        resolve();
      }
    });
    chrome.on('exit', (code) => {
      if (!wsUrl) reject(new Error(`chrome exited ${code} before DevTools: ${stderr.slice(-400)}`));
    });
  });
  await devtools;
  stamp(`chrome up      ${label}`);
  let page;
  for (let i = 0; i < 40 && !page; i++) {
    const list = await attachFetch(`http://127.0.0.1:${new URL(wsUrl).port}/json/list`)
      .then((r) => r.json())
      .catch(() => []);
    page = list.find((t) => t.type === 'page');
    if (!page) await new Promise((r) => setTimeout(r, 250));
  }
  let id = 0;
  const pending = new Map();
  const target = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve) => target.addEventListener('open', resolve, { once: true }));
  target.addEventListener('message', (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      pending.get(msg.id)(msg.result);
      pending.delete(msg.id);
    }
  });
  const tSend = (method, params = {}) =>
    new Promise((resolve) => {
      const n = ++id;
      pending.set(n, resolve);
      target.send(JSON.stringify({ id: n, method, params }));
    });
  await tSend('Page.enable');
  // A 390 capture is a phone, so it emulates a phone: with mobile:false the page
  // lays out as a desktop window squeezed into 390px, which is not the screen a
  // cashier holds and not the screen the narrow media queries describe. The width
  // in CSS pixels is the same either way; the viewport meta handling is not.
  await tSend('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  // A CAPTURE WITH NO POINTER MEASURES NOTHING ABOUT TARGET SIZES. Headless Chrome reports
  // (pointer: none) unless a touch device is emulated, so every height in a pack was the desktop
  // branch read at a phone width and `targets` was rightly refused as NOT MEASURED. One emulated
  // touch point makes (pointer: coarse) true, which is what a till's counter is.
  await tSend('Emulation.setTouchEmulationEnabled', {
    enabled: pointerMode === 'coarse',
    maxTouchPoints: pointerMode === 'coarse' ? 1 : 0,
  });
  // Headless Chrome reports (hover: none), (any-hover: none) and (pointer: coarse) even at a
  // desktop width, and Tailwind puts its `hover:` utilities inside `@media (hover: hover)`. So in
  // every capture this harness took before this, no hover style existed at all - which is the real
  // reason forcing :hover on a control changed nothing. Emulation.setEmulatedMedia does not move it
  // (measured: still (hover: none) after setting), because a pointer that can hover is a launch
  // property of the browser, not of a page. HARNESS_HOVER_MEDIA=1 therefore launches Chrome with
  // Blink's own pointer and hover settings, and this asserts in the tab that they took.
  {
    const media = await tSend('Runtime.evaluate', {
      expression:
        "JSON.stringify({hover: matchMedia('(hover: hover)').matches, coarse: matchMedia('(pointer: coarse)').matches, anyCoarse: matchMedia('(any-pointer: coarse)').matches, fine: matchMedia('(pointer: fine)').matches})",
      returnByValue: true,
    });
    const state = JSON.parse(media?.result?.value ?? '{}');
    stamp(`pointer ${pointerMode}  ${label} ${JSON.stringify(state)}`);
    if (
      pointerMode === 'coarse' &&
      (state.coarse !== true || state.fine === true || state.anyCoarse !== true)
    ) {
      throw new Error(
        `this arm asked for a coarse pointer and the browser reports ${JSON.stringify(state)} at ${label}: ` +
          'the launch settings did not take, so the frame would be a mouse frame with a finger label on it',
      );
    }
    if (
      pointerMode === 'fine' &&
      (state.fine !== true ||
        state.coarse === true ||
        state.anyCoarse === true ||
        state.hover !== true)
    ) {
      throw new Error(
        `this arm asked for a fine pointer and the browser reports ${JSON.stringify(state)} at ${label}: ` +
          'the touch emulation or the launch settings did not take, so the frame would carry a finger state on a pointer arm',
      );
    }
  }
  const loaded = new Promise((resolve) => {
    const onMsg = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.method === 'Page.loadEventFired') {
        target.removeEventListener('message', onMsg);
        resolve();
      }
    };
    target.addEventListener('message', onMsg);
  });
  // THE CONSOLE IS CAPTURED IN THE BUNDLE, NOT HERE. An injected hook was tried twice through this
  // line and through an evaluate after load; both ran and neither took, so a probe written through
  // them was never recorded - a dead instrument that looked like a fix. harness/entry.tsx installs it
  // in the page's own realm before React mounts, where the install is verifiable, and the pack reads
  // `consoleLog` from there.
  // A PAGE WHOSE CONTENT IS ON PAPER IS MEASURED WHERE IT LIVES: print media, before the load,
  // because `display:none` on screen means a capture of it is a capture of nothing.
  await emulateForPage(tSend, PAGE);
  await tSend('Page.navigate', { url });
  await loaded;
  // The harness draws its watermark in an effect after load; two frames plus a
  // settle beat is what the CLI's virtual-time budget was buying us.
  // A state that has to be driven - an open panel, an attached customer, a failed request -
  // needs its hook to finish before the probe reads the page and the shutter opens. The
  // hooks fire at 1,600ms; at the plain 1,500ms settle the capture was taken before they
  // ran, and two states came back as pictures of an empty cart. The settle waits for them
  // when a hook was asked for, and only then.
  // A driven state (a form filled in steps) needs longer than a resting one, so a run can
  // ask for its own settle instead of the harness guessing at it. Default unchanged.
  const SETTLE_MS = process.env.HARNESS_SETTLE_MS
    ? Number(process.env.HARNESS_SETTLE_MS)
    : process.env.HARNESS_OPEN || process.env.HARNESS_ERROR
      ? 3200
      : 1500;
  await new Promise((r) => setTimeout(r, SETTLE_MS));
  stamp(`page loaded    ${label}`);

  // A CHART PHOTOGRAPHED MID-ANIMATION IS A PICTURE OF THE PRODUCT MOVING, NOT OF WHAT IT DRAWS.
  // Recharts animates a line by drawing its path a little further on every frame, and the settle above
  // fires while that is still running: measured on the reports trend at 1440, the delivered frame's line
  // stopped 19px short of the last tick and the ink never reached the day it named - while a capture with
  // the animation off drew to 1214 against a tick at 1215. Three readers measured the shortfall on four
  // frames and all three were right about the pixels and wrong about the cause, because the artefact was
  // in the capture. So the shutter waits for every chart path to stop changing before it opens, which
  // needs nothing from the product and covers every chart anyone adds later.
  const CHART_REST = `(() => {
    const paths = [...document.querySelectorAll('.recharts-curve, .recharts-line-curve, .recharts-area-curve')];
    if (paths.length === 0) return null;
    return paths.map((p) => (p.getAttribute('d') || '') + '|' + (p.getAttribute('width') || '')).join('~');
  })()`;
  let previousChart = null;
  for (let attempt = 0; attempt < 40; attempt += 1) {
    const now = await tSend('Runtime.evaluate', { expression: CHART_REST, returnByValue: true });
    const signature = now?.result?.value ?? null;
    if (signature === null) break; // no chart on this page
    if (signature === previousChart) break; // two reads apart: the paths are at rest
    previousChart = signature;
    await new Promise((r) => setTimeout(r, 100));
  }

  // A state behind a click. Until now the harness could only reach states a URL parameter could
  // seed, so every modal, every tab and every row action was unreachable by any capture - and a
  // screen no capture reaches is a screen whose gates report zero for want of pixels, not for
  // want of defects. Steps run in order, each one a click on an element that must exist; a step
  // whose target never appears fails the run instead of writing a frame of the previous state.
  const CLICKS = (process.env.HARNESS_CLICKS ?? '')
    .split(';')
    .map((c) => c.trim())
    .filter(Boolean);
  for (const step of CLICKS) {
    const at = step.indexOf('=');
    const kind = at === -1 ? 'text' : step.slice(0, at);
    const needle = at === -1 ? step : step.slice(at + 1);
    // A STEP THAT TYPES, because a state behind a filled form is a state behind a form nobody could
    // fill: the roles screen's create failure only exists after two fields carry text and the button
    // they enable is pressed. `type=<css selector>::<value>`.
    //
    // TWO IN-PAGE WAYS OF TYPING BOTH LIED, so this types the way a person does. The prototype's value
    // setter with an input event left React's controlled input holding its own empty state; the browser's
    // own execCommand('insertText') fired and the next render put the empty string back. Each looked
    // right at the moment it ran and the field measured "" a moment later, so the click that followed
    // pressed a disabled button and the frame was the resting screen wearing the state's name. CDP's
    // Input.insertText is the browser's real text path into the focused element, and the step re-reads
    // the field afterwards: a keystroke that did not land fails the run.
    let hit = false;
    if (kind === 'type') {
      const cut = needle.indexOf('::');
      if (cut === -1)
        throw new Error(
          `drive step "${step}" is type= but names no value: use type=<css selector>::<value>`,
        );
      const selector = needle.slice(0, cut);
      const value = needle.slice(cut + 2);
      for (let i = 0; i < 30 && !hit; i += 1) {
        const focused = await tSend('Runtime.evaluate', {
          expression: `(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; el.focus(); return document.activeElement === el; })()`,
          returnByValue: true,
        });
        if (focused?.result?.value === true) {
          await tSend('Input.insertText', { text: value });
          const read = await tSend('Runtime.evaluate', {
            expression: `(() => { const el = document.querySelector(${JSON.stringify(selector)}); return el ? el.value : null; })()`,
            returnByValue: true,
          });
          hit = read?.result?.value === value;
        }
        if (!hit) await new Promise((r2) => setTimeout(r2, 100));
      }
    } else if (kind === 'select') {
      // `select=<css selector>::<value>`. A native select cannot be driven by typing, and clicking an
      // option inside a closed dropdown is a gesture CDP cannot make on the native control - so the
      // step sets the value through the platform setter and dispatches the change a person's choice
      // dispatches, then READS IT BACK. A selection that did not land fails the run, for the same
      // reason the typing step re-reads its field: the frame must not be the resting screen wearing
      // the state's name.
      const cut = needle.indexOf('::');
      if (cut === -1)
        throw new Error(
          `drive step "${step}" is select= but names no value: use select=<css selector>::<value>`,
        );
      const selector = needle.slice(0, cut);
      const value = needle.slice(cut + 2);
      for (let i = 0; i < 30 && !hit; i += 1) {
        const r = await tSend('Runtime.evaluate', {
          expression: `(() => {
            const found = document.querySelector(${JSON.stringify(selector)});
            // THE SELECT MAY BE INSIDE THE THING THE ID NAMES. The product's Select puts the id on its
            // wrapper, so setting .value on the wrapper silently did nothing and the step reported the
            // target missing - a wrong diagnosis for a right selector. Find the select, not the id.
            const el = found && found.tagName === 'SELECT' ? found : found ? found.querySelector('select') : null;
            if (!el) return null;
            const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
            setter.call(el, ${JSON.stringify(value)});
            el.dispatchEvent(new Event('change', { bubbles: true }));
            return el.value;
          })()`,
          returnByValue: true,
        });
        hit = r?.result?.value === value;
        if (!hit) await new Promise((r2) => setTimeout(r2, 100));
      }
    } else {
      const expr =
        kind === 'css'
          ? `(() => { const els = Array.from(document.querySelectorAll(${JSON.stringify(needle)})); const el = els.find((e) => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 && !e.disabled && e.getAttribute('aria-disabled') !== 'true'; }); if (!el) return false; el.click(); return true; })()`
          : `(() => {
              // A DISABLED FIRST MATCH USED TO END THE SEARCH. The users screen puts a disabled deactivate on
              // the signed-in person's own row and an enabled one on every other row, so \`text=\u062a\u0639\u0637\u064a\u0644\`
              // took the first match, found it disabled and returned false for all thirty attempts - "never
              // found its target" for a control drawn four times on the screen. The css branch already
              // skipped disabled elements and picked the first usable one; the text branch now does the same,
              // so the two ways of naming a control cannot disagree about which one is clickable.
              const n = ${JSON.stringify(needle)};
              const all = Array.from(document.querySelectorAll('button,[role="tab"],[role="button"],a')).filter((b) => (b.textContent || '').replace(/\\s+/g, ' ').trim() === n);
              const el = all.find((b) => { const r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !b.disabled && b.getAttribute('aria-disabled') !== 'true'; });
              if (!el) return all.length ? 'all-disabled' : 'absent';
              el.click(); return 'clicked';
            })()`;
      let why = 'absent';
      for (let i = 0; i < 30 && !hit; i += 1) {
        const r = await tSend('Runtime.evaluate', { expression: expr, returnByValue: true });
        // The css branch answers a boolean; the text branch answers why it could not, because "never found"
        // and "found only disabled" are two different facts about a screen and the old message reported the
        // second as the first.
        const value = r?.result?.value;
        hit = value === true || value === 'clicked';
        if (!hit && typeof value === 'string') why = value;
        if (!hit) await new Promise((r2) => setTimeout(r2, 100));
      }
      if (!hit && why === 'all-disabled')
        throw new Error(
          `drive step "${step}" matched only disabled or hidden controls at ${label} - the control is on the screen and cannot be pressed, so nothing was written`,
        );
    }
    if (!hit)
      throw new Error(
        `drive step "${step}" never found its target at ${label} - nothing was written`,
      );
    stamp(`clicked        ${label} ${step}`);
    await new Promise((r2) => setTimeout(r2, 500));
  }
  // A FAILURE STATE THAT INTERCEPTED NOTHING IS NOT A FAILURE STATE. `?fail=` answers one pathname with a
  // 500; if no request ever carried that pathname, the screen never failed, the frame is the resting page,
  // and the run is green over a branch nothing exercised. The admin lane's users run did exactly that: it
  // asked for `&fail=/active`, no request has that pathname, and the result was a clean run and a frame of
  // the unchanged list - read as "the toast does not land in a capture" for a round. `__allPaths` already
  // records every path the page asked for, so the arm can name what it did ask for instead of only saying
  // the interception missed.
  const INTERCEPT = process.env.HARNESS_ERROR
    ? process.env.HARNESS_ERROR
    : process.env.HARNESS_PLANT
      ? (process.env.HARNESS_PLANTPATH ?? process.env.HARNESS_PLANT)
      : process.env.HARNESS_HANG
        ? process.env.HARNESS_HANG
        : '';
  // A FIXTURE THAT PLANTS MONEY WHICH CANNOT BE TRUE MUST NOT PRODUCE A FRAME. The fixtures check themselves
  // as they answer - the counter's day against the open session's expected figure, on a single-shift day -
  // and record any disagreement on `window.__fixtureContradictions`. This reads that list before the shutter
  // and refuses, because a frame is evidence: a PNG of a screen that could not exist gets scored by a judge
  // who has no way to know the money was never possible, and the round is spent on a fixture bug.
  const contradictory = await tSend('Runtime.evaluate', {
    expression: `JSON.stringify(window.__fixtureContradictions || [])`,
    returnByValue: true,
  });
  let contradictions = [];
  try {
    contradictions = JSON.parse(contradictory?.result?.value ?? '[]');
  } catch {
    contradictions = [];
  }
  if (Array.isArray(contradictions) && contradictions.length > 0) {
    throw new Error(
      `the fixtures disagree with themselves at ${label}, so no frame was written: ${contradictions.join('; ')}. A planted state whose money cannot be true is a fixture bug, not a screen to photograph - fix the fixture and re-capture`,
    );
  }

  if (INTERCEPT) {
    const asked = await tSend('Runtime.evaluate', {
      expression: `(() => { const req = window.__requests || []; return JSON.stringify({ hit: req.filter((x) => x && (x.failed || x.planted || x.hung)).length, asked: (window.__allPaths || []).slice(0, 40) }); })()`,
      returnByValue: true,
    });
    let seen = { hit: 0, asked: [] };
    try {
      seen = JSON.parse(asked?.result?.value ?? '{}');
    } catch {
      seen = { hit: 0, asked: [] };
    }
    if (!seen.hit)
      throw new Error(
        `the state asked for an interception of "${INTERCEPT}" at ${label} and no request carried that path - the page asked for: ${(seen.asked ?? []).join(', ') || '(none)'}. An interception that never fired is a failure state that was never exercised, and it looks exactly like one that fired and recovered`,
      );
    stamp(`intercepted    ${label} ${INTERCEPT}`);
  }
  // A CLICK THAT RE-RENDERS LOSES THE SCROLL, AND THE FRAME THAT NEEDED IT WAS THE ONE WITH BOTH.
  // `?scroll=target:<name>` is applied by the page once, on load; a state that reaches its evidence
  // by clicking the pager lands after that pass, and the re-render puts the scroll back at the top.
  // At 1440 the evidence still happened to be on screen, so only the tablet width failed - and it
  // failed its own assertion rather than writing a frame of the previous state, which is why this is
  // a harness fix and not a product one. Re-apply the same selection rule the page uses, after the
  // clicks, and let the state's assertion decide whether it worked.
  if (SCROLL && (SCROLL === 'rows' || SCROLL === 'last' || SCROLL.startsWith('target:'))) {
    const target = SCROLL.startsWith('target:') ? SCROLL.slice(7) : '';
    const expr = `(() => {
      const sel = ${target ? `'[data-ov-${target}]'` : `'[data-ov-card], [data-ov-row]'`};
      const drawn = Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const shown = ${SCROLL === 'last' ? 'drawn[drawn.length - 1]' : 'drawn[0]'};
      if (!shown) return 'no target';
      shown.scrollIntoView({ block: 'center' });
      return 'scrolled to ' + sel;
    })()`;
    const r = await tSend('Runtime.evaluate', { expression: expr, returnByValue: true });
    stamp(`rescroll       ${label} ${r?.result?.value}`);
    await new Promise((r2) => setTimeout(r2, 400));
  }
  // The negative control for the duplicate check: clone a leaf that carries its own text into
  // the body, so the scan must find one duplicate it was not told about. A check that has never
  // been seen to fire is a check nobody should trust.
  if (process.env.HARNESS_DUPLICATE_SELFTEST === '1') {
    const injected = await tSend('Runtime.evaluate', {
      expression: `(() => {
        const leaves = Array.from(document.querySelectorAll('body *')).filter((e) => {
          const b = e.getBoundingClientRect();
          if (!b.width || !b.height) return false;
          const own = Array.prototype.filter.call(e.childNodes, (n) => n.nodeType === 3).map((n) => n.textContent).join(' ').trim();
          return own.length >= 6;
        });
        const t = leaves[0];
        if (!t) return 'no leaf with its own text';
        // A clone dropped straight into body can end up with a zero box (an inline element with
        // display:contents, or one whose styles lived on its parent), and a zero box is filtered
        // out of the scan - so the control has to plant something that is really on screen.
        const w = document.createElement('div');
        w.setAttribute('data-selftest-duplicate', '');
        w.style.cssText = 'position:fixed;top:0;left:0;padding:4px;background:#fff;color:#000;z-index:99999';
        w.textContent = (t.textContent || '').trim();
        document.body.appendChild(w);
        // THE VALUE PLANT, both directions. Two cells that render the same amount with the SAME data-value
        // are the table working (a price list, or a unit price equal to a line total at quantity one) and
        // must not be reported. Two cells that render the same text from DIFFERENT values are two amounts
        // collapsed into one string, which is the defect the check exists for, and must be reported. A
        // clause that only ever silences would be worse than the false positives it replaced.
        const pair = (id, values) => {
          const box = document.createElement('div');
          box.setAttribute('data-selftest-duplicate', '');
          box.style.cssText = 'position:fixed;top:60px;left:0;padding:4px;background:#fff;color:#000;z-index:99999';
          for (const v of values) {
            const cell = document.createElement('span');
            cell.textContent = id;
            cell.setAttribute('data-value', v);
            cell.style.cssText = 'display:inline-block;margin:2px';
            box.appendChild(cell);
          }
          document.body.appendChild(box);
        };
        pair('SELFTEST-SAME-12.50', ['12.50', '12.50']);
        pair('SELFTEST-DIFF-9.99', ['9.99', '9.989']);
        return 'planted ' + t.tagName.toLowerCase() + ': ' + w.textContent.slice(0, 30);
      })()`,
      returnByValue: true,
    });
    stamp(`selftest       ${label} ${injected?.result?.value}`);
  }
  // The font gate: a capture laid out in a font the product does not use is a picture of a
  // different product, and no other check in this harness would notice.
  {
    const fonts = await tSend('Runtime.evaluate', {
      expression: `(() => { const all = Array.from(document.fonts); return { faces: all.length, loaded: all.filter((f) => f.status === 'loaded').length }; })()`,
      returnByValue: true,
    });
    const f = fonts?.result?.value ?? { faces: 0, loaded: 0 };
    // A PAGE WITH NO SELF-HOSTED FACE IS NOT A FALLBACK PAGE ANY MORE. The product's Arabic is the
    // system stack, declared in globals.css and resolved per OS, so a capture page that inlines no
    // font package is exactly the product - and "0 loaded" stopped meaning "the harness failed" the
    // moment the app stopped shipping a face. When the app declares packages the old assertion holds
    // unchanged: declared-but-unloaded is still the defect it was written for.
    if (appFontPackages.length === 0) {
      stamp(
        `fonts          ${label} ${JSON.stringify(f)} (the app declares no font package: the system stack is the product)`,
      );
    } else if (!f.faces || !f.loaded) {
      throw new Error(
        `capture page has ${f.faces} font faces, ${f.loaded} loaded - the layout would be the fallback's, not the product's`,
      );
    } else {
      stamp(`fonts          ${label} ${JSON.stringify(f)}`);
    }
    stamp(`fonts          ${label} ${JSON.stringify(f)}`);
  }
  // A CLICK THAT MATCHED NOTHING IS NOT A STATE. `entry.tsx` sets `data-open-missing` when a
  // `click=` or `type=` selector finds no element, and until now no state read it: the shutter
  // opened on whatever the page happened to be, the frame carried the state's name, and three
  // rounds of seats scored a photograph of the cart as if it were the alternatives sheet. The flag
  // is read here, before any state assertion, so a state that could not be reached fails loudly
  // instead of producing a plausible picture.
  // WAIT FOR THE CLICK BEFORE JUDGING THE PAGE. `entry.tsx` fires a click on a 1600 ms timer and
  // marks the body when the step has run; the assertion used to run first, so a click-driven state
  // was judged on the pre-click page and the click landed after the verdict. Proved: a selector that
  // matches nothing still wrote a frame.
  // THE DIALOG IS A STEP TOO. `dialog=` is driven by the same 1600ms handshake as `click=`, and this
  // wait only knew about the click - so a state that opened a dialog was asserted on the page BEFORE
  // the dialog opened and reported "no panel" for a panel that arrived a second later. The wait now
  // covers both, and a step that reports failure (`|0`) is refused with its own reason rather than
  // photographed.
  const STEP = process.env.HARNESS_CLICK
    ? `click=${process.env.HARNESS_CLICK}`
    : process.env.HARNESS_DIALOG
      ? `dialog=${process.env.HARNESS_DIALOG}`
      : null;
  if (STEP) {
    let done = null;
    for (let attempt = 0; attempt < 60 && !done; attempt += 1) {
      const probe = await tSend('Runtime.evaluate', {
        expression: "document.body.getAttribute('data-open-done')",
        returnByValue: true,
      });
      done = probe?.result?.value ?? null;
      if (!done) await new Promise((r) => setTimeout(r, 150));
    }
    if (!done) {
      throw new Error(
        `the step never ran at ${label}: ${STEP} was never marked done - the page did not finish its own step, so there is nothing to photograph`,
      );
    }
    if (String(done).endsWith('|0')) {
      throw new Error(
        `the step failed at ${label}: ${STEP} reported ${done} - the control it names was missing or refused, so the frame would have been the resting screen wearing the state's name`,
      );
    }
  }
  if (STATE_DEF) {
    const missing = await tSend('Runtime.evaluate', {
      expression: "document.body.getAttribute('data-open-missing')",
      returnByValue: true,
    });
    const missingWhat = missing?.result?.value;
    if (missingWhat) {
      throw new Error(
        `state ${STATE} was never reached at ${label}: the click/type selector that opens it matched nothing (${missingWhat}) - the frame would have been the resting screen wearing the state's name`,
      );
    }
    const checked = await tSend('Runtime.evaluate', {
      expression: STATE_DEF.assert,
      returnByValue: true,
      awaitPromise: true,
    });
    const verdict = checked?.result?.value;
    // A THROW AND A FALSE ARE DIFFERENT VERDICTS, AND ONLY ONE OF THEM IS ABOUT THE SCREEN. When a
    // state's assertion throws, CDP answers with `exceptionDetails` and no value, so the verdict was
    // `undefined` and the run said "failed its own assertion: undefined" - which reads as a screen that
    // failed silently. It happened on 2026-12-19: an assertion declared a local `const window`, so
    // `window.location.href` was a property of a string and the whole assertion threw. A lane spent
    // time on the screen. The exception is already in hand here - the probe path at this file's pack
    // writer prints `exceptionDetails.text` for exactly this reason - so it is carried, not discarded.
    if (checked?.exceptionDetails) {
      const detail = checked.exceptionDetails;
      const first = String(detail.exception?.description ?? detail.text ?? 'no message').split(
        '\n',
      )[0];
      if (process.env.HARNESS_NO_ASSERT === '1') {
        stamp(`state ${STATE} ASSERTION THREW (recorded, not enforced) ${label} ${first}`);
      } else {
        throw new Error(
          `state ${STATE} ASSERTION THREW at ${label}: ${first} - a throw is the assertion's own bug, not the screen's; nothing was written`,
        );
      }
    } else if (!verdict || verdict.ok !== true) {
      // PROBE FIRST, JUDGE SECOND. An audit of what the screen shows has to run over
      // the states that fail, and the states that fail are the ones this throw would
      // stop: the assertion gates the capture, so a broken state is never measured by
      // anything except its own assertion. HARNESS_NO_ASSERT=1 records the verdict and
      // carries on, and the run says loudly that it did - a pass that skipped the
      // judgement is not a pass, and nothing here should read as one.
      if (process.env.HARNESS_NO_ASSERT === '1') {
        stamp(
          `state ${STATE} ASSERTION FAILED (recorded, not enforced) ${label} ${JSON.stringify(verdict)}`,
        );
      } else {
        throw new Error(
          `state ${STATE} ASSERTION RETURNED NOT-OK at ${label}: ${JSON.stringify(verdict)} - the screen did not satisfy it; nothing was written`,
        );
      }
    }
    ASSERTED = verdict;
    stamp(`state ${STATE}      ${label} ${JSON.stringify(verdict)}`);
  }
  // THE SALE TOTAL IS ON THE PAGE ONCE. This check used to compare the bar against
  // [data-pos-narrow-total-amount], a second running total in the basket header that commit d1ac62f
  // removed on instruction. The harness kept asking for it, so every POS capture below 640 threw on
  // a missing element and no 390 frame could be written from any tree carrying that commit; at 1440
  // it passed only because the wide branch asked for the element to be absent, which a missing
  // element satisfies. The intent survives the element: the amount the bar shows must exist, and
  // nothing else on the page may show it a second time. Two copies are two things a person can see
  // at once; an ancestor or a descendant of the bar is the same thing, not a second one, which is
  // why the containment rule is here rather than a bare text comparison that would fire on every
  // wrapper. HARNESS_TOTALS_PLANT=1 plants a visible second copy before this runs, so the check can
  // be seen to refuse: a guard that has never refused anything is a comment that runs.
  if (PAGE === 'pos' && process.env.HARNESS_SKIP_TOTALS) {
    // A LABELLED SKIP IS NOT A QUIET ONE. The totals check compares text equality and
    // fires on a one-line sale, where the line's own total and the sale total are the
    // same string - a gate defect owned by the guards lane. When a frame is evidence
    // for a DIFFERENT claim, the check can be skipped with its reason, and the reason
    // is written next to the frames so the evidence carries its own caveat rather than
    // relying on a sentence in a message.
    const why = String(process.env.HARNESS_SKIP_TOTALS);
    stamp(`totals check SKIPPED (${why}) ${label}`);
    try {
      appendFileSync(
        `${RUN_DIR}/skipped.json`,
        JSON.stringify({ check: 'sale total appears once', label, reason: why }) + '\n',
      );
    } catch {
      // The stamp above already said it; failing the run over the note would make the
      // note more important than the frame.
    }
  } else if (PAGE === 'pos') {
    if (process.env.HARNESS_TOTALS_PLANT === '1') {
      const planted = await tSend('Runtime.evaluate', {
        expression: `(() => {
          const bar = document.querySelector('[data-pos-bar-total-amount]');
          if (!bar) return 'no bar';
          const d = document.createElement('div');
          // THE PLANT MUST CARRY THE IDENTITY, not just the text. A second element with the same words is a
          // line total on a one-line sale - legitimate - and the identity rule correctly ignores it. What the
          // plant has to simulate is the SAME fact reachable twice, which is the same hook twice.
          d.setAttribute('data-pos-bar-total-amount', '');
          d.setAttribute('data-planted-total', '');
          d.textContent = bar.textContent.trim();
          d.style.cssText = 'position:fixed;top:40%;left:10%;padding:4px;background:#fff;color:#000;z-index:99999';
          document.body.appendChild(d);
          return 'planted ' + d.textContent;
        })()`,
        returnByValue: true,
      });
      stamp(`totals plant   ${label} ${planted?.result?.value}`);
    }
    const totals = await tSend('Runtime.evaluate', {
      expression: `(() => {
        const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
        // IDENTITY, NOT EQUALITY. Two elements sharing a value is not two copies of a fact: on a one-line sale
        // the line's total and the bar's total are the same string by arithmetic, and a check built on text
        // equality fires on the most ordinary sale there is. A duplicate is the same fact REACHABLE TWICE, and
        // the only thing that can tell you that is identity - so the bar's own hook is counted, and exactly one
        // element may carry it. The text count is still measured and reported as information, never as the verdict.
        const bars = Array.from(document.querySelectorAll('[data-pos-bar-total-amount]')).filter(visible);
        const barText = bars.length ? bars[0].textContent.trim() : null;
        if (!bars.length || !barText) return JSON.stringify({ ok: false, why: 'the bar carries no total', barText });
        const textCopies = Array.from(document.querySelectorAll('body *')).filter(
          (el) => el !== bars[0] && !el.contains(bars[0]) && !bars[0].contains(el) && visible(el) && (el.textContent || '').trim() === barText,
        );
        return JSON.stringify({
          ok: bars.length === 1,
          barText,
          identityCopies: bars.length,
          textCopies: textCopies.length,
          sample: bars.slice(0, 3).map((el) => el.tagName.toLowerCase() + ':' + String(el.className).slice(0, 40)),
        });
      })()`,
      returnByValue: true,
    });
    const verdict = JSON.parse(totals?.result?.value ?? '{"ok":false,"error":"no value"}');
    if (verdict.ok !== true) {
      throw new Error(
        `the sale total's own hook is on the page more than once at ${label}: ${JSON.stringify(verdict)} - two elements carrying one fact is a duplicate, and nothing was written`,
      );
    }
    stamp(`totals         ${label} ${JSON.stringify(verdict)}`);
  }
  // A hidden node is not automatically absent from the accessibility tree, and a
  // second node announcing the same amount is its own finding. This counts the
  // tree's own nodes carrying the amount rather than the DOM's.
  if (process.env.HARNESS_AX) {
    await tSend('Accessibility.enable');
    const tree = await tSend('Accessibility.getFullAXTree');
    const amount = process.env.HARNESS_AX;
    const hits = (tree?.nodes ?? []).filter(
      (n) => n.name && typeof n.name.value === 'string' && n.name.value.includes(amount),
    );
    stamp(
      `ax             ${label} ${JSON.stringify({
        amount,
        nodes: hits.length,
        buttons: (tree?.nodes ?? [])
          .filter((n) => n.role?.value === 'button' && n.ignored !== true)
          .map((n) => n.name?.value ?? ''),
        announcing: hits
          .filter((n) => n.ignored !== true)
          .map((n) => ({ role: n.role?.value, name: n.name.value })),
      })}`,
    );
  }
  if (PROBE) {
    const probed = await tSend('Runtime.evaluate', {
      expression: PROBE,
      returnByValue: true,
      awaitPromise: true,
    });
    const value =
      probed?.result?.value ??
      probed?.exceptionDetails?.exception?.description ??
      probed?.exceptionDetails?.text ??
      probed;
    stamp(`probe          ${label} ${typeof value === 'string' ? value : JSON.stringify(value)}`);
  }
  // THE COMPOSITION GATE, ON EVERY FRAME THIS HARNESS SHOOTS.
  //
  // A tab's label is built from three spans so the middle can be cut without losing the family name, and
  // that composition is where a name can come out wrong while every part fits its own box: the Latin
  // name «Ahmed Mohamed» printed «MohamedAhmed» in an RTL row for three rounds, and no per-part fit check
  // could see it. This compares the JOINED label against the record's own display name, exactly, on every
  // capture - not on a hand-picked list of pages, because the Arabic fixtures hid it.
  {
    const composed = await tSend('Runtime.evaluate', {
      expression:
        "(() => { const bad = []; let named = 0;" +
        " document.querySelectorAll('[data-tab-chip]').forEach((chip) => {" +
        " const name = chip.getAttribute('data-tab-name'); const label = chip.querySelector('[data-tab-label]');" +
        " if (!name || !label) return;" +
        " named += 1;" +
        " const shown = (label.textContent || '').replace(/\\u00a0/g, ' ').replace(/\\s+/g, ' ').trim();" +
        " const want = name.replace(/\\s+/g, ' ').trim();" +
        " if (shown !== want) bad.push({ want, shown }); }); return JSON.stringify({ bad, named }); })()",
      returnByValue: true,
    });
    const raw = composed?.result?.value;
    const judged = typeof raw === 'string' ? JSON.parse(raw) : { bad: [], named: 0 };
    const bad = judged.bad ?? [];
    const named = judged.named ?? 0;
    composeFrames += 1;
    composeNamedChips += named;
    if (named > 0) composeNamedFrames += 1;
    if (bad.length > 0) {
      throw new Error(
        `tab label does not compose the record's name: ${JSON.stringify(bad).slice(0, 400)}`,
      );
    }
    stamp(`compose        ${label} ${bad.length} mismatched, ${named} chip(s) carrying a record name`);
  }
  // A wheel gesture has to be trusted to scroll, so it goes through CDP rather
  // than a dispatched event in the page. Two gestures: one with the cart list at
  // its top, where the card should absorb it, and one with the card at its end,
  // where scroll chaining is the only way the page can still move.
  if (process.env.HARNESS_GESTURE) {
    const read = async (expr) => {
      const r = await tSend('Runtime.evaluate', {
        expression: expr,
        returnByValue: true,
        awaitPromise: true,
      });
      return r?.result?.value;
    };
    const geom = `(() => {
      const rows = [...document.querySelectorAll('tbody tr')];
      const card = [...document.querySelectorAll('div')].find((d) => d.scrollHeight > d.clientHeight + 1 && rows[0] && d.contains(rows[0]));
      const main = document.querySelector('main');
      return { card, main };
    })()`;
    const prep = JSON.parse(
      await read(`(() => {
      const { card, main } = ${geom};
      card.scrollTop = 0;
      const r = card.getBoundingClientRect();
      return JSON.stringify({ x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2), cardScrollTop: Math.round(card.scrollTop), cardTravel: card.scrollHeight - card.clientHeight, pageScrollTop: Math.round(document.scrollingElement.scrollTop), mainScrollTop: Math.round(main.scrollTop) });
    })()`),
    );
    await tSend('Input.dispatchMouseEvent', {
      type: 'mouseWheel',
      x: prep.x,
      y: prep.y,
      deltaX: 0,
      deltaY: 240,
      pointerType: 'mouse',
    });
    await new Promise((r) => setTimeout(r, 350));
    const mid = JSON.parse(
      await read(`(() => {
      const { card, main } = ${geom};
      return JSON.stringify({ cardScrollTop: Math.round(card.scrollTop), pageScrollTop: Math.round(document.scrollingElement.scrollTop), mainScrollTop: Math.round(main.scrollTop) });
    })()`),
    );
    const endPrep = JSON.parse(
      await read(`(() => {
      const { card, main } = ${geom};
      card.scrollTop = card.scrollHeight;
      return JSON.stringify({ cardScrollTop: Math.round(card.scrollTop), cardTravel: card.scrollHeight - card.clientHeight, pageScrollTop: Math.round(document.scrollingElement.scrollTop), mainScrollTop: Math.round(main.scrollTop) });
    })()`),
    );
    await new Promise((r) => setTimeout(r, 150));
    await tSend('Input.dispatchMouseEvent', {
      type: 'mouseWheel',
      x: prep.x,
      y: prep.y,
      deltaX: 0,
      deltaY: 240,
      pointerType: 'mouse',
    });
    await new Promise((r) => setTimeout(r, 350));
    const end = JSON.parse(
      await read(`(() => {
      const { card, main } = ${geom};
      return JSON.stringify({ cardScrollTop: Math.round(card.scrollTop), pageScrollTop: Math.round(document.scrollingElement.scrollTop), mainScrollTop: Math.round(main.scrollTop) });
    })()`),
    );
    stamp(
      `gesture        ${label} ${JSON.stringify({
        gestureOnCard: {
          from: prep,
          to: mid,
          cardMoved: mid.cardScrollTop !== prep.cardScrollTop,
          pageMoved: mid.mainScrollTop !== prep.mainScrollTop,
        },
        gestureAtCardEnd: {
          from: endPrep,
          to: end,
          cardMoved: end.cardScrollTop !== endPrep.cardScrollTop,
          pageMoved: end.mainScrollTop !== endPrep.mainScrollTop,
        },
      })}`,
    );
  }
  // The frame is taken BEFORE the pack block, because the pack block kills the
  // browser it just measured, and a capture on a dead socket does not fail: it never
  // settles. With HARNESS_PACK set, the old order wrote a pack, killed chrome, then
  // hung on the shutter and exited 13 with no frame - measured on the unmodified tree
  // as well as this one.
  //
  // The capture is also not allowed to move the page it is capturing. capture.mjs grows
  // the viewport to the document height and takes a plain viewport frame, because asking
  // Chrome to capture beyond the viewport re-lays the page out: when the document is
  // taller than the viewport the scrollbar disappears, the content gains its 15px, and
  // the frame is a picture of a layout the clip was not computed from. Measured on the
  // catalogue at 1440 with a tall document: header right 1425 to 1440, h1 1165 to 1173,
  // first element 45 to 52. harness/check-capture-mode.mjs holds that invariant and
  // fails when any mode starts moving the page again.
  // A frame taken without input can only ever show the resting state. Hover, a pressed
  // control and a focus ring drawn by the keyboard do not exist in it, and a shot that
  // happens to look right is not a pass for a state the page never entered. Until now
  // this harness declared those three unreachable and nothing scored them, which is
  // honest but leaves three states of every control unmeasured.
  //
  // CDP's CSS.forcePseudoState forces the state on a node for the next paint, so the
  // frame is the page's own styling under that state rather than an imitation of it.
  // HARNESS_FORCE_PSEUDO='<selector>|<state>[,<state>]' - e.g. 'button[data-copy]|hover'.
  //
  // The forced state is asserted before the shutter rather than assumed: the stamp
  // records whether the node matches the pseudo-class and the computed-style delta
  // against rest. A state that changes nothing is recorded as a state that changes
  // nothing, so a reviewer reads a flat frame as the finding it is instead of as
  // "the hover style looks fine".
  if (process.env.HARNESS_FORCE_PSEUDO) {
    const [rawSelector, rawStates] = process.env.HARNESS_FORCE_PSEUDO.split('|');
    const selector = (rawSelector ?? '').trim();
    const forced = (rawStates ?? '')
      .split(',')
      .map((s) => s.trim().replace(/^:/, ''))
      .filter(Boolean);
    if (!selector || forced.length === 0) {
      throw new Error(
        `HARNESS_FORCE_PSEUDO=${process.env.HARNESS_FORCE_PSEUDO} is not '<selector>|<state>[,<state>]' at ${label}`,
      );
    }
    const readStyle = `(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return JSON.stringify({ found: false });
      const cs = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return JSON.stringify({
        found: true,
        matches: Object.fromEntries(${JSON.stringify(forced)}.map((p) => [p, el.matches(':' + p)])),
        style: {
          bg: cs.backgroundColor, color: cs.color, border: cs.borderColor, shadow: cs.boxShadow,
          outline: cs.outlineStyle + ' ' + cs.outlineWidth + ' ' + cs.outlineColor,
          cursor: cs.cursor, transform: cs.transform, opacity: cs.opacity, filter: cs.filter,
        },
        box: { w: Math.round(r.width), h: Math.round(r.height) },
      });
    })()`;
    // A forced state only exists if the page can enter it. Tailwind's hover utilities live inside
    // @media (hover: hover), so in a browser that reports no hover the rule is switched off and
    // forcing :hover changes nothing - a resting frame under a state label. Refuse, the way the
    // stale-bundle guard refuses, so the next person cannot re-discover this by accident and
    // conclude the hover state is broken.
    if (forced.some((f) => f === 'hover' || f === 'any-hover')) {
      const capable = await tSend('Runtime.evaluate', {
        expression:
          "JSON.stringify({hover: matchMedia('(hover: hover)').matches, pointer: matchMedia('(pointer: fine)').matches})",
        returnByValue: true,
      });
      const cap = JSON.parse(capable?.result?.value ?? '{}');
      if (cap.hover !== true) {
        throw new Error(
          `refusing a hover frame at ${label}: this browser reports (hover: none) (${JSON.stringify(cap)}), so no hover style ` +
            'exists in the page and the frame would be a resting frame labelled hover. Pass HARNESS_HOVER_MEDIA=1 to launch a ' +
            'hover-capable browser, or do not ask for hover',
        );
      }
    }
    const before = await tSend('Runtime.evaluate', { expression: readStyle, returnByValue: true });
    const beforeValue = JSON.parse(before?.result?.value ?? '{"found":false}');
    if (beforeValue.found !== true) {
      throw new Error(
        `HARNESS_FORCE_PSEUDO selector matched nothing at ${label}: ${selector} - no frame was written`,
      );
    }
    await tSend('DOM.enable');
    await tSend('CSS.enable');
    const doc = await tSend('DOM.getDocument', { depth: -1 });
    const node = await tSend('DOM.querySelector', { nodeId: doc?.root?.nodeId, selector });
    if (!node?.nodeId) {
      throw new Error(
        `CSS.forcePseudoState needs a node id and the DOM gave none for ${selector} at ${label}`,
      );
    }
    await tSend('CSS.forcePseudoState', { nodeId: node.nodeId, forcedPseudoClasses: forced });
    await new Promise((r) => setTimeout(r, 250));
    const after = await tSend('Runtime.evaluate', { expression: readStyle, returnByValue: true });
    const afterValue = JSON.parse(after?.result?.value ?? '{"found":false}');
    const changed = Object.keys(afterValue.style ?? {}).filter(
      (k) => afterValue.style[k] !== beforeValue.style?.[k],
    );
    const matched = Object.values(afterValue.matches ?? {}).filter(Boolean).length;
    stamp(
      `forced state   ${label} ${JSON.stringify({
        selector,
        forced,
        matchedPseudoClasses: matched,
        styleChanged: changed,
        restStyle: beforeValue.style,
        forcedStyle: afterValue.style,
      })}`,
    );
    if (matched === 0 && changed.length === 0) {
      throw new Error(
        `forcing ${forced.join(',')} on ${selector} at ${label} changed neither the match nor the computed style: ` +
          'the browser refused the state, so this frame would be a resting frame labelled with a state it never entered',
      );
    }
    if (changed.length > 0) {
      writeFileSync(
        `${png.replace(/\.png$/, '')}.forced.json`,
        JSON.stringify(
          {
            selector,
            forced,
            changed: Object.fromEntries(
              changed.map((k) => [k, { before: beforeValue.style[k], after: afterValue.style[k] }]),
            ),
            restStyle: beforeValue.style,
            forcedStyle: afterValue.style,
          },
          null,
          1,
        ),
      );
    }
    if (changed.length === 0) {
      stamp(
        `forced state   ${label} NOTE: ${forced.join(',')} on ${selector} changes no computed style - the frame is evidence that the state has no visible styling, not that it was not taken`,
      );
    }
  }
  // WHAT PAINTED THIS FRAME. A capture that does not say which font it was rendered in cannot
  // be compared to a capture rendered with another, and a glyph defect is invisible in a PNG
  // that does not name its typeface. Read from the page itself, from the elements that actually
  // carry Arabic text, and written into the PNG's own tEXt chunks so it travels with the file.
  let captureFont = 'unknown';
  try {
    const fontRes = await tSend('Runtime.evaluate', {
      expression: `(() => {
        const counts = new Map();
        const els = [document.body, ...document.querySelectorAll('p, td, th, h1, h2, label, button, span')];
        for (const el of els.slice(0, 400)) {
          if (!el || !el.textContent || !/[\u0600-\u06FF]/.test(el.textContent)) continue;
          const f = getComputedStyle(el).fontFamily;
          counts.set(f, (counts.get(f) ?? 0) + 1);
        }
        const best = [...counts.entries()].sort((a, b) => b[1] - a[1])[0];
        return best ? best[0] : getComputedStyle(document.body).fontFamily;
      })()`,
      returnByValue: true,
    });
    const v = fontRes?.result?.value;
    if (typeof v === 'string' && v.trim()) captureFont = v.trim();
  } catch {
    // A frame with an unknown font is still a frame; it just says so.
  }

  // A FRAME THAT IS NOT THE PAGE THAT WAS ASKED FOR IS NOT A CAPTURE. The access token
  // expires in about twenty minutes, and a shoot that crosses the boundary is redirected to
  // /login - which photographs a login form that looks exactly like a screen somebody meant
  // to shoot, in the same viewport, with the same filename. So the page is checked before
  // the shutter, not after the set is assembled: the route must be the one asked for, and a
  // password field anywhere means the frame is a login and never gets written.
  // A FRAME THAT IS NOT THE PAGE THAT WAS ASKED FOR IS NOT A CAPTURE. The token expires in
  // about twenty minutes, and a shoot that crosses the boundary renders the login screen -
  // in the same viewport, under the same filename, looking exactly like the page somebody
  // meant to shoot. This harness serves a static page.html, so the URL cannot tell us: the
  // page's own paint has to. Three signals, any one of which refuses the frame: a password
  // field, a body that rendered nothing at all, or the login screen's own heading.
  const whereRes = await tSend('Runtime.evaluate', {
    expression:
      '({ password: !!document.querySelector("[type=password]"), text: (document.body.innerText || "").slice(0, 400), title: document.title })',
    returnByValue: true,
    awaitPromise: true,
  });
  const whereRaw = whereRes?.result?.value;
  const where =
    whereRaw && typeof whereRaw === 'object'
      ? {
          password: !!whereRaw.password,
          text: String(whereRaw.text ?? ''),
          title: String(whereRaw.title ?? ''),
        }
      : { password: false, text: '', title: '' };
  const looksLikeLogin =
    /تسجيل الدخول|Sign in|log in/i.test(where.text) && !/الرئيسية|لوحة|المخزون/.test(where.text);
  // A PASSWORD FIELD IS A STATE'S OWN DECISION, NOT A REDIRECT - WHEN THE STATE SAYS SO. This guard
  // exists because a session that expired mid-run lands on the login screen and the frame would be
  // a photograph of a login page filed as a POS state. The manager-approval dialog legitimately
  // carries a credential field, so a state may declare it with a reason, the same way a state
  // declares a duplicate it means to draw. An undeclared password field is still a refusal.
  const PASSWORD_DECLARED = String(STATE_DEF?.passwordField ?? '').trim();
  const passwordUndeclared = where.password && !PASSWORD_DECLARED;
  if (passwordUndeclared || looksLikeLogin || where.text.trim() === '') {
    throw new Error(
      `refusing to write ${label}: ` +
        (passwordUndeclared
          ? 'the page carries an undeclared password field'
          : looksLikeLogin
            ? 'the page reads as the login screen'
            : 'the page rendered no text at all') +
        ` (title "${where.title}"). A redirected or crashed frame is not a capture.`,
    );
  }

  const fullPage =
    process.env.HARNESS_FULLPAGE === '1' ||
    (process.env.HARNESS_FULLPAGE ?? '').split(',').includes(label.split('/')[0]);
  const captureRecord = await captureFrame({
    send: tSend,
    width,
    height,
    fullPage,
    write: (bytes) =>
      writeFileSync(
        png,
        pngWithText(bytes, {
          Font: captureFont,
          Page: PAGE,
          Viewport: label,
          Tab: process.env.HARNESS_TAB ?? '',
          State: process.env.HARNESS_STATE ?? '',
          Query: process.env.HARNESS_QUERY ?? '',
          // A FIELD CALLED Tree MUST HOLD A TREE. It fell back to COMMIT, so packs carried Tree=d2be08fbe505 - the
          // first twelve characters of a commit - beside SourceTree=6f82fa77..., a different value with a different
          // name. Two seats read it and one asked for the tree. When there is no tree label the field is empty and
          // says so rather than holding something that is not a tree.
          Tree: TREE_LABEL || BUNDLE_PROVENANCE.sourceTree || '',
          TreeIsCommit: !TREE_LABEL && !BUNDLE_PROVENANCE.sourceTree,
          BaseTree: process.env.HARNESS_BASE_TREE ?? '',
          Commit: COMMIT,
          SourceCommit: BUNDLE_PROVENANCE.sourceCommit ?? '',
          SourceTree: BUNDLE_PROVENANCE.sourceTree ?? '',
          SourceFingerprint: BUNDLE_PROVENANCE.sourceFingerprint,
          Build: BUNDLE_PROVENANCE.buildId,
          RebuiltFromNamedTree: REBUILT_FROM_NAMED_TREE,
          Dirty: DIRTY === '+dirty',
          ...(STATE_DEF && STATE_DEF.note ? { Note: STATE_DEF.note } : {}),
          CapturedAt: new Date().toISOString(),
        }),
      ),
  });
  stamp(
    `shot written   ${label} (${describeCapture(captureRecord)}) ${TREE_LABEL || COMMIT}${DIRTY}`,
  );
  // A SCROLL IS RECORDED, NOT REFUSED. The guard's question is whether the layout moved, and the
  // document's own size answers it; a scroll during the shutter is the screen doing what the state
  // asked for, and it is stamped into the pack so a reader knows the frame's offset changed.
  const shutterScroll = captureRecord.scroll?.dy ?? 0;
  if (shutterScroll !== 0) {
    stamp(
      `scrolled        ${label} by ${shutterScroll}px during the shutter; document height ${captureRecord.scroll?.heightBefore}->${captureRecord.scroll?.heightAfter} (unchanged is a scroll, changed is a reflow)`,
    );
  }
  if (captureRecord.moved.length > 0) {
    throw new Error(
      `the capture moved the page at ${label}: ${JSON.stringify(captureRecord.moved.slice(0, 4))} - a frame that reflows is a picture of a layout that no longer exists`,
    );
  }
  // The pack is read in this same tab, after the same settle beat, at the same
  // viewport as the frame above - one render, one commit, one width. It is
  // written next to the capture so a reviewer never has to trust that the numbers
  // and the pixels came from the same page.
  if (PACK_DIR) {
    // A DECLARED EXCEPTION HAS TO TRAVEL WITH THE MEASUREMENT IT EXCUSES. A state may declare
    // `exceptions: [{ selector, reason }]` - a control the lane looked at and accepted - and the pack copies
    // the reason onto the matching control, so a reader can tell an accepted control from one nobody looked
    // at. An exception that matches no control is reported as unmatched: a declaration with nothing to apply
    // to is the same defect as a population sentence nobody prints.
    const stateExceptions = Array.isArray(STATE_DEF?.exceptions) ? STATE_DEF.exceptions : [];
    // THE SIDECAR CONTRACT'S THREE MISSING FIELDS COME FROM HERE, NOT FROM THE PAGE. `tree` is the
    // source tree this bundle was compiled from and the arm's `name` is the width's own label; neither is
    // visible in the DOM, and a sidecar without them is a finding under pack-schema.mjs rather than a zero.
    const packExpression =
      `window.__harnessExceptions = ${JSON.stringify(stateExceptions)};\n` +
      `window.__harnessTree = ${JSON.stringify(SOURCE_TREE)};\n` +
      `window.__harnessArm = ${JSON.stringify(CURRENT_ARM)};\n${PACK_EXPR}`;
    const dumped = await tSend('Runtime.evaluate', {
      expression: packExpression,
      returnByValue: true,
    });

    // HARNESS_TABWALK=N walks the real tab order: N Tab key events through CDP's
    // Input domain, reading document.activeElement after each. A synthetic
    // KeyboardEvent does not move focus, and sorting rects cannot tell a fixed
    // element from an in-flow one, so neither is evidence about tab order. This is.
    if (process.env.HARNESS_TABWALK) {
      // A walk that stops short of the page cannot support a claim about the page's tab
      // order. HARNESS_TABWALK=all walks every focusable element, and the count assertion
      // below then requires the walk to equal the live count rather than merely fit inside
      // it, so a short walk fails loudly instead of passing quietly.
      const presses =
        process.env.HARNESS_TABWALK === 'all' ? -1 : Number(process.env.HARNESS_TABWALK);
      const walk = [];
      // Reset to the top of the document, not merely blur: after a blur the browser
      // resumes the tab order from where focus was, which silently skipped the header
      // in the first version of this walk.
      await tSend('Runtime.evaluate', {
        expression:
          "document.body.setAttribute('tabindex','-1'); document.body.focus(); document.body.getBoundingClientRect();",
        returnByValue: true,
      });
      const focusableCount = await tSend('Runtime.evaluate', {
        expression: `Array.from(document.querySelectorAll("input, button, select, textarea, a[href], [tabindex]:not([tabindex='-1'])"))
          .filter((el) => el.offsetParent !== null || getComputedStyle(el).position === 'fixed')
          // Focusable is not tabbable: a disabled control can be focused by script and is
          // skipped by Tab, and the walk counts what Tab reaches. The disabled pay button
          // was the difference between 47 and 46 stops.
          .filter((el) => !el.disabled && !el.closest('[inert]') && el.getAttribute('aria-hidden') !== 'true').length`,
        returnByValue: true,
      });
      const live = Number(focusableCount?.result?.value ?? 0);
      const pressCount = presses === -1 ? live : presses;
      if (pressCount > live) {
        throw new Error(
          `tab walk asked for ${pressCount} presses but the page has ${live} focusable elements; ` +
            'the walk would run past the end of the document and report the browser chrome as page elements',
        );
      }
      for (let i = 0; i < pressCount; i += 1) {
        for (const type of ['rawKeyDown', 'keyUp']) {
          await tSend('Input.dispatchKeyEvent', {
            type,
            key: 'Tab',
            code: 'Tab',
            windowsVirtualKeyCode: 9,
            nativeVirtualKeyCode: 9,
          });
        }
        const step = await tSend('Runtime.evaluate', {
          expression: `(() => {
            const el = document.activeElement;
            if (!el || el === document.body) return null;
            const r = el.getBoundingClientRect();
            return {
              label: (el.getAttribute('aria-label') || el.textContent || el.getAttribute('placeholder') || el.tagName).trim().slice(0, 24),
              tag: el.tagName.toLowerCase(),
              row: (() => { const tr = el.closest('tbody tr'); if (!tr) return null; const body = tr.closest('tbody'); return body ? Array.from(body.querySelectorAll('tr')).indexOf(tr) + 1 : null; })(),
              col: (() => { const td = el.closest('td'); if (!td) return null; return Array.from(td.parentElement.children).indexOf(td) + 1; })(),
              top: Math.round(r.top),
              right: Math.round(r.right),
            };
          })()`,
          returnByValue: true,
        });
        const value = step?.result?.value ?? null;
        if (!value) {
          throw new Error(
            `tab walk lost the document at press ${i + 1} of ${pressCount}; nothing was written`,
          );
        }
        walk.push(value);
      }
      // The count is asserted, not reported: a walk file that is quietly one stop
      // short looks complete and is not, which is exactly what happened to the first
      // version of this artefact.
      if (walk.length !== pressCount) {
        throw new Error(
          `tab walk recorded ${walk.length} of ${pressCount} presses; nothing was written`,
        );
      }
      // A full-length walk can still be shifted by one: the first version of this
      // artefact recorded 40 stops that started at the second focusable element,
      // because a blur left focus mid-document. Length alone does not catch that,
      // so the first stop is checked against the first focusable element in DOM
      // order. Positive tabindex reorders the real walk, so the check is only made
      // when the page has none, and says so when it is skipped.
      const positiveTabindex = await tSend('Runtime.evaluate', {
        expression:
          "document.querySelectorAll('[tabindex]').length && Array.from(document.querySelectorAll('[tabindex]')).filter((el) => Number(el.getAttribute('tabindex')) > 0).length",
        returnByValue: true,
      });
      const reordered = Number(positiveTabindex?.result?.value ?? 0);
      let firstCheck = 'first stop not checked (page has positive tabindex elements)';
      if (!reordered) {
        const expectedFirst = await tSend('Runtime.evaluate', {
          expression: `(() => {
            const el = Array.from(document.querySelectorAll("input, button, select, textarea, a[href], [tabindex]:not([tabindex='-1'])"))
              .filter((e) => e.offsetParent !== null || getComputedStyle(e).position === 'fixed')[0];
            if (!el) return null;
            return (el.getAttribute('aria-label') || el.textContent || el.getAttribute('placeholder') || el.tagName).trim().slice(0, 24);
          })()`,
          returnByValue: true,
        });
        const first = expectedFirst?.result?.value ?? null;
        if (first && walk[0].label !== first) {
          throw new Error(
            `tab walk starts at "${walk[0].label}" but the first focusable element is "${first}"; ` +
              'the walk is shifted and nothing was written',
          );
        }
        firstCheck = `first stop is the first focusable element in DOM order ("${first}")`;
      }
      const lines = [
        `tab order, ${label}, ${pressCount} presses`,
        `commit ${COMMIT}${DIRTY ? ' (DIRTY)' : ''} at ${STAMP}`,
        'walked with real CDP Input.dispatchKeyEvent Tab events, document.activeElement read after each press',
        `tabbable elements on the page: ${live}`,
        firstCheck,
        '',
        '  #    element                        tag      row  col  top   right',
        ...walk.map(
          (step, i) =>
            `  ${String(i + 1).padEnd(4)} ${String(step.label).slice(0, 28).padEnd(30)} ${step.tag.padEnd(8)} ${String(step.row ?? '-').padEnd(4)} ${String(step.col ?? '-').padEnd(4)} ${String(step.top).padEnd(5)} ${step.right}`,
        ),
      ];
      const target = process.env.HARNESS_TABWALK_FILE;
      if (target) {
        writeFileSync(target, lines.join('\n') + '\n');
        stamp(`tabwalk        ${target} (${walk.length} stops, ${live} tabbable)`);
      } else {
        stamp(`tabwalk ${JSON.stringify(walk)}`);
      }
    }
    const value = dumped?.result?.value;
    if (!value)
      throw new Error(
        // AN ERROR THAT SAYS "Uncaught" SAYS NOTHING. The exception's own description carries the message
        // and the line; the details' `text` is the word "Uncaught" and a pack that fails with it tells the
        // reader only that something happened.
        `measurement pack failed at ${label}: ${
          dumped?.exceptionDetails?.exception?.description ??
          dumped?.exceptionDetails?.text ??
          'no value'
        }`,
      );
    const pageRead = await tSend('Runtime.evaluate', {
      expression: `JSON.stringify({ rendered: document.documentElement.dataset.harnessPage ?? null, missing: document.documentElement.dataset.harnessPageMissing ?? null })`,
      returnByValue: true,
    });
    const pageState = JSON.parse(pageRead?.result?.value ?? '{}');
    if (pageState.missing) {
      // A DEFAULT IS THE WRONG ANSWER TO "I DO NOT HAVE THAT PAGE". The fallback to home is how a page named in
      // CONTRACT.md with no entry.tsx key produced forty frames of the wrong screen, and how four target-size rows
      // reported the home page under four names. A capture that cannot render the page it was asked for fails here.
      throw new Error(
        `the harness has no page called "${pageState.missing}" - it rendered a fallback, so this frame is not the screen it names`,
      );
    }
    if (pageState.rendered && pageState.rendered !== PAGE) {
      throw new Error(
        `asked for page "${PAGE}", the harness rendered "${pageState.rendered}" - a frame that cannot say which page it is cannot be checked against the page it claims`,
      );
    }
    const packPath = `${PACK_DIR}/${png
      .split('/')
      .pop()
      .replace(/\.png$/, '')}.pack.json`;
    const parsed = JSON.parse(value);
    const bodyRead = await tSend('Runtime.evaluate', {
      expression: `({ text: (document.body.innerText || '').trim(), length: (document.body.innerText || '').trim().length })`,
      returnByValue: true,
    });
    const actualBody = bodyRead?.result?.value;
    const textContract = validatePackText(parsed, actualBody?.text);
    if (!textContract.ok) {
      throw new Error(
        `measurement pack text contract failed at ${label}: ${textContract.issues.join('; ')} - nothing was written`,
      );
    }
    stamp(
      `pack text      ${label} body=${actualBody.length} chars (full), preview truncations marked`,
    );
    parsed.stamp = STAMP;
    parsed.commit = COMMIT;
    parsed.dirty = Boolean(DIRTY);
    parsed.capture = png;
    // Which mode produced the frame, as a field rather than prose: whoever reads a round
    // log has to be able to tell without asking, and has to be able to see whether the
    // shutter moved the page to produce it.
    // Provenance, in the pack rather than in the pixels: which tree, which commit, whether it was
    // dirty, which build mode, and the exact stamp string the corner used to carry.
    parsed.provenance = {
      // THE TREE SLOT HOLDS A TREE, OR IT IS EMPTY AND SAYS SO. It fell back to COMMIT, so a sidecar
      // carried a commit under a tree's name while SourceTree carried the bundle's own tree - two values,
      // one name, and a tree forwarded to four seats that matched neither. The PNG chunk was fixed to this
      // shape and the sidecar was not, so a pack could carry Tree="" in the pixels and a commit in the JSON
      // beside it. Same rule in both places now, with the same flag, because a reader who checks one will
      // not think to check the other.
      tree: TREE_LABEL || BUNDLE_PROVENANCE.sourceTree || '',
      treeIsCommit: !TREE_LABEL && !BUNDLE_PROVENANCE.sourceTree,
      // COMMIT MEANS THE COMMIT THIS BUILD WAS MADE FROM, NOT THE HEAD WHEN THE SHUTTER WAS PRESSED. They are
      // the same thing only when nothing was committed between the build and the shoot, and on the stores pack
      // they were not: build 9a731e054ca8, made at 9a731e05, stamped fd50a866. Two seats then spent time
      // disagreeing about 4 versus 11 frames of provenance, and both numbers were true of their own pack - the
      // disagreement was about a field whose meaning nobody had written down. The only thing that proved those
      // frames showed the same product was the BUILD_ID, identical across all 33.
      commit: BUNDLE_PROVENANCE.sourceCommit || COMMIT,
      treeAtShoot: COMMIT,
      // COMPARE PREFIXES, NOT STRINGS. sourceCommit is a full sha and COMMIT is short, so a plain !== said
      // "differs" for every pack on every tree - a flag that is always true is a flag nobody can read. The
      // comparison is on the first seven characters, which is the form both are printed in.
      commitDiffersFromBuild:
        Boolean(BUNDLE_PROVENANCE.sourceCommit) &&
        BUNDLE_PROVENANCE.sourceCommit.slice(0, 7) !== COMMIT.slice(0, 7),
      dirty: DIRTY === '+dirty',
      buildMode: BUILD_MODE,
      stamp: STAMP,
      stampedInPixels: !NO_STAMP,
      bundle: {
        buildId: BUNDLE_PROVENANCE.buildId,
        sourceCommit: BUNDLE_PROVENANCE.sourceCommit,
        sourceTree: BUNDLE_PROVENANCE.sourceTree,
        sourceDirty: BUNDLE_PROVENANCE.sourceDirty,
        sourceFingerprint: BUNDLE_PROVENANCE.sourceFingerprint,
        rebuiltFromNamedTree: REBUILT_FROM_NAMED_TREE,
        baseTree: process.env.HARNESS_BASE_TREE || null,
      },
    };
    parsed.captureMode = {
      mode: captureRecord.mode,
      viewport: captureRecord.viewport,
      document: captureRecord.content,
      grewTo: captureRecord.grewTo,
      movedByShutter: captureRecord.moved,
      movedByViewportGrowth: captureRecord.growthMoved,
    };
    // What the instrument cost the machine, so a run that left processes behind is visible as such.
    parsed.processes = { chromeAtStart: CHROME_AT_START, chromeAtEnd: countChrome() };
    // The assertion travels in the pack, by name and with its measured value, so a later
    // round can diff before against after mechanically instead of trusting that nobody
    // loosened anything. A pack with no assertion is a pack for a state that declared none.
    parsed.state = STATE || null;
    parsed.assertion = STATE_DEF
      ? { state: STATE, text: STATE_DEF.assertionText ?? null, measured: ASSERTED }
      : null;
    if (STATE_DEF?.route) parsed.route = STATE_DEF.route;
    if (STATE_DEF?.reachedBy) parsed.reachedBy = STATE_DEF.reachedBy;
    // A state that cannot exercise the whole transition says so in its own pack, so the frame
    // never has to be read alongside a conversation to know what it does not show.
    if (STATE_DEF && STATE_DEF.caveat) parsed.caveat = STATE_DEF.caveat;
    // The duplicate rule: a state declares the copies it means to render, with the reason, and
    // an undeclared duplicate fails the run. The check does not forbid a deliberate duplicate -
    // it forbids an undeclared one, which is the difference between the S12 totals line and the
    // three accidental copies that landed in one day.
    // Page-level declarations, then the state's own. The POS screen renders the sale total twice
    // on purpose - a narrow header line and the bar - and the pack already asserts the two strings
    // are identical, so that pair is the point rather than a slip. Declaring it here rather than
    // in ten states keeps the reason in one place; a state can still declare its own.
    const PAGE_DUPLICATES = {
      // THE CASHIER SCREEN STATES ONE DRAWER'S FACTS TWICE, AND THAT IS THE DESIGN. The point card's six
      // labels lost their «(اليوم، هذه النقطة)» suffix on 22 Dec - the suffix forced every one onto two
      // lines in a 194px tile - and the card titles carry the scope instead: «آخر وردية» against «تقرير Z
      // ليوم … — هذه النقطة». The cost is that the opening float, the deposit and the withdrawal read the
      // same on both cards, which is one fact shown in two places rather than two statements of one fact.
      // Declared here rather than in each state because it is a property of the screen, not of a state.
      cashier: {
        text: [
          { text: 'رصيد البداية', unit: 'page', reason: 'the opening float, stated by the shift card and again by the point card; the titles name the scope' },
          { text: '500.00 ج.م', unit: 'page', reason: 'the opening float, drawn once per card' },
          { text: 'نقد مُودَع في الدرج', unit: 'page', reason: 'the deposit movement, drawn once per card' },
          { text: '100.00 ج.م', unit: 'page', reason: 'the deposited amount, drawn once per card' },
          { text: '1 حركة', unit: 'page', reason: 'a movement count of one, under two different movement labels' },
          { text: 'نقد مسحوب من الدرج', unit: 'page', reason: 'the withdrawal movement, drawn once per card' },
          { text: '50.00 ج.م', unit: 'page', reason: 'the withdrawn amount, drawn once per card' },
          // THE SAME FIGURE, TWO SCOPES - NOT ONE FACT PRINTED TWICE. The shift card's tile is the live
          // drawer for the open session; the point card's strip is this counter's DAY report. They coincide
          // today only because the session opened at 8:00 ص and has not closed. A shift that crosses
          // midnight makes them diverge, and when it does they must: the shift's expected cash is its own,
          // the day's is the day's, and both are right for their own scope. The next reader's question is
          // "which one wins when they differ", and the answer is neither.
          { text: 'النقدية المتوقعة بالدرج', unit: 'page', reason: 'the live drawer’s expected figure on the shift card and the day report’s on the point card’s strip - two scopes that coincide until a shift crosses midnight' },
          { text: '1,610.00 ج.م', unit: 'page', reason: 'the expected figure itself, drawn once per scope' },
        ],
      },
      catalog: {
        text: [
          {
            text: 'كتالوج الأدوية',
            reason:
              'the visible page heading and the screen-reader-only table caption intentionally name the same catalogue for sighted and assistive-technology users',
          },
        ],
      },
      // FIVE DECLARATIONS WERE DELETED HERE ON 2026-12-20, and the reason is the point: the four reports
      // module/tab pairs ('المبيعات', 'العملاء', 'الرئيسية', 'التقارير') and the POS header total ('الإجمالي')
      // carried text and reason but no unit, so isDeclaredText refused them by construction and they exempted
      // nothing while printing "NO UNIT - exempts nothing" beside a pass. A unit could not be read off the source
      // and a guessed one would be the same fabricated coverage in a working costume. They are gone, and the
      // capture is the test: if one of those pairs is still a duplicate, the pack reports it as undeclared and
      // names it, which is the honest direction for a declaration to fail in.
    };
    const declaredEntries = [
      ...((PAGE_DUPLICATES[PAGE] && PAGE_DUPLICATES[PAGE].text) || []),
      ...((STATE_DEF && STATE_DEF.duplicates && STATE_DEF.duplicates.text) || []),
    ];
    // A DECLARATION NAMES THE TEXT, NOT A PATTERN. `t.includes(d.pattern)` let a single letter exempt every
    // sentence containing it: the returns lane caught its own 'م' declaration, which would have exempted every
    // Arabic word containing «م» in that state and would never have been noticed because the frame passed for
    // the right reason. A declaration now matches only the WHOLE rendered string, and the ones that match nothing
    // are printed - a declaration that exempts nothing is a note about a defect that is no longer there.
    const usedDeclarations = new Set();
    // A DECLARATION NAMES THE TEXT AND THE UNIT IT EXEMPTS. The unit is the fact the three returns cases turn on:
    // a modal over the row it covers is one fact on two surfaces, a tab and an empty state's button are a place and
    // an action, and two rows of one table are two lines. Without the unit in the declaration, grouping by unit is
    // a rule the declaration cannot express - so a declaration without one exempts nothing, and the run says so.
    const isDeclaredText = (group) => {
      const unit = group?.copies?.[0]?.unit ?? null;
      return declaredEntries.some((d) => {
        const text = d.text ?? d.pattern;
        if (text !== group.text) return false;
        if (!d.unit) return false; // a declaration with no unit is not a declaration
        if (unit && d.unit !== unit) return false;
        usedDeclarations.add(`${text} [${d.unit}]`);
        return true;
      });
    };
    const declaredRole = new Set(
      ((STATE_DEF && STATE_DEF.duplicates && STATE_DEF.duplicates.role) || []).map((d) => d.key),
    );
    const dup = parsed.duplicates || { text: [], role: [] };
    if (process.env.HARNESS_DUPLICATE_SELFTEST === '1') {
      // Both directions, asserted where the verdict is made rather than printed and left to a reader.
      const groupTexts = new Set((parsed.duplicates?.text ?? []).map((g) => g.text));
      if (!groupTexts.has('SELFTEST-DIFF-9.99')) {
        throw new Error(
          'the value plant was NOT caught: two cells rendering one text from data-value 9.99 and 9.989 were not reported as a duplicate - the clause is silent, which is worse than the false positives it replaced',
        );
      }
      if (groupTexts.has('SELFTEST-SAME-12.50')) {
        throw new Error(
          'the value plant was OVER-caught: two cells with the SAME data-value and the same text were reported as a duplicate - a price list would fail',
        );
      }
      stamp('selftest       value clause: different values caught, same value spared');
    }
    // THE EQUATION IS NOT A SECOND RENDERING. The 390 cart row ends its arithmetic line with the
    // line total, so every row reported its own total as a duplicate of itself and three states
    // failed on a guard that was right about the text and wrong about the fact. The excused rows
    // are printed beside the rule rather than dropped: a filter that hides what it removes can
    // hide the answer.
    const equations = parsed.equationEchoes || [];
    const norm = (v) => (v || '').replace(/\s+/g, ' ').trim();
    const equationTexts = new Set(equations.map((e) => norm(e.text)));
    const explained = dup.text.filter((g) => equationTexts.has(norm(g.text)));
    parsed.duplicates = {
      text: dup.text.filter((g) => !equationTexts.has(norm(g.text))),
      equations: explained.map((g) => ({
        text: g.text,
        copies: g.copies.length,
        rule: "the final term of a cart line's own arithmetic, not a second rendering of the total",
        equation: (equations.find((e) => norm(e.text) === norm(g.text)) || {}).arithmetic || null,
      })),
      role: dup.role,
      declared: (STATE_DEF && STATE_DEF.duplicates) || null,
      undeclaredText: dup.text
        .filter((g) => !equationTexts.has(norm(g.text)))
        .filter((g) => !isDeclaredText(g)),
      undeclaredRole: dup.role.filter((g) => !declaredRole.has(`${g.role}|${g.name}`)),
    };
    // THE ARTEFACT CARRIES ITS OWN VERIFICATION. A seat could not check the frame bytes against a declared list:
    // the zip hash was the only anchor. Every file this pack belongs to now carries its sha256 and its size, so a
    // reviewer can prove the frame it read is the frame that was written without asking anyone for a re-shoot.
    // WHICH RENDERER PRODUCED THIS FRAME, AND WHICH PAGE. A harness frame is a VITE BUNDLE of src/app - not
    // `next build` and not `next start` - with next/link, next/image and next/navigation replaced by shims. That
    // is a page that is close to the product and not the product, and until now nothing in the pack said so.
    // harness/check-real-route.mjs exists and serves the real route from a clean `next start`; no gate calls it.
    // The page identity is the second half: ?page=<unknown> used to fall back to home, so a frame could be of a
    // screen nobody asked for and the filename was the only record of what it claimed to be.
    parsed.renderer = {
      kind: 'vite-bundle',
      entry: 'harness/entry.tsx',
      shims: ['next/link', 'next/image', 'next/navigation'],
      nextFontShim: false,
      nextPublicDefines: 0,
      page: PAGE,
      pageRendered: pageState.rendered ?? null,
      realRouteInstrument: 'harness/check-real-route.mjs (not called by any gate)',
    };
    {
      const { createHash: hashOf } = await import('node:crypto');
      const frameBytes = readFileSync(png);
      parsed.files = {
        frame: {
          name: png.split('/').pop(),
          bytes: frameBytes.length,
          sha256: hashOf('sha256').update(frameBytes).digest('hex'),
        },
        pack: { name: packPath.split('/').pop() },
        pointerRule: parsed.pointerRule ?? null,
      };
    }
    writeFileSync(packPath, `${JSON.stringify(parsed, null, 1)}\n`);
    // chromeAtEnd is measured after this capture's own chrome is killed and reaped, not while it is
    // still running: a count taken mid-capture only says a browser was up, which everyone knew.
    try {
      chrome.kill('SIGKILL');
      SPAWNED.delete(chrome);
    } catch {
      /* already gone */
    }
    await new Promise((r) => setTimeout(r, 300));
    parsed.processes.chromeAtEnd = countChrome();
    writeFileSync(packPath, `${JSON.stringify(parsed, null, 1)}\n`);
    if (parsed.duplicates.undeclaredText.length || parsed.duplicates.undeclaredRole.length) {
      throw new Error(
        `duplicate rendering at ${label}: ${JSON.stringify({ text: parsed.duplicates.undeclaredText.slice(0, 3), role: parsed.duplicates.undeclaredRole.slice(0, 3) })} - declare it in the state with its reason, or remove the second rendering`,
      );
    }
    // THE DECLARATION COUNT, PRINTED EVERY CAPTURE. A gate with nine exemptions is a different instrument from one
    // with none, and a reader should see the number beside the pass rather than find it by opening states.mjs.
    // A DECLARATION WITH NO UNIT IS NOT A DECLARATION, and it must not be a log line. `isDeclaredText` refuses a
    // unitless entry by construction (a declaration without a unit exempts nothing), so the five entries in
    // PAGE_DUPLICATES that carry text and reason but no unit have been matching nothing while printing
    // "NO UNIT - exempts nothing" beside a pass: the same shape as the rawkeys list and the fixture-money list, a
    // declaration that looks like coverage and covers nothing. The keys were never the problem - the matcher reads
    // `d.text ?? d.pattern` - so this fails on the missing unit rather than on the spelling of the key.
    const unitless = declaredEntries.filter((d) => !d.unit).map((d) => d.text ?? d.pattern);
    if (unitless.length) {
      throw new Error(
        `duplicate declaration(s) with no unit, which exempt nothing: ${unitless.join(' | ')} - a declaration names the unit it exempts (page, tr, li, dialog, section, ...), because the unit is the fact the duplicate turns on; delete the declaration if the duplicate it named is gone`,
      );
    }
    const declaredCount = declaredEntries.length + declaredRole.size;
    const unused = declaredEntries
      .map((d) => `${d.text ?? d.pattern} [${d.unit ?? 'NO UNIT - exempts nothing'}]`)
      .filter((t) => !usedDeclarations.has(t));
    stamp(
      `pack written   ${label} (${parsed.elementCount} elements, ${parsed.focusOrder.length} focusable; duplicate declarations: ${declaredCount} active, ${usedDeclarations.size} used${unused.length ? `, ${unused.length} matching nothing: ${unused.slice(0, 4).join(' | ')}` : ''})`,
    );
  }
  stamp(`capture done   ${label}`);
  // Two announcement counts, measured in the same tab AFTER the shutter, because
  // both need the cart to change and a cart that changed is not the picture. A
  // region that is inserted counts as an announcement just as a region whose text
  // changed does, so the count is changed texts plus newly inserted regions
  // carrying the sentence - counting mutations inside existing regions alone
  // misses a banner that mounts on demand.
  if (process.env.HARNESS_ANNOUNCE && PACK_DIR) {
    const expr = `(async () => {
      const live = () => Array.from(document.querySelectorAll('[aria-live],[role="status"],[role="alert"]'));
      const snap = () => live().map((el) => {
        const r = el.getBoundingClientRect();
        return { role: el.getAttribute('role'), ariaLive: el.getAttribute('aria-live'), text: (el.textContent || '').replace(/\\s+/g, ' ').trim(), inViewport: r.width > 0 && r.top < innerHeight && r.bottom > 0, top: Math.round(r.top) };
      });
      const countFor = (needle, before, after) => {
        const changed = after.filter((a) => a.text.includes(needle)).map((a) => {
          const b = before.find((x) => x.role === a.role && x.ariaLive === a.ariaLive && x !== a);
          const wasThere = before.some((x) => x.text === a.text && x.role === a.role);
          return { role: a.role, ariaLive: a.ariaLive, before: wasThere ? a.text : null, after: a.text, inViewportAtMutation: a.inViewport, top: a.top };
        });
        const announced = changed.filter((c) => c.before === null || c.before !== c.after).length;
        return { announced, regions: changed };
      };
      const rows = Array.from(document.querySelectorAll('tbody tr'));
      const bar = document.querySelector('[data-pos-bar-total-amount]');
      const plus = rows[0] ? Array.from(rows[0].querySelectorAll('button')).find((b) => b.textContent.trim() === '+') : null;
      const minus = rows[0] ? Array.from(rows[0].querySelectorAll('button')).find((b) => b.textContent.trim() === '\u2212') : null;
      const out = { total: null, blocking: null };
      if (plus && minus && bar) {
        const before = snap();
        const totalBefore = bar.textContent.trim();
        plus.click();
        await new Promise((r) => setTimeout(r, 450));
        const totalAfter = bar.textContent.trim();
        const after = snap();
        out.total = { before: totalBefore, after: totalAfter, ...countFor('الإجمالي', before, after) };
        minus.click();
        await new Promise((r) => setTimeout(r, 450));
        out.total.restored = bar.textContent.trim();
      }
      {
        // The blocking sentence only matters when it changes. A blocked state whose
        // short line has no stock cannot be cleared by quantity, so the transition is
        // driven by removing that line - which is what a cashier does with it.
        const sentence = 'لا يمكن إتمام البيع';
        const liveEls = () => Array.from(document.querySelectorAll('[aria-live],[role="status"],[role="alert"]')).filter((el) => (el.textContent || '').includes(sentence));
        const payEl = () => Array.from(document.querySelectorAll('button')).find((b) => /(دفع|تحصيل)/.test(b.textContent));
        const inCart = () => { const el = document.querySelector('[data-pos-stock-banner]'); return el ? (el.textContent || '').replace(/\\s+/g, ' ').trim() : null; };
        const frame = () => {
          const el = liveEls()[0];
          const r = el ? el.getBoundingClientRect() : null;
          return { liveCopies: liveEls().length, text: el ? (el.textContent || '').replace(/\\s+/g, ' ').trim() : null, top: r ? Math.round(r.top) : null, inViewport: !!r && r.top < innerHeight && r.bottom > 0, payDisabled: payEl() ? payEl().disabled : null, inCartCopy: inCart() };
        };
        const types = [];
        // A body-wide observer counts the render's own churn, so the count is broken
        // down by type and by whether the mutation landed inside a live region. Only the
        // second number says anything about what a reader hears; the first is the page
        // redrawing itself and varies wildly with timing.
        const inLive = (node) => {
          const el = node && (node.nodeType === 1 ? node : node.parentElement);
          return !!(el && el.closest && el.closest('[aria-live],[role="status"],[role="alert"]'));
        };
        const byType = {};
        const byTarget = {};
        let insideLive = 0;
        // Two observers, because they answer different questions. The live-region
        // observers count what a reader can actually hear; the body observer is a
        // labelled diagnostic, and at narrow width it is dominated by a known shell
        // render loop (50,110 childList mutations on a hidden tab strip in ~1.5s), so
        // any 390-only difference in a pack is checked against that loop before it is
        // called a finding about the page.
        const mo = new MutationObserver((muts) => {
          for (const m of muts) {
            types.push(m.type);
            byType[m.type] = (byType[m.type] ?? 0) + 1;
            if (inLive(m.target)) insideLive += 1;
            const tn = m.target && m.target.nodeType === 1 ? m.target : m.target && m.target.parentElement;
            const key = tn ? tn.tagName.toLowerCase() + (tn.className ? '.' + String(tn.className).split(' ').slice(0, 1).join('') : '') : String(m.target && m.target.nodeName);
            byTarget[key] = (byTarget[key] ?? 0) + 1;
          }
        });
        mo.observe(document.body, { childList: true, subtree: true, characterData: true });
        const before = frame();
        const rowsNow = () => Array.from(document.querySelectorAll('tbody tr')).filter((tr) => Array.from(tr.querySelectorAll('button')).some((b) => b.textContent.trim() === '\u2715'));
        let action = null;
        if (before.liveCopies > 0) {
          const shortRow = rowsNow().find((tr) => /فيتامين|أموكسيسيلين/.test(tr.textContent || '')) || rowsNow()[rowsNow().length - 1];
          const del = shortRow ? Array.from(shortRow.querySelectorAll('button')).find((b) => b.textContent.trim() === '\u2715') : null;
          // Three rules learned from three instrument faults in one day: re-resolve the
          // node immediately before acting, assert it is still in the document, and
          // assert the effect landed. A click that changes nothing is the signature of a
          // held reference or of a first match that was not the intended node, and it has
          // to fail the run rather than pass quietly.
          if (!del) {
            out.clickError = 'no delete button found on the short line';
          } else if (!del.isConnected) {
            out.clickError = 'the delete button was not connected';
          } else {
            const rowsBefore = rowsNow().length;
            del.click();
            action = 'deleted the short line';
            await new Promise((r2) => setTimeout(r2, 500));
            const rowsAfter = rowsNow().length;
            out.effectLanded = rowsAfter === rowsBefore - 1;
            if (!out.effectLanded) out.clickError = 'the click did not remove a row: ' + rowsBefore + ' to ' + rowsAfter;
          }
        }
        await new Promise((r) => setTimeout(r, 600));
        mo.disconnect();
        const after = frame();
        out.blocking = {
          action,
          before,
          after,
          sentenceChanged: before.text !== after.text,
          announced: (before.text !== after.text ? 1 : 0),
          mutationTypes: Array.from(new Set(types)),
          mutationCountBodyWide: types.length,
          mutationCountInsideLiveRegions: insideLive,
          mutationsByType: byType,
          topMutationTargets: Object.entries(byTarget).sort((a, b) => b[1] - a[1]).slice(0, 4),
          payChanged: before.payDisabled !== after.payDisabled,
          inCartCopyGone: before.inCartCopy !== null && after.inCartCopy === null,
        };
      }
      return JSON.stringify(out);
    })()`;
    const r = await tSend('Runtime.evaluate', {
      expression: expr,
      returnByValue: true,
      awaitPromise: true,
    });
    const value =
      r?.result?.value ?? JSON.stringify({ error: r?.exceptionDetails?.text ?? 'no value' });
    const sidecar = `${PACK_DIR}/${png
      .split('/')
      .pop()
      .replace(/\.png$/, '')}.announce.json`;
    writeFileSync(
      sidecar,
      `${JSON.stringify({ stamp: STAMP, commit: COMMIT, state: STATE || null, measured: JSON.parse(value) }, null, 1)}\n`,
    );
    stamp(`announce       ${label} ${value}`);
  }
  target.close();
  chrome.kill();
}

// THE ARM'S LABEL, FOR THE SIDECAR. It lives at module scope because the pack expression is built inside
// the capture function, which never received the width's own name - and a `name` referenced there is a
// ReferenceError after the frame is already written, which is the worst order to fail in.
let CURRENT_ARM = '';
const THEMES = (process.env.HARNESS_THEMES ?? 'light,dark').split(',');
for (const theme of THEMES) {
  for (const [name, size] of WIDTHS) {
    CURRENT_ARM = name;
    stamp(`capture start ${name}/${theme}`);
    // Router mode: the page is mounted under the harness's in-memory router and
    // starts on HARNESS_ROUTE, so the tab strip's own push() moves between screens.
    // Kept out of HARNESS_QUERY, which is the palette's search term and also lands
    // in the file name - an '&' in a query is a broken path, which is how the first
    // attempt at this failed.
    const routerFlag = process.env.HARNESS_ROUTER === '1' ? '1' : '';
    const route = process.env.HARNESS_ROUTE ?? '';
    // A forced-state frame must not overwrite the resting frame it is compared against,
    // so the state joins the name.
    const forcedTag = process.env.HARNESS_FORCE_PSEUDO
      ? '-forced-' +
        process.env.HARNESS_FORCE_PSEUDO.split('|')[1]
          .split(',')
          .map((s) => s.trim().replace(/^:/, ''))
          .join('-')
      : '';
    // A PACK IS ONE DIRECTORY, OR IT IS TWO HALVES OF A RECORD IN TWO PLACES.
    //
    // Until 20 December the frame went to the run directory and the sidecar went to HARNESS_PACK, so a lane
    // that asked for a pack got a directory of measurements with no pixels in it, and the frames lived
    // somewhere else with a name that had to be reconstructed to find them. Two readers then disagreed about
    // a pack that was complete, and a copy script became the mechanism - which is the same defect as a
    // manifest that does not match its frames: a record whose parts are written by different rules. When a
    // pack is asked for, the frame and its sidecar are written to the same directory.
    const FRAME_DIR = PACK_DIR || RUN_DIR;
    const png = `${FRAME_DIR}/${process.env.HARNESS_STATE ? process.env.HARNESS_STATE + '-' : ''}${PAGE}${routerFlag ? '-router' : ''}${route ? '-' + route.replace(/\//g, '_') : ''}${process.env.HARNESS_CART ? (process.env.HARNESS_CART === '1' ? '-cart' : '-cart-' + process.env.HARNESS_CART) : ''}${process.env.HARNESS_ROLE ? '-' + process.env.HARNESS_ROLE : ''}${process.env.HARNESS_OPEN ? '-' + process.env.HARNESS_OPEN : ''}${process.env.HARNESS_QUERY ? '-' + process.env.HARNESS_QUERY : ''}${process.env.HARNESS_DRAWER ? '-' + process.env.HARNESS_DRAWER : ''}${process.env.HARNESS_RANGE ? '-range' + process.env.HARNESS_RANGE : ''}${process.env.HARNESS_DIR ? '-' + process.env.HARNESS_DIR : ''}${process.env.HARNESS_NOTIFICATIONS ? '-notifications-' + process.env.HARNESS_NOTIFICATIONS : ''}${SCROLL ? (SCROLL.startsWith('to:') ? '-scroll-to' : '-scroll' + SCROLL) : ''}${forcedTag}-${name}-${theme}.png`;
    const url = `file://${OUT}/page.html?theme=${theme}&page=${PAGE}${routerFlag ? '&router=1' : ''}${route ? `&route=${encodeURIComponent(route)}` : ''}${process.env.HARNESS_ID ? `&id=${encodeURIComponent(process.env.HARNESS_ID)}` : ''}${process.env.HARNESS_OPEN ? `&open=${process.env.HARNESS_OPEN}` : ''}${process.env.HARNESS_QUERY ? `&query=${encodeURIComponent(process.env.HARNESS_QUERY)}` : ''}${process.env.HARNESS_NOTIFICATIONS ? `&notifications=${encodeURIComponent(process.env.HARNESS_NOTIFICATIONS)}` : ''}${SCROLL ? `&scroll=${encodeURIComponent(SCROLL)}` : ''}${process.env.HARNESS_ROLE ? `&role=${process.env.HARNESS_ROLE}` : ''}${process.env.HARNESS_CART ? `&cart=${process.env.HARNESS_CART}` : ''}${STOCK ? `&stock=${STOCK}` : ''}${process.env.HARNESS_DRAWER ? `&drawer=${process.env.HARNESS_DRAWER}` : ''}${process.env.HARNESS_TAB ? `&tab=${process.env.HARNESS_TAB}` : ''}${process.env.HARNESS_NAMELESS ? `&nameless=${encodeURIComponent(process.env.HARNESS_NAMELESS)}` : ''}${process.env.HARNESS_DIALOG ? `&dialog=${encodeURIComponent(process.env.HARNESS_DIALOG)}` : ''}${process.env.HARNESS_RANGE ? `&range=${encodeURIComponent(process.env.HARNESS_RANGE)}` : ''}${process.env.HARNESS_DIR ? `&dir=${process.env.HARNESS_DIR}` : ''}${process.env.HARNESS_POPOVER ? `&popover=${process.env.HARNESS_POPOVER}` : ''}${process.env.HARNESS_CLICK ? `&click=${encodeURIComponent(process.env.HARNESS_CLICK)}` : ''}${process.env.HARNESS_ERROR ? `&fail=${encodeURIComponent(process.env.HARNESS_ERROR)}` : ''}${process.env.HARNESS_BUSY ? `&busy=${encodeURIComponent(process.env.HARNESS_BUSY)}&busy_after=${encodeURIComponent(process.env.HARNESS_BUSY_AFTER ?? '2')}` : ''}${process.env.HARNESS_PLANT ? `&fail=${encodeURIComponent(process.env.HARNESS_PLANTPATH ?? process.env.HARNESS_PLANT)}&plant=${encodeURIComponent(process.env.HARNESS_PLANT)}` : ''}${process.env.HARNESS_HANG ? `&hang=${encodeURIComponent(process.env.HARNESS_HANG)}` : ''}${process.env.HARNESS_DDI ? `&ddi=${encodeURIComponent(process.env.HARNESS_DDI)}` : ''}${process.env.HARNESS_DDIDELAY ? `&ddiDelay=${process.env.HARNESS_DDIDELAY}` : ''}${process.env.HARNESS_FIXTURE ? `&fixture=${process.env.HARNESS_FIXTURE}` : ''}${process.env.HARNESS_ARITH ? `&arith=${process.env.HARNESS_ARITH}` : ''}${process.env.HARNESS_PARKED ? `&parked=${encodeURIComponent(process.env.HARNESS_PARKED)}` : ''}${process.env.HARNESS_RETURNS ? `&returns=${encodeURIComponent(process.env.HARNESS_RETURNS)}` : ''}`;
    await captureViaCdp(size, url, png, `${name}/${theme}`);
    stamp(`capture done  ${name}/${theme}`);
    shots.push(png);
  }
}
// A run that writes nothing must not report success. The zero-capture case is how a
// whole state leaves the evidence set while the log reads clean: one loop counted the
// packs a killed run never wrote and printed "packs: 0" as a result. The harness fails
// here instead, and it says what the run was asked for.
if (shots.length === 0) {
  console.error(
    `render: 0 captures written for page=${PAGE} state=${STATE || '(none)'} - the run did not complete; refusing to exit 0`,
  );
  process.exit(1);
}
// THE HARNESS STAMP IS WRITTEN BY writeBundleProvenance, ABOVE, AND NOWHERE ELSE.
//
// There used to be a second writer here: a four-key stamp (commit, tree, dirty, builtAt) written at the end of
// every build, added by 0756a4c9 as the first, partial landing of this feature. Nothing read it until the
// stamp landed in the gate, and then everything did: writeBundleProvenance at line 455 writes the full record
// including renderVersion, and this block rewrote the same file afterwards without it, so every gate printed
// "harness bundle: not stamped" on a tree that had the stamp. Two writers of one file, and the later one was
// the lossy one.
//
// The behaviour it existed for is preserved without it: writeBundleProvenance takes commit/tree/dirty as
// `source.commit || null` and the like, so a build without Git still writes a build.json that says it cannot
// name its tree, rather than throwing and losing the bundle.
// Reaching this line means no frame mismatched - a mismatch throws above - so the count is 0 and the
// sentence that matters is how many frames it is 0 out of.
stamp(
  `compose        0 mismatched across ` +
    `${composeFrames} frames, ${composeNamedFrames} of which carried a record name ` +
    `(${composeNamedChips} named chip(s) judged)`,
);
// A GATE WHOSE SUBJECT IS ABSENT HAS NOT PASSED, IT HAS ABSTAINED. This check compared every tab's
// joined label against the record's name for a round while no state in the tree rendered a page that
// published one - the entry arm for the customer profile existed with a comment saying so, and nothing
// invoked it - so `0 mismatched` was a statement about an empty population. Refusing here is what makes
// the number above checkable by a stranger instead of by whoever wrote the gate.
if (composeNamedFrames === 0) {
  // DECLARED, OR REFUSED. A state that says why it is nameless is accepted and the reason is printed;
  // a state that says nothing is still an abstention and still fails. The declaration lives with the
  // state (harness/states/*.mjs), where the person reading the state can see it.
  const declared = (process.env.HARNESS_NAMELESS ?? '').trim();
  if (declared) {
    stamp(`compose        abstained by declaration: no frame carried a record name, and the state says why - ${declared}`);
  } else {
  throw new Error(
    `no frame in this run had a record name in a tab, so the composition gate has no subject: ` +
      `${composeFrames} frame(s) judged, none named. Shoot a state whose page publishes a record name ` +
      `(see CtabRecord in harness/states/customers.mjs) or this gate has proved nothing.`,
  );
  }
}
console.log(shots.join('\n'));

// THE SWEEPS ARE NOT PART OF THE CAPTURE ANY MORE.
//
// They used to ride this pass, on the argument that a gate which only runs when someone remembers to type it
// stops running. The argument is right and the runner is now the place that answers it: check:bidi and
// check:rawkeys are rows in scripts/gate.mjs, and a capture pass is evidence about frames, not a verdict
// about bidi.
//
// Measured on 2026-12-19 on this tree: the capture with both sweeps out is 16s including the vite build, and
// it writes its frames; the full bidi sweep on its own is 91s. Together they are 107s against a 120s command
// cap - inside it by 13 seconds, and the sweep grows with the page set, so the next page added breaks every
// lane's frames. The POS lane's tree measured 101.4s for the sweep alone and was killed at the cap leaving a
// bundle that loads no page. A rig that cannot complete is the same failure as a gate that cannot fail.
//
// A pass that used to print its own sweep verdict now says where that verdict comes from, so a reader of this
// log is not left thinking the frames were swept.
stamp('sweeps not run here: check:bidi and check:rawkeys own those questions in scripts/gate.mjs');

/** A PNG with the given fields written into its own tEXt chunks.
 *
 * The alternative - a sidecar json - is a file that gets separated from the image the moment
 * somebody copies a frame into a review. A chunk travels inside the png or not at all. Latin-1
 * only, per the tEXt spec; anything else is transliterated to '?' rather than written as iTXt,
 * because a font name that needed UTF-8 would be a font name nobody can grep for. */
function pngWithText(bytes, fields) {
  const buf = Buffer.isBuffer(bytes) ? bytes : Buffer.from(bytes);
  const SIG = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  if (buf.length < 8 || !buf.subarray(0, 8).equals(SIG)) return buf;
  const chunks = [];
  let off = 8;
  while (off + 8 <= buf.length) {
    const len = buf.readUInt32BE(off);
    const type = buf.toString('ascii', off + 4, off + 8);
    const data = buf.subarray(off + 8, off + 8 + len);
    chunks.push({ type, data });
    off += 12 + len;
    if (type === 'IEND') break;
  }
  const make = (type, data) => {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length, 0);
    const body = Buffer.concat([Buffer.from(type, 'ascii'), data]);
    const crc = Buffer.alloc(4);
    crc.writeUInt32BE(crc32(body) >>> 0, 0);
    return Buffer.concat([len, body, crc]);
  };
  const text = Object.entries(fields)
    .filter(([, v]) => v !== undefined && v !== null && String(v) !== '')
    .map(([k, v]) =>
      make(
        'tEXt',
        Buffer.concat([
          Buffer.from(k.replace(/[^\x20-\x7e]/g, '?'), 'latin1'),
          Buffer.from([0]),
          Buffer.from(String(v).replace(/[^\x20-\x7e]/g, '?'), 'latin1'),
        ]),
      ),
    );
  const out = [buf.subarray(0, 8)];
  for (const c of chunks) {
    if (c.type === 'IEND') out.push(...text);
    out.push(make(c.type, c.data));
  }
  return Buffer.concat(out);
}
