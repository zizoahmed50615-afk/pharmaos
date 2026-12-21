// The mobile money formatter, and the dashboard card that must use it.
//
// apps/mobile/src/format.ts exists because the dashboard printed `String(card.value)` beside a
// hard-written «ج.م»: the API declares that field `string | number`, so a number arrived with no
// thousands separator and no fixed precision, and a value could read as piastres or as pounds
// depending on the row. `check:money` lists the phone and never fails on it, because the fix was a
// formatter in this app rather than a call in one file - so the allowance is what kept it quiet.
//
// WHY THIS READS THE SOURCE INSTEAD OF CALLING IT. This package has no compiler and no test runner
// beyond Node's own (see tests/i18n.test.mjs, same reason), and src/format.ts is TypeScript. The
// honest cheap check is the one the dictionary already uses: read the file, assert the mechanism
// that makes the money correct, and assert the call site that makes the card use it. A test that
// could run the function would be better; adding a compiler to the phone package to get it is a
// bigger change than the defect.
//
// Run: pnpm --filter @pharmaos/mobile test

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const format = readFileSync(join(here, '..', 'src', 'format.ts'), 'utf8');
const dashboard = readFileSync(join(here, '..', 'app', 'index.tsx'), 'utf8');

test('the app has a money formatter and it is exported', () => {
  assert.match(format, /export function formatMoney\s*\(/, 'formatMoney is not exported');
  assert.match(format, /export function currencySymbol\s*\(/, 'currencySymbol is not exported');
});

test('the formatter fixes two decimals and prints Latin digits, whatever the language', () => {
  // Two decimals is the money rule the web app already applies; a figure printed as "250" or
  // "250.5" on a dashboard card is the same number read three ways.
  assert.match(format, /minimumFractionDigits:\s*2/, 'minimumFractionDigits is not 2');
  assert.match(format, /maximumFractionDigits:\s*2/, 'maximumFractionDigits is not 2');
  // Latin digits inside an isolated run is the app's numeral rule, and the locale tag is what
  // enforces it - dropping it silently follows the device.
  assert.match(
    format,
    /Intl\.NumberFormat\(\s*'en-EG-u-nu-latn'/,
    'the Latin-digit locale is gone',
  );
});

test('a missing amount is not zero', () => {
  assert.match(
    format,
    /amount === null \|\| amount === undefined\)\s*return\s*'—'/,
    'a null amount must print an em dash, not 0.00',
  );
});

test('the dashboard card formats through it', () => {
  // The card is the reason the formatter exists. If this line goes, the card is back to printing
  // the API's raw value and the money gate's allowance becomes a hole again.
  assert.match(
    dashboard,
    /formatMoney\(card\.value/,
    'the dashboard card does not call formatMoney(card.value, ...)',
  );
});
