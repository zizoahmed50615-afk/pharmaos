// THE FACE A RENDERED GATE MEASURED, AND THE REFUSAL WHEN THERE ISN'T ONE.
//
// WHY THIS EXISTS. The product declared 'Noto Naskh Arabic' in --font-arabic and loaded nothing, so the
// same screen rendered in three faces: Noto Naskh on the build box (installed), a DejaVu fallback on the
// runner (not installed), Segoe UI on a pharmacy's Windows. check:x-scroll reported the same two rows
// clean on the build box and red on the runner for the same sha, and neither run was lying - they were
// measuring different products. A layout number without a face is a number about an unknown machine,
// which is the same class as a verdict that changes with the clock.
//
// THE PRODUCT NOW SHIPS THE FACE (public/fonts, pinned first in the stack) and harness/render.mjs inlines
// it, so a capture carries the product's own font rather than the machine's. This module is the second
// belt: every rendered gate that measures text asks this question first, prints the face it measured in
// its own output, and REFUSES TO JUDGE (exit 78, "NOT MEASURED") when the face is not there - because a
// gate that quietly measures a fallback is a gate reporting on a subject it was not asked about.

export const PRODUCT_FACE = 'Noto Naskh Arabic';

/** Evaluated inside the page: is the product's face present, and what is the body actually set in? */
export const FACE_EXPR = `(() => {
  // SYNCHRONOUS ON PURPOSE. The first version awaited document.fonts.ready, and in a gate that evaluates
  // through a session where that promise never settles the answer was nothing at all - the guard then
  // refused a page that was perfectly fine. document.fonts.check() already answers for a face the document
  // has loaded, and the body's computed family says whether it is the one in use.
  const family = getComputedStyle(document.body).fontFamily;
  const first = (family.split(',')[0] || '').trim().replace(/^["']|["']$/g, '');
  return JSON.stringify({
    face: ${JSON.stringify(PRODUCT_FACE)},
    // AVAILABLE IS NOT USED. Asking document.fonts.check() alone passed a page whose body was set in
    // DejaVu Sans, because the face was merely present in the document.
    loaded: document.fonts.check('16px "Noto Naskh Arabic"') && first === ${JSON.stringify(PRODUCT_FACE)},
    first,
    count: document.fonts.size,
    family,
  });
})()`;

/** One line, for the gate's own output: the face is named the way the clock job names its hour. */
export function faceSentence(facts) {
  if (!facts) return `face: NOT REPORTED - the page did not answer the font question`;
  return `face: ${facts.face} ${facts.loaded ? 'loaded' : 'NOT IN USE'} (body set in ${facts.family}, ${facts.count} face(s) in the document)`;
}

/**
 * Ask the page, print the answer, and stop the gate when the face is missing.
 * `evaluate` is the gate's own Runtime.evaluate call, so this adds no second CDP connection.
 */
export async function requireProductFace(evaluate, gate) {
  // A PAGE THAT DOES NOT ANSWER IS NOT A PASS. The first version took the first answer and crashed on an
  // empty one (check-target-size evaluates before the page has painted its body), so an unanswered question
  // surfaced as a TypeError rather than as a refusal. Three tries, then the refusal.
  let raw = '';
  for (let attempt = 0; attempt < 3 && !raw; attempt += 1) {
    try {
      raw = (await evaluate(FACE_EXPR)) ?? '';
    } catch {
      raw = '';
    }
    if (!raw) await new Promise((r) => setTimeout(r, 400));
  }
  let facts = null;
  try {
    facts = JSON.parse(raw);
  } catch {
    facts = null;
  }
  const sentence = faceSentence(facts);
  if (!facts || facts.loaded !== true) {
    console.error(
      `NOT MEASURED  ${gate}: ${sentence}. The product ships ${PRODUCT_FACE} and this page is rendering something else, so any layout number here would be about a machine rather than about the product. Nothing was measured, so this is not a pass - rebuild the pack with render.mjs, which inlines public/fonts, or install the face on this machine.`,
    );
    process.exit(78);
  }
  return sentence;
}
