import { validatePackText } from './pack-text-contract.mjs';

const fullText = 'x'.repeat(1200) + 'tail beyond the old cap';
const preview = (text, limit, base = 'text') => ({
  [`${base}Prefix`]: text.slice(0, limit),
  [`${base}Length`]: text.length,
  [`${base}Truncated`]: text.length > limit,
});
const complete = {
  bodyText: fullText,
  bodyTextLength: fullText.length,
  bodyTextTruncated: false,
  elements: [preview(fullText, 120)],
  focusOrder: [preview(fullText, 80, 'name')],
  liveRegions: [preview(fullText, 80)],
  duplicates: {
    text: [{ text: fullText, textLength: fullText.length, copies: [] }],
    role: [preview(fullText, 80, 'name')],
  },
  duplicateSample: [preview(fullText, 40, 'className')],
};
const good = validatePackText(complete, fullText);
if (!good.ok) throw new Error(`complete text pack refused: ${good.issues.join('; ')}`);

// The former pack silently cut page text at 1,200 characters. A self-consistent shortened
// length is still wrong when compared against live document.body.innerText.
const oldBody = {
  ...complete,
  bodyText: fullText.slice(0, 1200),
  bodyTextLength: 1200,
  bodyTextTruncated: false,
};
const old = validatePackText(oldBody, fullText);
if (old.ok || !old.issues.includes('bodyText is not the complete live page text')) {
  throw new Error('the body-text guard accepted the old 1,200-character prefix');
}

// The old element field called a 120-character slice `text`. A consumer must reject that ambiguous
// shape, even if the body itself is complete.
const silentElement = { ...complete, elements: [{ text: fullText.slice(0, 120) }] };
const silentResult = validatePackText(silentElement, fullText);
if (silentResult.ok || !silentResult.issues.some((issue) => issue.startsWith('elements[0]'))) {
  throw new Error('the preview guard accepted an element value silently cut at 120 characters');
}

const silentPrefix = {
  ...complete,
  elements: [
    { textPrefix: fullText.slice(0, 120), textLength: fullText.length, textTruncated: false },
  ],
};
const silentPrefixResult = validatePackText(silentPrefix, fullText);
if (
  silentPrefixResult.ok ||
  !silentPrefixResult.issues.some((issue) => issue.includes('unmarked or inconsistent prefix'))
) {
  throw new Error('the preview guard accepted a prefix with a false truncation flag');
}

const cutDuplicate = {
  ...complete,
  duplicates: {
    ...complete.duplicates,
    text: [{ text: fullText.slice(0, 80), textLength: fullText.length, copies: [] }],
  },
};
const duplicateResult = validatePackText(cutDuplicate, fullText);
if (
  duplicateResult.ok ||
  !duplicateResult.issues.includes('duplicates.text[0] is not complete or has no matching length')
) {
  throw new Error('the duplicate-text contract accepted a shortened duplicate string');
}

console.log(
  'pack text contract: complete body and explicit previews pass; old 1,200-body cut, silent 120-element cut, false prefix flag and cut duplicate text all fail',
);
