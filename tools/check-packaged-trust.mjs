/**
 * P5-M5, AS CODE: a build that cannot verify a single licence is not shippable.
 *
 * apps/api/src/pharmaos_api/licensing/vendor_key.py says, in a docstring, "the packaging gate (P5-M5)
 * refuses to ship a build whose map is empty". Until 22 Dec 2026 that mechanism did not exist: the only
 * check nearby is check-rehearsal-key.mjs, which judges the SOURCE tree and explicitly accepts an empty
 * map as the correct pre-launch state. A sentence that reads like a guarantee, next to a check that would
 * be cited as it, is worse than no sentence.
 *
 * WHAT THIS IS FOR: the publish path. Building an installer for a rehearsal is not shipping, so this is
 * not wired into the build job - it is the gate a release step must run against the tree or the artifact
 * it is about to publish. Running it on this tree today exits 1, and that is the correct answer: the
 * vendor keypair does not exist yet.
 *
 * Usage:
 *   node tools/check-packaged-trust.mjs                 # this tree
 *   node tools/check-packaged-trust.mjs --file <path>   # another checkout's vendor_key.py
 *   node tools/check-packaged-trust.mjs --plant         # prove it fails an empty map and passes a baked one
 */
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const VENDOR = 'apps/api/src/pharmaos_api/licensing/vendor_key.py';

/** The map and the kid, read the way the runtime reads them: the dict literal and VENDOR_KID. */
function trustSet(text) {
  const kidMatch = /^VENDOR_KID\s*=\s*"([0-9a-f]{8})?"/m.exec(text);
  const kid = kidMatch ? (kidMatch[1] ?? '') : '';
  const start = text.indexOf('VENDOR_LICENSE_PUBLIC_KEYS');
  if (start === -1) return { kid, kids: [], found: false };
  const open = text.indexOf('{', start);
  const close = text.indexOf('\n}', open);
  const body = open === -1 || close === -1 ? '' : text.slice(open + 1, close);
  // A kid is a quoted eight-hex key at the start of a dict entry.
  const kids = [...body.matchAll(/"([0-9a-f]{8})"\s*:/g)].map((m) => m[1]);
  return { kid, kids: [...new Set(kids)], found: true };
}

function judge(label, text) {
  const { kid, kids, found } = trustSet(text);
  if (!found) {
    console.error(`FAIL  ${label}: no VENDOR_LICENSE_PUBLIC_KEYS in the file - this is not a licence-bearing build`);
    return 1;
  }
  if (kids.length === 0) {
    console.error(
      `FAIL  ${label}: the trust set is empty, so this build can verify no licence at all. Generating the`,
    );
    console.error(
      '      vendor keypair and baking its public half is what makes a build shippable; an empty map is',
    );
    console.error('      the pre-launch state, and shipping it is the failure this gate exists to stop.');
    return 1;
  }
  if (!kid) {
    console.error(
      `FAIL  ${label}: the trust set carries ${kids.join(', ')} but VENDOR_KID is empty, so the production`,
    );
    console.error('      assertion has no kid to name and every start refuses.');
    return 1;
  }
  if (kids.length !== 1 || kids[0] !== kid) {
    console.error(
      `FAIL  ${label}: the trust set carries ${kids.join(', ')} and VENDOR_KID names ${kid}. One kid, named.`,
    );
    return 1;
  }
  console.log(`PASS  ${label}: one trusted key (${kid}), the kid the build names`);
  return 0;
}

function plant() {
  const dir = mkdtempSync(join(tmpdir(), 'packaged-trust-'));
  try {
    const empty = join(dir, 'empty.py');
    writeFileSync(empty, 'VENDOR_LICENSE_PUBLIC_KEYS: dict[str, str | None] = {\n}\nVENDOR_KID = ""\n');
    const baked = join(dir, 'baked.py');
    writeFileSync(
      baked,
      'VENDOR_LICENSE_PUBLIC_KEYS: dict[str, str | None] = {\n    "a1b2c3d4": """-----BEGIN PUBLIC KEY-----\\nX\\n-----END PUBLIC KEY-----""",\n}\nVENDOR_KID = "a1b2c3d4"\n',
    );
    const unnamed = join(dir, 'unnamed.py');
    writeFileSync(
      unnamed,
      'VENDOR_LICENSE_PUBLIC_KEYS: dict[str, str | None] = {\n    "a1b2c3d4": "x",\n}\nVENDOR_KID = ""\n',
    );
    const emptyRc = judge('plant(empty)', readFileSync(empty, 'utf8'));
    const bakedRc = judge('plant(baked)', readFileSync(baked, 'utf8'));
    const unnamedRc = judge('plant(unnamed)', readFileSync(unnamed, 'utf8'));
    const ok = emptyRc === 1 && bakedRc === 0 && unnamedRc === 1;
    console.log(
      `${ok ? 'SELF-TEST PASS' : 'SELF-TEST FAIL'}  an empty map is refused (${emptyRc === 1 ? 'yes' : 'NO'}), ` +
        `a baked kid passes (${bakedRc === 0 ? 'yes' : 'NO'}), a set with no named kid is refused (${unnamedRc === 1 ? 'yes' : 'NO'})`,
    );
    return ok ? 0 : 1;
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

const argv = process.argv.slice(2);
if (argv.includes('--plant')) process.exit(plant());
const at = argv.indexOf('--file');
const path = at === -1 ? VENDOR : argv[at + 1];
process.exit(judge(path, readFileSync(path, 'utf8')));
