// DOES THIS ROUTE PRINT ANYTHING?
//
// The print block in globals.css hides `body *` and un-hides only `.receipt-print` and
// `.till-z-print`. Every other screen therefore prints a blank sheet, and nothing in the product
// says so - the printer takes the page and the page is white. This walks the harness's own page
// list under print media and records, for each one, whether anything survived.
//
// The page list is read from harness/entry.tsx rather than written down here: a copy would drift
// from the map the harness actually serves, and an inventory of a stale list is an inventory of
// nothing.
//
//   node harness/print-inventory.mjs home,reports,audit      # a few, by name
//   node harness/print-inventory.mjs --all                    # every page the harness serves
//
// One JSON line per page is appended to <pack>/results.jsonl so a long inventory can be run in
// chunks and merged afterwards.
import { appendFileSync, mkdirSync, readFileSync } from 'node:fs';
import { OUT, shootPrintMedia } from './print-media.mjs';

const PACK = process.env.HARNESS_PRINT_PACK ?? '/downloads/print-inventory';

function harnessPages() {
  const source = readFileSync(new URL('./entry.tsx', import.meta.url), 'utf8').split('\n');
  const start = source.findIndex((line) => line.startsWith('const PAGES'));
  const names = [];
  for (const line of source.slice(start + 1)) {
    if (line.startsWith('};')) break;
    const match = /^\s*'?([a-zA-Z0-9-]+)'?:\s*\(\)\s*=>/.exec(line);
    if (match) names.push(match[1]);
  }
  return names;
}

const args = process.argv.slice(2);
const all = args.includes('--all');
const named = args.filter((a) => !a.startsWith('--')).join(',').split(',').filter(Boolean);
const pages = all ? harnessPages() : named;
if (pages.length === 0) {
  console.log('print-inventory: name at least one page, or pass --all');
  process.exit(2);
}

mkdirSync(PACK, { recursive: true });
let printed = 0;
let blank = 0;

for (const page of pages) {
  const url = `file://${OUT}/page.html?theme=light&page=${encodeURIComponent(page)}`;
  let facts;
  try {
    facts = await shootPrintMedia({ url, png: `${PACK}/${page}-print-1440.png` });
  } catch (error) {
    console.log(`${page.padEnd(18)} ERROR ${String(error).slice(0, 90)}`);
    continue;
  }
  const survived = facts.text > 0;
  if (survived) printed += 1;
  else blank += 1;
  console.log(
    `${page.padEnd(18)} ${survived ? 'PRINTS ' : 'BLANK  '} text=${String(facts.text).padStart(5)} ` +
      `page=${facts.width}x${facts.height} receipt=${facts.receipt} tillz=${facts.tillz} ` +
      `print=${facts.print}`,
  );
  appendFileSync(`${PACK}/results.jsonl`, `${JSON.stringify({ page, ...facts })}\n`);
}

console.log(
  `\nprint-inventory: ${pages.length} page(s), ${printed} printed something, ${blank} printed a blank sheet`,
);
