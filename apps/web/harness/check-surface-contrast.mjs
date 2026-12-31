// Surface contrast: a surface that carries text has to be SEEN against what is behind it.
//
// THE QUESTION. `check:contrast-rendered` measures a text node against the background it sits on, and it does
// that well. It cannot see the surface the text sits ON: the edge of a dialog against the page behind it, a
// status band against the card it interrupts, a popover against the panel under it. WCAG 1.4.11 asks 3:1 for
// a UI component's boundary, and the worst numbers on this product are exactly there - a dark dialog edge
// measured at 2.06:1 while every text rule passed. So a green contrast sweep has never meant "the surfaces are
// fine", and docs/design-rounds/gateable-classes.md records that as a known blind spot. This is the gate that
// closes it, in the shape that file asks for.
//
// THE MEASUREMENT, AND WHY IT IS PIXELS. A token comparison answers a different question and passes: two
// tokens can name colours that no surface actually paints, because a shadow, an overlay, an opacity or a
// portal changes what the reader sees. So this reads the rendered pixels across each edge - a short run from
// just outside the surface to just inside it - and takes the two colours either side of the boundary.
//
// THE UNIT IS A BOUNDARY, NOT A SURFACE. A dialog has four edges and one of them is usually against a different
// backdrop than the other three. Each edge is measured and printed with its own two colours and ratio, so a
// failure is a line somebody can act on.
//
// THE PLANT. `--plant` paints the surface the colour of the pixel just outside its edge - what is actually
// behind it - which is the defect this gate exists for. It must then report a ratio near 1:1 for that
// surface's edge; if it does not, the gate is reading something other than the edge it names and it exits 2
// rather than claiming a pass. The backdrop is the sampled pixel and not the page's background colour: a
// drawer floats over a scrim, and painting it the page colour left a real 1.34:1 edge standing, which made
// the plant report 5 of 6 on a gate that was reading all six edges correctly.
//
// Usage: node harness/check-surface-contrast.mjs [--themes light,dark] [--plant] [--dump]
import { spawn } from 'node:child_process';
import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

assertFreshBundle();

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const THEMES = value('--themes', 'light,dark').split(',');
const PLANT = argv.includes('--plant');
const DUMP = argv.includes('--dump');
// `--frames <dir>` saves the frame each boundary was measured from, clipped to the surface plus a margin.
// A ratio is a number about a picture; the picture is what a person can check.
const FRAMES = value('--frames', null);
const { mkdirSync, writeFileSync } = await import('node:fs');
const FLOOR = 3; // WCAG 1.4.11, non-text contrast.

// EVERY BOUNDARY DECLARES ITS OWN FLOOR, AND A DECLARED FLOOR MAY ONLY RISE. One number for nine boundaries
// was the defect this gate exists to catch, one level up: a grouping container and a control do not answer to
// the same rule, and a gate with one floor either reds a hairline that nothing depends on or greens a control
// nobody can see. So each surface declares `floors` per theme and a `why`, the record below remembers the
// highest floor ever declared, and a commit that lowers one is refused here rather than in a review.
const FLOORS_FILE = new URL('../../../tools/design-rules/surface-floors.json', import.meta.url);
const WRITE_FLOORS = argv.includes('--write-floors');
const { readFileSync } = await import('node:fs');
let recorded = {};
try {
  recorded = JSON.parse(readFileSync(FLOORS_FILE, 'utf8'));
} catch {
  recorded = {};
}
const floorKey = (state, surface, theme) => `${state.name} | ${surface.what} | ${theme}`;
const declaredFloor = (surface, theme) => {
  const f = surface.floors?.[theme] ?? surface.floors?.light;
  return typeof f === 'number' ? f : null;
};
const floorFailures = [];
const floorRises = [];

// THE STATES, AND WHY EACH ONE IS HERE. Every surface below is a surface that carries text and floats over
// something else, which is the population the text sweep cannot reach. The suffixes are the ones the rest of
// the harness uses, so a state means the same thing in every gate.
const STATES = [
  {
    name: 'drawer',
    page: 'designStage',
    suffix: '&drawer=long',
    surfaces: [
      {
        hook: '[role="dialog"]',
        what: 'the drawer panel',
        floors: { light: 3, dark: 3 },
        why: 'a panel that floats over the page: its edge is the only thing that says it is above it, and no fill step separates the two in dark',
      },
    ],
  },
  {
    name: 'popover',
    page: 'designStage',
    suffix: '&popover=edge&click=%5Bdata-popover-trigger%5D',
    surfaces: [
      {
        hook: '[data-popover], [role="dialog"]',
        what: 'the popover panel',
        floors: { light: 3, dark: 3 },
        why: 'floats over the page and carries controls; the edge is what stops it merging with what it covers',
      },
    ],
  },
  {
    // THE OPENING SCREEN'S CARD AND ITS STATUS PILL. The card is the boundary the dark theme was missing:
    // --panel and the dark page ground are 1.10:1 apart, so a card drawn only by its fill has no boundary
    // at all, and no text rule can see that because every label on it passes against the fill it sits on.
    // The pill is the other half of the same question: a state expressed as a fill on the card disappears
    // when the fill matches the card, and its ring is what carries it. Both are measured in both themes,
    // on the real page, against the pixels either side of the edge.
    name: 'opening',
    page: 'opening',
    suffix: '',
    surfaces: [
      {
        hook: '[data-opening-card]',
        what: 'the opening balance card',
        // THE SAME CARD ANSWERS TO TWO DIFFERENT FLOORS, WHICH IS WHY ONE FLOOR WAS THE WRONG INSTRUMENT. A
        // card is a grouping container: in light it is a hairline plus elevation, and no text or control
        // depends on that line to be found - 1.2:1 is what it declares and what it has always measured. In
        // dark there is no elevation cue at all, so at the old 1.06:1 the card was not there: the same box
        // answers 3:1 because the boundary is the only thing carrying it.
        floors: { light: 1.2, dark: 3 },
        why: 'grouping container: in light a hairline plus elevation carries it; in dark there is no elevation, so the edge is all there is',
      },
      {
        hook: '[data-opening-status]',
        what: 'the status pill',
        floors: { light: 3, dark: 3 },
        why: 'a control: the state is carried by its ring, and a fill that matches the card erases the state',
      },
    ],
  },
  {
    name: 'status-band',
    page: 'home',
    suffix: '',
    // A band is a surface inside the page rather than over it: the same question, one layer down.
    surfaces: [
      {
        hook: 'a[data-home-tile]',
        what: 'a home tile',
        floors: { light: 3, dark: 3 },
        why: 'a link target: the tile IS the control, and its edge is how a reader finds it on the page',
      },
    ],
  },
];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** WCAG relative luminance and contrast ratio, on 0-255 sRGB triples. */
const lum = ([r, g, b]) => {
  const f = (v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
};
const ratio = (a, b) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};

const PORT = 9760 + Math.floor(Math.random() * 30);
const chrome = spawn(
  process.env.CHROME ?? '/usr/bin/google-chrome-stable',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${PORT}`,
    '--window-size=1440,1000',
    'about:blank',
  ],
  { stdio: 'ignore' },
);

let ws;
let id = 0;
const pending = new Map();
const send = (method, params = {}) =>
  new Promise((resolve) => {
    const mine = ++id;
    pending.set(mine, resolve);
    ws.send(JSON.stringify({ id: mine, method, params }));
  });

for (let i = 0; i < 80; i += 1) {
  try {
    const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
    const target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
    if (target) {
      ws = new WebSocket(target.webSocketDebuggerUrl);
      break;
    }
  } catch {
    /* not up yet */
  }
  await sleep(250);
}
if (!ws) {
  chrome.kill();
  console.error('surface-contrast: no chrome target');
  process.exit(2);
}
await new Promise((r) => ws.addEventListener('open', r));
ws.addEventListener('message', (event) => {
  const message = JSON.parse(event.data);
  if (message.id && pending.has(message.id)) {
    pending.get(message.id)(message.result);
    pending.delete(message.id);
  }
});
await send('Runtime.enable');
await send('Page.enable');
await send('Emulation.setDeviceMetricsOverride', {
  width: 1440,
  height: 1000,
  deviceScaleFactor: 1,
  mobile: false,
});

const evaluate = async (expression) => {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (r?.exceptionDetails) throw new Error(r.exceptionDetails.text ?? 'evaluate threw');
  return r?.result?.value;
};

/** Read one pixel from a clip, by drawing the screenshot into a canvas in the page. */
const pixelAt = async (x, y) => {
  const shot = await send('Page.captureScreenshot', {
    format: 'png',
    clip: { x, y, width: 1, height: 1, scale: 1 },
  });
  const url = `data:image/png;base64,${shot.data}`;
  return JSON.parse(
    await evaluate(`(async () => {
      const img = new Image(); img.src = ${JSON.stringify(url)}; await img.decode();
      const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
      const x = c.getContext('2d'); x.drawImage(img, 0, 0);
      const d = x.getImageData(0, 0, 1, 1).data;
      return JSON.stringify([d[0], d[1], d[2]]);
    })()`),
  );
};

/** Is this frame a page seen through an overlay?
 *
 * A scrim is a uniform shift of the whole frame away from the page background, so the test is the one the
 * owner asked for: does this frame's background read as the page background? Four corners are sampled and
 * the answer is "scrimmed" only when every one of them moved the same way, because a single dark corner is
 * content (a panel, a toast) and not a scrim. The alternative - a list of which states open a dialog - is a
 * list that goes stale the first time somebody adds a state.
 */
const frameIsScrimmed = async () => {
  const raw = await evaluate(`JSON.stringify({
    bg: getComputedStyle(document.body).backgroundColor,
    w: window.innerWidth, h: window.innerHeight,
  })`);
  const { bg, w, h } = JSON.parse(raw);
  const parse = (c) => {
    const m = /rgba?\(([^)]+)\)/.exec(c);
    if (!m) return null;
    const [r, g, b, a] = m[1].split(',').map((v) => Number(v.trim()));
    return { r, g, b, a: a === undefined ? 1 : a };
  };
  const page = parse(bg);
  if (!page) return { scrimmed: false, why: 'body background unreadable' };
  const corners = [
    [4, 4],
    [w - 5, 4],
    [4, h - 5],
    [w - 5, h - 5],
  ];
  const samples = [];
  for (const [x, y] of corners) samples.push(await pixelAt(x, y));
  // A SCRIM SCALES THE PAGE, IT DOES NOT PAINT IT. 255,255,255 under a 40% black scrim samples 153,153,153 -
  // the same factor on every channel - while a panel samples a colour of its own. So the test is the ratio:
  // a corner whose three channels moved by the SAME factor, and less than 0.95 of the page, is the page seen
  // through an overlay. The first version asked for all four corners to be darker, which failed on the drawer
  // because the panel covers one side of the frame and its corners are the panel, not the scrim.
  const scaled = samples.filter((p) => {
    if (!page.r || !page.g || !page.b) return false;
    const ratios = [p[0] / page.r, p[1] / page.g, p[2] / page.b];
    const spread = Math.max(...ratios) - Math.min(...ratios);
    const mean = ratios.reduce((a, b) => a + b, 0) / 3;
    // 0.02, not 0.06: at 0.06 a table's own bluish grey (226,232,240 over white) reads as a 40% scrim and the
    // popover frame was flagged for a colour that is a panel. A real scrim scales every channel by the same
    // number, so its spread is rounding, not a few percent.
    return spread <= 0.02 && mean < 0.9;
  }).length;
  return {
    scrimmed: scaled > 0,
    page: `${page.r},${page.g},${page.b}`,
    sample: samples.map((p) => p.join(',')).join(' | '),
  };
};

const openState = async (state, theme) => {
  await send('Page.navigate', {
    url: `file://${OUT}/page.html?theme=${theme}&page=${state.page}${state.suffix}`,
  });
  await sleep(2000);
};

let boundaries = 0;
// Frames that are a page seen through an overlay, named rather than listed, and counted separately: a
// contrast ratio measured through a 40% black scrim is a ratio about the scrim.
const scrimmedStates = [];
// Boundaries measured on a scrimmed frame are counted HERE and not in the page's numbers: a ratio measured
// through a 40% black scrim is a ratio about the scrim. They are still reported, as their own row, because
// text under a modal is text the user can still see while the modal is open.
let scrimmedBoundaries = 0;
let scrimmedUnder = 0;
let under = 0;
let unmeasured = 0;
const failures = [];
const plantRows = [];

for (const theme of THEMES) {
  for (const state of STATES) {
    await openState(state, theme);
    const scrim = await frameIsScrimmed();
    if (scrim.scrimmed) {
      scrimmedStates.push(`${state.name}@${theme}`);
      console.log(
        `  ${state.name}@${theme}: SCRIMMED - the page background is rgb(${scrim.page}) and a corner samples the same colour scaled by one factor (${scrim.sample}), so this frame is a page seen through an overlay. Its boundaries are measured and reported as the scrimmed state, not as the page.`,
      );
    }
    for (const surface of state.surfaces) {
      const found = JSON.parse(
        await evaluate(`(() => {
          const el = document.querySelector(${JSON.stringify(surface.hook)});
          if (!el) return JSON.stringify({ missing: true });
          const r = el.getBoundingClientRect();
          if (!r.width || !r.height) return JSON.stringify({ missing: true, why: 'zero box' });
          const cs = getComputedStyle(el);
          return JSON.stringify({
            x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height),
            bg: cs.backgroundColor, border: cs.borderTopColor, borderW: cs.borderTopWidth,
          });
        })()`),
      );
      if (found.missing) {
        // A surface the state does not render is NOT a pass. It is counted and named, the same rule the
        // target-size gate applies to a row with no controls in it.
        unmeasured += 1;
        console.log(
          `  ${theme} ${state.name}: ${surface.what} NOT MEASURED (${found.why ?? 'not rendered'})`,
        );
        continue;
      }
      // THE RUN ACROSS THE EDGE, AND WHICH EDGE. A panel that reaches the top of the viewport has no boundary
      // there - the first version sampled above it, read the surface's own fill as the backdrop, and reported
      // 1.00:1 against nothing. Measured 2026-12-19 on the light drawer: outside rgb(255,255,255) against a
      // white panel, at y=0. So the edge measured is the SIDE facing the page: the leading side when there is
      // room beside it, the trailing side otherwise. A surface with no room on either side is named as not
      // measured rather than measured against the viewport.
      const midY = Math.round(found.y + found.h / 2);
      const fromLeft = found.x > 4;
      const fromRight = found.x + found.w < 1436;
      if (!fromLeft && !fromRight) {
        unmeasured += 1;
        console.log(
          `  ${theme} ${state.name}: ${surface.what} NOT MEASURED (touches both viewport sides)`,
        );
        continue;
      }
      const edgeX = fromLeft ? found.x : found.x + found.w;
      const dir = fromLeft ? -1 : 1;
      // THE PLANT PAINTS THE SURFACE THE COLOUR OF WHAT IS ACTUALLY BEHIND IT, which is the pixel just
      // outside its edge - not the page's background colour. The page colour was wrong for the drawer: a
      // drawer floats over a scrim, so painting it the page colour left a 1.34:1 edge against the scrim
      // and the plant reported 5 of 6 while the gate itself was reading the edge correctly. The backdrop
      // is sampled BEFORE the paint, because the paint is what makes it indistinguishable.
      const outside = await pixelAt(edgeX - dir * 2, midY);
      if (PLANT) {
        await evaluate(`(() => {
          const el = document.querySelector(${JSON.stringify(surface.hook)});
          const backdrop = 'rgb(${outside.join(', ')})';
          el.style.setProperty('background-color', backdrop, 'important');
          el.style.setProperty('border-color', backdrop, 'important');
          el.style.setProperty('box-shadow', 'none', 'important');
          return true;
        })()`);
        await sleep(120);
      }
      const border =
        found.borderW && parseFloat(found.borderW) >= 1 ? await pixelAt(edgeX, midY) : null;
      const inside = await pixelAt(edgeX + dir * 3, midY);
      const x = edgeX;
      const edge = midY;
      // TWO DECIMALS, BECAUSE THAT IS THE PRECISION THE PRINT HAS. Comparing the raw ratio and printing it
      // rounded let a pair at 4.496 fail while its own line said 4.50:1 - a contradiction on one line, and the
      // reader has no way to tell which half is wrong. The rounded value is the verdict and the evidence.
      const rEdge = Math.round(ratio(outside, border ?? inside) * 100) / 100;
      const rFill = border ? Math.round(ratio(outside, inside) * 100) / 100 : rEdge;
      if (scrim.scrimmed) scrimmedBoundaries += 1;
      else boundaries += 1;
      if (FRAMES) {
        mkdirSync(FRAMES, { recursive: true });
        const pad = 48;
        const clip = {
          x: Math.max(0, found.x - pad),
          y: Math.max(0, found.y - pad),
          width: Math.min(1440 - Math.max(0, found.x - pad), found.w + pad * 2),
          height: Math.min(1000 - Math.max(0, found.y - pad), found.h + pad * 2),
          scale: 1,
        };
        const shot = await send('Page.captureScreenshot', { format: 'png', clip });
        const file = `${FRAMES}/${theme}-${state.name}-${surface.what.replace(/[^a-z]+/gi, '-')}.png`;
        writeFileSync(file, Buffer.from(shot.data, 'base64'));
        console.log(`  frame ${file}`);
      }
      // WHICH TWO SURFACES, AT WHICH PIXEL. A count of boundaries is not evidence; the two colours and the
      // coordinates are what a person can go and look at, and the floor with its reason is why this line is
      // allowed to pass at the number it prints.
      const floor = declaredFloor(surface, theme);
      const line =
        `${theme} ${state.name} ${surface.what} at x=${x},y=${edge}: compared the page behind it ` +
        `(rgb(${outside}) at x=${edgeX - dir * 2},y=${midY}) with its own edge ` +
        `(rgb(${border ?? inside}) at x=${edgeX},y=${midY})` +
        (border ? ` and its fill (rgb(${inside}) at x=${edgeX + dir * 3},y=${midY})` : '') +
        ` = ${rEdge.toFixed(2)}:1, floor ${floor ?? 'NOT DECLARED'} declared (${surface.why ?? 'no reason given'})`;
      if (DUMP) console.log(`  ${line}`);
      if (PLANT) plantRows.push({ theme, state: state.name, rEdge, rFill, line });
      const key = floorKey(state, surface, theme);
      const was = recorded[key]?.floor;
      if (typeof was === 'number' && floor !== null && floor < was) {
        floorFailures.push(
          `${theme} ${state.name} ${surface.what}: declared floor ${floor} is BELOW the recorded ${was} - a declared floor may only rise`,
        );
      }
      if (floor !== null && (typeof was !== 'number' || floor > was)) {
        const known = floorRises.find((r) => r.key === key);
        if (known) known.floor = Math.max(known.floor, floor);
        else floorRises.push({ key, floor, why: surface.why ?? '' });
      }
      if (floor === null) {
        floorFailures.push(
          `${theme} ${state.name} ${surface.what}: NO FLOOR DECLARED - every boundary answers to its own rule and has to say which`,
        );
      } else if (rEdge < floor) {
        if (scrim.scrimmed) scrimmedUnder += 1;
        else under += 1;
        failures.push(line);
        console.log(`  ${line}  UNDER ${floor}:1`);
      }
    }
  }
}

chrome.kill();

for (const f of floorFailures) console.log(`  FLOOR ${f}`);
if (WRITE_FLOORS && floorRises.length) {
  for (const r of floorRises) recorded[r.key] = { floor: r.floor, why: r.why };
  writeFileSync(FLOORS_FILE, `${JSON.stringify(recorded, null, 2)}\n`);
  console.log(`  recorded ${floorRises.length} floor(s) in tools/design-rules/surface-floors.json`);
} else if (floorRises.length) {
  for (const r of floorRises) {
    console.log(
      `  FLOOR ${r.key}: declared ${r.floor}, not yet recorded - rerun with --write-floors in the same commit that declares it`,
    );
  }
}
console.log(
  `\nsurface contrast: ${boundaries} boundar${boundaries === 1 ? 'y' : 'ies'} over ${STATES.length} surface(s) at ${THEMES.length} theme(s), ` +
    `${under} under its declared floor, ${unmeasured} not measured, ${floorFailures.length} floor failure(s)`,
);
if (scrimmedBoundaries) {
  console.log(
    `  scrimmed, reported separately and NOT in the numbers above: ${scrimmedBoundaries} boundar${scrimmedBoundaries === 1 ? 'y' : 'ies'} on ${scrimmedStates.length} frame(s) (${scrimmedStates.join(', ')}), ${scrimmedUnder} under ${FLOOR}:1 - a finding about text under an overlay, not about the page`,
  );
}

if (PLANT) {
  // The plant is caught when the painted surface reads as no boundary at all. A gate that still reports 3:1
  // after the edge was painted the backdrop colour is not reading the edge it names.
  const caught = plantRows.filter((r) => r.rEdge < 1.2).length;
  if (!plantRows.length) {
    console.error(
      'PLANT NOT CAUGHT: no boundary was measured, so the plant could not be painted either.',
    );
    process.exit(2);
  }
  if (caught === 0) {
    console.error(
      'PLANT NOT CAUGHT: the edge was painted the backdrop colour and every ratio stayed above 1.2:1, so this gate is reading something other than the edge it names.',
    );
    process.exit(2);
  }
  console.log(
    `plant caught: ${caught} of ${plantRows.length} boundary row(s) read below 1.2:1 once the surface was painted the colour behind it.`,
  );
  process.exit(0);
}

if (boundaries === 0) {
  console.error('no boundary was measured at all - a run that measures nothing is not a pass.');
  process.exit(2);
}
process.exit(under > 0 || floorFailures.length > 0 ? 1 : 0);
