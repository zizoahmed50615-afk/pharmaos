'use client';

import { useEffect, useRef, useState } from 'react';

import { strengthAnchoredOneLine } from '@/lib/text';

/**
 * Text that is cut for the width it actually has, on one line, with the strength
 * kept.
 *
 * CSS ellipsis cuts at the pixel where the box ends: mid-word, and mid-number,
 * which on a product name turns a strength or a pack size into a different
 * number. The cut here is made in characters against a measurement of the
 * element's own font, so it follows the type scale and the weight rather than a
 * guessed character count.
 *
 * ONE LINE, WITH THE STRENGTH IN IT. This used to wrap the whole name whenever
 * clipping would have cost the strength, on the reasoning that a name that grows a
 * row costs less than a strength that disappears. Measured at 390, the
 * 79-character Ventolin name made its row 168px tall - about six lines - so the
 * row stopped being a row and a list of them stopped being scannable. The policy
 * now: anchor on the strength, replace everything in front of it with an ellipsis,
 * and clamp what remains to one line. The full name is not lost - it is the
 * element's title and its accessible name, and it is on the item's own screen,
 * which is where somebody goes when they need it.
 *
 * Until the first measurement the full text renders: a name that is briefly
 * complete is better than one that is briefly wrong. Where there is no layout to
 * measure (a test environment), the text stays whole rather than being cut against
 * a width of zero.
 */
export function ClippedText({ text, className }: { text: string; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [shown, setShown] = useState(text);

  useEffect(() => {
    const element = ref.current;
    if (!element || typeof ResizeObserver === 'undefined') return;

    const fit = () => {
      const style = getComputedStyle(element);
      const canvas = document.createElement('canvas');
      const context = canvas.getContext('2d');
      if (!context) return;
      context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
      const width = element.clientWidth;
      if (width <= 0) return;
      const measure = (candidate: string) => context.measureText(candidate).width;
      // THE ELEMENT'S OWN LAYOUT IS THE TRUTH, NOT THE CANVAS. A canvas measurement
      // taken before the Arabic face has loaded measures the fallback font, which is
      // narrower, so the first pass concluded the name fitted while the pixels said
      // otherwise - measured at 390: clientWidth 114 against scrollWidth 207, with
      // CSS doing the cut at the far end, where the strength lives. So the overflow
      // test is the element's own scrollWidth, and the fit is re-run once the faces
      // settle.
      const overflows = () => element.scrollWidth > element.clientWidth + 1;
      setShown(
        !overflows() && measure(text) <= width
          ? text
          : strengthAnchoredOneLine(text, width, measure),
      );
    };

    fit();
    // The face arrives after the first paint on a cold load; measuring before it is
    // measuring a font the screen is not using.
    void document.fonts?.ready.then(fit);
    const observer = new ResizeObserver(fit);
    observer.observe(element);
    return () => observer.disconnect();
  }, [text]);

  return (
    // The visible run is one line and may be cut; the full string is the title (for
    // a pointer) and the element's only accessible content (for a reader), so a
    // clamped name is never a name nobody can recover.
    <span className={className} title={text}>
      <span ref={ref} dir="auto" aria-hidden className="block truncate">
        {shown}
      </span>
      <span className="sr-only">{text}</span>
    </span>
  );
}
