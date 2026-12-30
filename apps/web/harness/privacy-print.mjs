// WHAT COMES OUT OF A PRINTER WHEN A PHARMACIST PRINTS A PRIVACY RECORD.
//
// Every frame this harness had ever shot of /privacy was a screen frame. `PRINT_ONLY` in
// print-only.mjs names the pages whose content lives on paper (receipt, rxprint, zreport) and puts
// print media on for them; /privacy is not among them, so the media query had never been applied to
// it and nobody had seen the sheet. A privacy record is a thing a person may ask for on paper.
//
// Measured on the first run: print media applied, and the sheet was blank - `body *` is hidden and
// only `.receipt-print` / `.till-z-print` are un-hidden. The instrument is print-media.mjs, shared
// with print-inventory.mjs so the same check can be pointed at any route.
import { STATES } from './states.mjs';
import { OUT, shootPrintMedia } from './print-media.mjs';

const PACK = process.env.HARNESS_PRINT_PACK ?? '/downloads/privacy-print';

const SHOTS = [
  // A4 AT 96DPI IS THE PAGE BOX A PRINTER USES. A 1440 capture is not a paper width, and a
  // sheet measured at 1440 says nothing about what comes out of an office printer.
  { name: 'access-a4', state: 'PR2access', width: 794, height: 1123 },
  { name: 'access-narrow', state: 'PR2access', width: 390, height: 844 },
];

function url(state) {
  const s = STATES[state];
  const params = new URLSearchParams({ theme: 'light', page: s.page });
  if (s.router) params.set('router', '1');
  if (s.route) params.set('route', s.route);
  if (s.role) params.set('role', s.role);
  if (s.id) params.set('id', s.id);
  if (s.tab) params.set('tab', s.tab);
  return `file://${OUT}/page.html?${params.toString()}`;
}

for (const shot of SHOTS) {
  const facts = await shootPrintMedia({
    url: url(shot.state),
    width: shot.width,
    height: shot.height,
    png: `${PACK}/${shot.name}-print-${shot.width}.png`,
  });
  console.log(
    `${shot.name} ${shot.width}: print=${facts.print} page=${facts.width}x${facts.height} ` +
      `text=${facts.text} privacy=${facts.privacy} -> ${facts.png}`,
  );
}
