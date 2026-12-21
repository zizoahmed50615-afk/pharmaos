// Capture a frame without moving the page under the shutter.
//
// The failure this exists for: `Page.captureScreenshot` with captureBeyondViewport
// re-lays the page out. When the document is taller than the viewport, the capture
// removes the scrollbar, the content gains its 15px, and the frame is a picture of a
// layout the clip was not computed from. Measured on the catalogue at 390 with a
// document taller than the viewport: the table moved 15px left and grew 15px, and the
// frame read as a page that was horizontally broken when it was not.
//
// The rule: a capture may not move the page. This module measures a named set of
// rects, takes the frame, measures them again, and reports what moved. The caller
// decides what to do with that, and the check script (check-capture-mode.mjs) fails on
// any movement.
//
// A page taller than the viewport still has to be captured, so the safe mode grows the
// viewport to the content height instead of asking Chrome to capture beyond it: the
// layout is then re-measured at the new size, the frame is a plain viewport capture,
// and the original metrics are restored. Growing the viewport is a layout change by
// construction, so the rects are compared across the frame in both modes and the
// record says which mode produced it.

export const NAMED_RECTS_EXPR = `(() => {
  const R = (el) => { if (!el) return null; const b = el.getBoundingClientRect();
    return { l: Math.round(b.left), r: Math.round(b.right), t: Math.round(b.top), b: Math.round(b.bottom) }; };
  const first = document.querySelector('main *');
  return JSON.stringify({
    header: R(document.querySelector('header')),
    h1: R(document.querySelector('h1')),
    main: R(document.querySelector('main')),
    firstInMain: R(first),
    document: {
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
      scrollHeight: document.documentElement.scrollHeight,
      // A SCROLL IS NOT A REFLOW, AND ONLY A REFLOW MOVES THE LAYOUT UNDER THE SHUTTER. The y offset
      // is measured beside the height so the comparison can tell the two apart: subtracting the
      // offset leaves every rect where it was when the document's own size did not change.
      scrollY: Math.round(window.scrollY),
    },
  });
})()`;

// WHAT THE BASKET HOLDS, read from the same tab the shutter will photograph. The line count
// comes from [data-pos-qty], which is on the quantity input of ONE cart line - not on the
// cart container and not on a row wrapper - so counting them counts lines rather than
// ancestors. The total comes from the amount element itself ([data-pos-bar-total-amount] at
// wide widths, [data-pos-narrow-total-amount] in the narrow bar), a leaf whose text is the
// number, so a parent's whole sentence cannot be read as a total. Digits are kept and the
// currency word dropped, because the symbol is Arabic and Number() of the raw text is NaN.
export const BASKET_EXPR = `(() => {
  const lines = document.querySelectorAll('[data-pos-qty]').length;
  const el = document.querySelector('[data-pos-bar-total-amount], [data-pos-narrow-total-amount]');
  const text = (el && el.textContent ? el.textContent : '').trim();
  // The FIRST numeric run, not everything that is not a digit. Stripping the rest kept the
  // full stop out of the Arabic currency suffix - ج.م - so "12.50 ج.م" became "12.50." and
  // Number() of that is NaN, which JSON turned into null and the gate reported as "no number"
  // on a basket that was holding 12.50. Measured: digits "12.50.", codes [49,50,46,53,48,32,1580,46,1605].
  // No match still means null, so "unreadable" and "zero" stay different failures.
  const m = text.match(/[0-9]+(?:[.][0-9]+)?/);
  return JSON.stringify({ lines, totalText: text, total: m ? Number(m[0]) : null });
})()`;

export async function readBasket(send) {
  const result = await send('Runtime.evaluate', { expression: BASKET_EXPR, returnByValue: true });
  return JSON.parse(result.result.value);
}

export async function measureNamedRects(send) {
  const result = await send('Runtime.evaluate', {
    expression: NAMED_RECTS_EXPR,
    returnByValue: true,
  });
  return JSON.parse(result.result.value);
}

// 'sale' or 'empty' (or unset for no check). Validated where it is used so a typo cannot pass
// as "no assertion", which would be the same silence this check exists to remove.
const EXPECT_BASKET = process.env.HARNESS_EXPECT_BASKET ?? '';
if (EXPECT_BASKET !== '' && EXPECT_BASKET !== 'sale' && EXPECT_BASKET !== 'empty') {
  throw new Error(
    `HARNESS_EXPECT_BASKET must be 'sale' or 'empty' when set (got ${JSON.stringify(EXPECT_BASKET)})`,
  );
}

const same = (a, b) => a === b;

// What moved between two measurements, named by rect and edge. Empty means the
// capture did not move the page.
export function rectsMoved(before, after) {
  const moved = [];
  // A PAGE THAT SCROLLED HAS NOT REFLOWED. Comparing raw viewport offsets called a deliberate scroll
  // a reflow and refused the frame: measured at 390, opening the alternatives sheet scrolls the cart
  // so the row being replaced stays readable above the panel, and the capture was rejected for
  // moving 476px while the document's own height never changed. The size is the reflow test; the
  // offset is subtracted so a scroll costs nothing, and a real reflow still reports every edge.
  const db = before?.document ?? {};
  const da = after?.document ?? {};
  const reflow = db.scrollHeight !== da.scrollHeight || db.scrollWidth !== da.scrollWidth;
  const dy = reflow ? 0 : (da.scrollY ?? 0) - (db.scrollY ?? 0);
  for (const key of Object.keys(before)) {
    if (key === 'document') continue;
    const a = before[key];
    const b = after[key];
    if (!a && !b) continue;
    if (!a || !b) {
      moved.push({ rect: key, edge: 'presence', before: a, after: b });
      continue;
    }
    for (const edge of ['l', 'r', 't', 'b']) {
      const shift = edge === 't' || edge === 'b' ? dy : 0;
      if (!same(a[edge] + shift, b[edge]))
        moved.push({
          rect: key,
          edge,
          before: a[edge] + shift,
          after: b[edge],
          scrollAdjusted: shift !== 0,
        });
    }
  }
  return moved;
}

/**
 * Take one frame and record whether it moved the page.
 *
 * fullPage: false - a viewport frame at the current device metrics.
 * fullPage: true  - grow the device metrics to the document's own height, re-measure
 *                   (the growth itself can change the content height), then capture a
 *                   viewport frame and restore the original metrics.
 */
export async function captureFrame({ send, width, height, fullPage, write }) {
  const viewport = { width, height };
  const rectsBefore = await measureNamedRects(send);
  const contentBefore = rectsBefore.document;
  let mode = 'viewport';
  let grewTo = null;

  if (fullPage && contentBefore.scrollHeight > height) {
    mode = 'grown-viewport';
    grewTo = Math.ceil(contentBefore.scrollHeight);
    await send('Emulation.setDeviceMetricsOverride', {
      width,
      height: grewTo,
      deviceScaleFactor: 1,
      mobile: width < 500,
    });
    // The growth can reveal more content (a scroller that no longer scrolls), so the
    // height is read again and the metrics are set once more if it grew.
    for (let i = 0; i < 2; i += 1) {
      const again = await measureNamedRects(send);
      if (again.document.scrollHeight <= grewTo) break;
      grewTo = Math.ceil(again.document.scrollHeight);
      await send('Emulation.setDeviceMetricsOverride', {
        width,
        height: grewTo,
        deviceScaleFactor: 1,
        mobile: width < 500,
      });
    }
  }

  // Two different events, recorded separately. Growing the viewport is a declared
  // layout change and it moves the shell; the capture on top of it must move nothing.
  // Folding them together would let a real shutter reflow hide inside an expected one.
  // THE PAGE MAY NOT BE WIDER THAN THE SCREEN. A frame that scrolls sideways is a broken screen whether
  // or not anything threw: the inventory table did exactly that at 390 while every visual check passed,
  // because the check was scoped to the badge. This is the one measurement that catches it, and it is
  // taken here so no capture can skip it.
  if (contentBefore.scrollWidth > contentBefore.clientWidth) {
    throw new Error(
      `the page is wider than the viewport at ${width}: documentElement scrollWidth ` +
        `${contentBefore.scrollWidth} against clientWidth ${contentBefore.clientWidth} ` +
        `(${contentBefore.scrollWidth - contentBefore.clientWidth}px of horizontal overflow) - ` +
        'a frame that scrolls sideways is not a screen anyone can use',
    );
  }
  // THE FRAME MUST HOLD WHAT ITS NAME CLAIMS. A capture called "sale" that shows an empty
  // basket is the defect that started this harness work: the picture was confident, the state
  // was absent, and nobody could tell from the filename. Read back here, immediately before the
  // shutter, and refuse to write rather than warn - the overflow check above throws for the same
  // reason. HARNESS_EXPECT_BASKET is compared against its strings explicitly, so an unset
  // variable adds no assertion and every existing capture keeps working.
  if (EXPECT_BASKET !== '') {
    const basket = await readBasket(send);
    const claimed = `HARNESS_EXPECT_BASKET=${EXPECT_BASKET}`;
    if (EXPECT_BASKET === 'sale') {
      if (!(basket.lines >= 1) || basket.total === null || !(basket.total > 0)) {
        throw new Error(
          `the capture claims a sale but the page holds ${basket.lines} cart line(s) and a ` +
            `total of ${basket.total === null ? `no number in ${JSON.stringify(basket.totalText)}` : basket.total} ` +
            `(${claimed}) - refusing to write a frame whose name is not what it shows`,
        );
      }
    } else if (!(basket.lines === 0) || !(basket.total === null || basket.total === 0)) {
      throw new Error(
        `the capture claims an empty basket but the page holds ${basket.lines} cart line(s) and a ` +
          `total of ${basket.total === null ? 'no number' : basket.total} (${claimed}) - refusing to write ` +
          'a frame whose name is not what it shows',
      );
    }
  }
  const rectsAtCapture = await measureNamedRects(send);
  const shot = await send('Page.captureScreenshot', { format: 'png' });
  const bytes = Buffer.from(shot.data, 'base64');
  if (write) write(bytes);

  const rectsAfter = await measureNamedRects(send);
  if (grewTo !== null) {
    await send('Emulation.setDeviceMetricsOverride', {
      width,
      height,
      deviceScaleFactor: 1,
      mobile: width < 500,
    });
  }
  return {
    mode,
    viewport,
    content: contentBefore,
    grewTo,
    rectsBefore,
    rectsAtCapture,
    rectsAfter,
    growthMoved: rectsMoved(rectsBefore, rectsAtCapture),
    moved: rectsMoved(rectsAtCapture, rectsAfter),
    scroll: {
      dy: (rectsAfter?.document?.scrollY ?? 0) - (rectsAtCapture?.document?.scrollY ?? 0),
      heightBefore: rectsAtCapture?.document?.scrollHeight ?? null,
      heightAfter: rectsAfter?.document?.scrollHeight ?? null,
    },
    bytes: bytes.length,
  };
}

/**
 * The old path, kept only so the check can prove it is unsafe. It asks Chrome to
 * capture beyond the viewport, which re-lays the page out when the document is taller
 * than the viewport.
 */
export async function captureFrameUnsafe({ send, write }) {
  const rectsBefore = await measureNamedRects(send);
  const metrics = await send('Page.getLayoutMetrics');
  const content = metrics.cssContentSize ?? metrics.contentSize;
  const shot = await send('Page.captureScreenshot', {
    format: 'png',
    captureBeyondViewport: true,
    clip: {
      x: 0,
      y: 0,
      width: Math.ceil(content.width),
      height: Math.ceil(content.height),
      scale: 1,
    },
  });
  const bytes = Buffer.from(shot.data, 'base64');
  if (write) write(bytes);
  const rectsAfter = await measureNamedRects(send);
  return {
    mode: 'capture-beyond-viewport',
    rectsBefore,
    rectsAfter,
    moved: rectsMoved(rectsBefore, rectsAfter),
    bytes: bytes.length,
  };
}

export function describeCapture(record) {
  return record.mode === 'grown-viewport'
    ? `grown-viewport ${record.viewport.width}x${record.grewTo} (document ${record.content.scrollHeight}px tall), ${record.bytes} bytes`
    : `${record.mode} ${record.viewport.width}x${record.viewport.height}, ${record.bytes} bytes`;
}
