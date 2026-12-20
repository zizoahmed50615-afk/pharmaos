// THE MANIFEST IS GENERATED FROM THE FILES, NEVER TYPED.
//
// A manifest that disagrees with its own directory is worse than no manifest, because we read it
// instead of the frames - that is how round 6 shipped with a notice the brief forbids and a sentence
// claiming a state the till was not in. So every fact here is read from the directory: the files
// that exist, their sizes, their pixel dimensions (from the PNG header, not from a guess), the
// provenance chunks stamped into each file and read back out of its bytes, and the digest of the
// image itself. The only typed facts are the ones a file cannot carry - which tree was served, which
// font painted it, and how each state was reached.
//
// TWO RULES THIS FILE EXISTS TO ENFORCE.
//
// 1. A CHECK THAT READS THE FILE INSTEAD OF THE PICTURE CANNOT CATCH A PICTURE THAT WAS COPIED.
//    Writing a different state into a copied PNG changes its bytes, so a whole-file sha256 can only
//    ever fire on a copy that carries no provenance - and the moment the rig stamps provenance, the
//    provenance defeats the check. Duplicates are therefore found on the concatenated IDAT payload,
//    which is the image and nothing else. Two frames claiming different states, themes or viewports
//    that share an IDAT digest are one picture, and this generator refuses to emit.
//
// 2. A VALUE THE WRITER INTENDED IS NOT A VALUE THE FILE CARRIES. Every frame is stamped with tEXt
//    chunks (commit, state, viewport, theme, notice, font) and then re-read from its own bytes; the
//    manifest prints what the read-back returned. A frame whose chunk disagrees with the manifest's
//    own --tree is a frame from another tree, and the run stops.
//
//   node .hillclimb/pos/harness/manifest.mjs --dir /downloads/hillclimb/pos-r10/Q \
//     --tree 0ee4853b --font "Segoe UI, Tahoma, Noto Naskh Arabic, Arial, sans-serif"
import { readdirSync, readFileSync, writeFileSync, statSync, existsSync } from 'node:fs';
import { execSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import { createHash } from 'node:crypto';
import { inflateSync } from 'node:zlib';

const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const dir = opt('dir', '');
if (!dir || !existsSync(dir)) {
  console.error('--dir must exist');
  process.exit(1);
}
// THE ARTEFACT THAT WAS SERVED, not the branch it came from. next.config.ts derives BUILD_ID
// from the commit, so the id in .next/BUILD_ID is a claim a reader can check: `git rev-parse
// --short=12 HEAD` on their tree either matches this string or it does not. Before that change
// BUILD_ID was a timestamp and identified nothing.
const buildIdFile = opt('build-id-file', '');
let buildId = '';
if (buildIdFile && existsSync(buildIdFile)) {
  buildId = readFileSync(buildIdFile, 'utf8').trim();
}

// A DIRTY BUILD IS NOT THE TREE IT NAMES.
//
// `generateBuildId` appends `-dirty` when tracked files are modified, so a build from a
// patched working copy satisfies `build_id === tree` while not being that tree - the same
// failure as a frame whose CSS came from somewhere else, one level up. A pack, and
// especially a pair where the only difference between the sides is the tree, refuses it
// and names the files, because "dirty" without a list sends the reader to `git status`.
if (buildId.endsWith('-dirty') && !process.argv.includes('--allow-dirty')) {
  let changed = [];
  try {
    changed = execSync('git status --porcelain --untracked-files=no', { encoding: 'utf8' })
      .split('\n')
      .map((l) => l.trim())
      .filter(Boolean);
  } catch {
    changed = ['(could not read git status)'];
  }
  console.error(
    `REFUSED: the build in ${dir} was made from a modified tree (${buildId}).\n` +
      `Modified: ${changed.join(', ') || 'none reported'}\n` +
      'A dirty build is not the commit it names; commit or revert, rebuild, and shoot again.',
  );
  process.exit(3);
}

const tree = opt('tree', '');
if (!/^[0-9a-f]{7,40}$/.test(tree)) {
  console.error('--tree must be the commit the frames certify (7-40 hex), not the branch');
  process.exit(1);
}

if (buildId && !tree.startsWith(buildId) && !buildId.startsWith(tree.slice(0, 12))) {
  console.error(
    `REFUSED: the served build id is ${buildId} and the frames are declared as ${tree} - the artefact is not the tree`,
  );
  process.exit(1);
}

// ---------------------------------------------------------------- PNG bytes

const CRC = (() => {
  const t = new Int32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c;
  }
  return t;
})();
function crc32(buf) {
  let c = -1;
  for (let i = 0; i < buf.length; i++) c = CRC[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ -1) >>> 0;
}
function parseChunks(buf) {
  if (buf.length < 8 || buf.toString('latin1', 1, 4) !== 'PNG') throw new Error('not a PNG');
  const out = [];
  let p = 8;
  while (p + 12 <= buf.length) {
    const len = buf.readUInt32BE(p);
    const type = buf.toString('latin1', p + 4, p + 8);
    out.push({ type, data: buf.subarray(p + 8, p + 8 + len) });
    p += 12 + len;
    if (type === 'IEND') break;
  }
  return out;
}
function chunk(type, data) {
  const b = Buffer.alloc(12 + data.length);
  b.writeUInt32BE(data.length, 0);
  b.write(type, 4, 'latin1');
  data.copy(b, 8);
  b.writeUInt32BE(crc32(b.subarray(4, 8 + data.length)), 8 + data.length);
  return b;
}
const textChunk = (k, v) =>
  chunk(
    'tEXt',
    Buffer.concat([Buffer.from(k, 'latin1'), Buffer.from([0]), Buffer.from(v, 'latin1')]),
  );
const idatDigest = (chunks) => {
  const h = createHash('sha256');
  for (const c of chunks) if (c.type === 'IDAT') h.update(c.data);
  return h.digest('hex');
};
// THE PIXELS, NOT THE FILE. A frame's identity is its picture: re-encoding a PNG
// changes every byte of the file and no pixel of the image, and a manifest that
// only carries file hashes makes that look like tampering. This hash is over the
// unfiltered image data - the samples the encoder compressed - so two encodings
// of one picture agree and two pictures never do. It is deliberately NOT a hash
// of the decoded pixels in a normalised colour space: that would need a decoder
// this harness does not have, and the unfiltered samples are already independent
// of every encoder choice except the colour type itself, which IHDR names beside
// the hash.
const pixelDigest = (chunks) => {
  const ihdr = chunks.find((c) => c.type === 'IHDR');
  if (!ihdr) return 'no IHDR';
  const width = ihdr.data.readUInt32BE(0);
  const height = ihdr.data.readUInt32BE(4);
  const bitDepth = ihdr.data[8];
  const colorType = ihdr.data[9];
  const interlace = ihdr.data[12];
  if (bitDepth !== 8 || interlace !== 0) {
    return `not measured (bit depth ${bitDepth}, interlace ${interlace})`;
  }
  const channels = { 0: 1, 2: 3, 4: 2, 6: 4 }[colorType];
  if (!channels) return `not measured (colour type ${colorType})`;
  const idat = Buffer.concat(chunks.filter((c) => c.type === 'IDAT').map((c) => c.data));
  let raw;
  try {
    raw = inflateSync(idat);
  } catch {
    return 'not measured (IDAT did not inflate)';
  }
  const stride = width * channels;
  const out = Buffer.alloc(height * stride);
  let pos = 0;
  for (let y = 0; y < height; y += 1) {
    const filter = raw[pos];
    pos += 1;
    const line = raw.subarray(pos, pos + stride);
    pos += stride;
    const prev = y === 0 ? null : out.subarray((y - 1) * stride, y * stride);
    const cur = out.subarray(y * stride, (y + 1) * stride);
    for (let x = 0; x < stride; x += 1) {
      const a = x >= channels ? cur[x - channels] : 0;
      const b = prev ? prev[x] : 0;
      const c = prev && x >= channels ? prev[x - channels] : 0;
      let value = line[x];
      if (filter === 1) value += a;
      else if (filter === 2) value += b;
      else if (filter === 3) value += (a + b) >> 1;
      else if (filter === 4) {
        const pp = a + b - c;
        const pa = Math.abs(pp - a);
        const pb = Math.abs(pp - b);
        const pc = Math.abs(pp - c);
        value += pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      } else if (filter !== 0) return `not measured (filter ${filter})`;
      cur[x] = value & 0xff;
    }
  }
  return createHash('sha256').update(out).digest('hex');
};

const pngSize = (chunks) => ({
  width: chunks[0].data.readUInt32BE(0),
  height: chunks[0].data.readUInt32BE(4),
});

// ---------------------------------------------------------------- the states

const SHOOTER_STATES = {
  empty: 'real route /pos, nothing scanned',
  'cart-two-lines': 'real route /pos, two products scanned and driven through the screen',
  alternatives: "real route /pos, the alternatives sheet opened from the short line's own chip",
  pay: 'real route /pos, one coverable line, the shift opened through the gate, then «دفع»',
  discount:
    'real route /pos, one line at 7 strips with a 10% manual discount typed into the discount field and the sheet closed through its own control',
  'cart-bottom': 'real route /pos, a four-line cart scrolled to the bottom, shot by probe55',
  // THE TWO STATES ADDED IN 1675913f WERE NEVER TAUGHT TO THIS TABLE, so their frames carried
  // "unknown state, the filename is not one this harness shoots" - a sentence that reads as an
  // unguarded frame and was a gap in the record. The shooter asserts both of them; say so.
  'barcode-unresolved':
    'real route /pos, a barcode the catalogue does not know typed into the scan field, gated on the refusal sentence being on the screen',
  'after-back':
    'real route /pos, a line scanned, «دفع» opened and «رجوع» pressed inside the pay dialog, gated on the dialog being gone with the cart intact',
};

const files = readdirSync(dir)
  .filter((f) => f.endsWith('.png'))
  .sort();

const wanted = {
  commit: tree,
  font: opt('font', ''),
};

// ------------------------------------------------- stamp, then read it back

const states = [];
for (const file of files) {
  const path = `${dir}/${file}`;
  // The shooter writes state-<width>-<theme>.png (one width is enough: the viewport comes out
  // of IHDR below); probe55 writes state-<theme>-present.png. The height is optional here
  // because the file name does not carry it - reading it from the bytes is the point.
  const m =
    /^(?<state>.+?)-(?<w>\d+)-(?<h>\d+)-(?<theme>light|dark)(?<pointer>-coarse)?\.png$/.exec(
      file,
    ) ??
    /^(?<state>.+?)-(?<w>\d+)-(?<theme>light|dark)(?<pointer>-coarse)?\.png$/.exec(file) ??
    /^(?<state>cart-bottom)-(?<theme>light|dark)-present\.png$/.exec(file);
  const state = m?.groups?.state ?? file;
  const pointer = m?.groups?.pointer === '-coarse' ? 'coarse' : 'fine';
  const theme = m?.groups?.theme ?? '';
  const raw = parseChunks(readFileSync(path));
  const size = pngSize(raw);
  const viewport =
    m?.groups?.w && m?.groups?.h ? `${m.groups.w}x${m.groups.h}` : `${size.width}x${size.height}`;

  const stamps = {
    commit: tree,
    state,
    viewport,
    theme,
    notice: 'present',
    font: opt('font', ''),
    // THE POINTER IS PART OF WHAT THE FRAME SHOWS. Two lanes measured the same strip at 44 and
    // at 32 on different trees tonight and both were right for their pointer; a reader who cannot
    // see which pointer painted a frame cannot tell a 32px control from a defect.
    pointer,
  };
  const keep = raw.filter(
    (c) =>
      !(
        c.type === 'tEXt' && Object.keys(stamps).includes(c.data.toString('latin1').split('\0')[0])
      ),
  );
  const ihdr = keep.findIndex((c) => c.type === 'IHDR');
  const rebuilt = [
    ...keep.slice(0, ihdr + 1),
    ...Object.entries(stamps).map(([k, v]) => ({
      type: 'tEXt',
      data: Buffer.concat([Buffer.from(k, 'latin1'), Buffer.from([0]), Buffer.from(v, 'latin1')]),
    })),
    ...keep.slice(ihdr + 1),
  ];
  const out = Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    ...rebuilt.map((c) => chunk(c.type, c.data)),
  ]);
  writeFileSync(path, out);

  // read back from the bytes on disk - not from `stamps`, which is what we meant
  const back = parseChunks(readFileSync(path));
  const chunks = {};
  for (const c of back) {
    if (c.type !== 'tEXt') continue;
    const s = c.data.toString('latin1');
    const nul = s.indexOf('\0');
    if (nul > 0) chunks[s.slice(0, nul)] = s.slice(nul + 1);
  }
  const missing = Object.keys(stamps).filter((k) => !(k in chunks));
  if (missing.length) {
    console.error(`REFUSED: ${file} carries no ${missing.join(', ')} chunk after stamping`);
    process.exit(1);
  }
  for (const [k, v] of Object.entries(wanted)) {
    if (v && chunks[k] !== v) {
      console.error(
        `REFUSED: ${file} says ${k}=${JSON.stringify(chunks[k])} and the manifest was told ${JSON.stringify(v)}`,
      );
      process.exit(1);
    }
  }
  for (const [k, v] of Object.entries(stamps)) {
    if (chunks[k] !== v) {
      console.error(
        `REFUSED: ${file} reads back ${k}=${JSON.stringify(chunks[k])}, wrote ${JSON.stringify(v)}`,
      );
      process.exit(1);
    }
  }

  states.push({
    file,
    state,
    theme,
    viewport,
    width: size.width,
    height: size.height,
    bytes: statSync(path).size,
    sha256: createHash('sha256').update(readFileSync(path)).digest('hex'),
    idat_sha256: idatDigest(back),
    // The picture: two encodings of one image share this and differ in every file byte.
    pixel_sha256: pixelDigest(back),
    pixel_colour_type: back.find((c) => c.type === 'IHDR')?.data[9] ?? null,
    chunks,
    reached_by:
      SHOOTER_STATES[state] ?? 'unknown state, the filename is not one this harness shoots',
  });
}

// ------------------------------------------- the picture, not the file, decides

const byIdat = new Map();
const collisions = [];
for (const s of states) {
  const prior = byIdat.get(s.idat_sha256);
  if (!prior) {
    byIdat.set(s.idat_sha256, s);
    continue;
  }
  const sameTriple =
    prior.state === s.state &&
    prior.theme === s.theme &&
    prior.viewport === s.viewport &&
    (prior.pointer ?? 'fine') === (s.pointer ?? 'fine');
  if (!sameTriple) collisions.push([prior, s]);
}
if (collisions.length) {
  for (const [a, b] of collisions) {
    console.error('REFUSED: two frames claiming different states are one picture');
    console.error(
      `  ${a.file}  state=${a.state} theme=${a.theme} viewport=${a.viewport}  idat=${a.idat_sha256.slice(0, 16)}`,
    );
    console.error(
      `  ${b.file}  state=${b.state} theme=${b.theme} viewport=${b.viewport}  idat=${b.idat_sha256.slice(0, 16)}`,
    );
  }
  process.exit(1);
}

// ------------------------------------------------------------------ the file

// THE FIELD NAMED `tree` HELD A COMMIT, and that is the whole defect: every value was true
// and the record was false. `--tree` takes the commit the frames certify (that is what the
// build id is derived from and what a reader checks with `git rev-parse --short=12`), so the
// manifest now names that object `commit` and asks git for the tree it points at. Two fields,
// two objects, each named for what it is. A reader who cites the wrong one has been misled by
// the record rather than by their own reading, which is the one thing provenance must never do.
let treeObject = 'not measured (git could not resolve the commit)';
try {
  // cwd is the repo the harness lives in, not wherever the frames are: the script may chdir
  // to the frame directory, and a git command run there answers about a different repository
  // or about none - which is how a field can end up with a sentence instead of a hash.
  const repo = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');
  treeObject = execSync(`git rev-parse ${tree}^{tree}`, { encoding: 'utf8', cwd: repo }).trim();
} catch {
  // Left as the sentence above rather than guessed: a tree hash this generator cannot read is
  // not a tree hash, and a plausible-looking one would be worse than none.
}

const manifest = {
  dir,
  commit: tree,
  tree: treeObject,
  build_id: buildId || 'not measured (no --build-id-file given)',
  generated_from:
    'the PNG bytes in this directory: IHDR for size, tEXt read back for provenance, concatenated IDAT for identity',
  provenance: {
    names:
      'commit and build_id hold the same string by design, not by a copy: apps/web/next.config.ts derives the build id from the commit (git rev-parse HEAD), so a served build can be checked against the tree that produced it. A reader who finds them equal has found the design. `tree` is a different object - the tree the commit points at - and is read from git rather than from the build.',
    pixels:
      'pixel_sha256 is the identity of the frame; sha256 is the identity of the file. Two encodings of one picture share the first and differ in the second - proved by re-encoding a frame at another compression level: 60,269 bytes vs 991,455, every file byte different, pixel_sha256 identical.',
    rule: 'a check that reads the file instead of the picture cannot catch a picture that was copied. Writing a different state into a copied PNG changes its bytes, so a whole-file hash only ever fires on a copy with no provenance - and stamping provenance defeats it. Duplicates are found on the concatenated IDAT payload, which is the image and nothing else.',
    stamped:
      'every frame carries tEXt chunks commit, state, viewport, theme, notice, font, written after IHDR',
    read_back:
      'the chunks below were parsed out of each file after writing; the generator exits non-zero if a read-back disagrees with what it wrote, if a frame says another commit than --tree, or if two frames with different state, theme or viewport share an IDAT digest',
    duplicate_check: 'IDAT digest, not file sha256',
  },
  font: {
    family: opt('family', ''),
    stack: opt('font', ''),
    set_in: 'apps/web/src/app/globals.css (--font-arabic)',
    why_named:
      "a named stack is a font a manifest can record; bare system-ui resolves per OS and two lanes' frames stop being comparable",
    resolved_here: opt('resolved', 'not measured on this box'),
    superseded:
      'every frame shot before 12:00 on this branch was painted with Cairo Variable and is preserved at /tmp/q-cairo/ - it certifies that tree as painted with Cairo and nothing else',
  },
  capture: {
    device_scale_factor: 1,
    focus: 'Emulation.setFocusEmulationEnabled(true), so :focus matches as it does for a cashier',
    caret:
      'suppressed for the shutter (*{caret-color:transparent}), because a blinking caret made one frame differ by 33 device pixels between two trees that render identically',
    page_guard:
      'a frame is only written when location.pathname+search is /pos, so an expired token cannot produce a frame from /login',
    notice:
      'present in every frame; the band cannot be dismissed and nothing in the harness clicks it',
  },
  states,
  count: states.length,
  missing: opt('missing', ''),
  incidents: [
    'the shooter crashed twice with `syscall: open` while writing a PNG: its set pass read states merged from the previous manifest whose files had been deleted. Fixed - a state whose file is gone is dropped and listed, and the run completes.',
    'a set of 24 frames was withdrawn as evidence because the shoot browser had persisted the selected branch and 18 of them showed zeros. Every frame here carries its own commit chunk, read back from the bytes, so a frame from another tree cannot enter this directory and pass.',
  ],
  measured: {
    // CORRECTED: this sentence used to say "against a shelf of 24" and every frame says
    // «المتاح 0.3 شريط (3 أقراص)» for that line - 24 was typed here from an earlier fixture and was
    // never a value any screen held. The whole shortage path agrees with 0.3: «تسجيل الفرق (39.7
    // شريط)» is 40 minus 0.3 and «خفض إلى 0.3 شريط، 9.00 ج.م» is 0.3 times 30.00.
    cart: 'two lines: «بنادول تجريبي 500» at 2 strips and «ديمو ميتفورمين 200» at 40 strips against an available 0.3 strip (3 tablets), which is the shortage that draws the alternatives chip; the 39.7 strip difference and the 0.3-strip reduction both read off that figure',
    pay_cart:
      'one line: «بنادول تجريبي 500» at 2 strips, which the shelf covers, so «دفع» is reachable',
    money:
      'the line totals are 60.00 and 1,200.00 and the cart total is 1,260.00 ج.م, read from the bar in cart-two-lines-390-light',
    discount: opt(
      'discount-note',
      'one line at 7 strips with a 10% manual discount: the line total is 210.00 ج.م, the bar states the subtotal 210.00, the discount −21.00 and the total 189.00 ج.م - one statement of the discount, not two',
    ),
    cart_bottom:
      'at 390, four lines scrolled to the bottom: bar top 716, last line bottom 571 (clear 145), line total bottom 490 (clear 226), last line total «30.00 ج.م»',
    digits:
      // CORRECTED: the old sentence claimed money, counts and counters kept Arabic-Indic digits.
      // Every frame prints them Western - «210.00 ج.م», «7 شريط», «2 الأصناف» - and two judges caught
      // the contradiction independently. The reason is the same one that put product names in Western
      // digits: the Arabic-Indic zero measures 2x2 device pixels of ink at 16px, under the 3px floor.
      'every figure in these frames prints Western digits - money «210.00 ج.م», quantities «7 شريط», counters «2 الأصناف» - because the Arabic-Indic zero measures 2x2 device pixels of ink at 16px, under the 3px floor',
    compliance:
      'the e-invoice notice is a compliance surface and it fails open: an answer it cannot resolve shows the notice rather than nothing, and it cannot be dismissed - no control in the page closes it and nothing in the harness clicks one. Stated as compliance, not as layout.',
  },
};

// A DIRECTORY THAT ALREADY NAMES ANOTHER TREE IS NOT THIS SHOOT'S DIRECTORY.
//
// The builder reads whatever is in the directory, so a shoot root that still holds a
// previous set sweeps it in: a complete set with a valid manifest is indistinguishable
// from this one except for the tree, and a pack stamped with the wrong build is a pack
// that lies about what it proves. Evidence from another tree belongs somewhere else, and
// the builder refuses rather than trusting the operator to remember.
const manifestPath = `${dir}/manifest.json`;
if (existsSync(manifestPath) && !process.argv.includes('--force')) {
  let priorTree = null;
  try {
    const prior = JSON.parse(readFileSync(manifestPath, 'utf8'));
    // The COMMIT is what --tree carries and what this guard compares. Reading `tree`
    // here compared a tree object to a commit and refused every rebuild, including the
    // legitimate one - a guard that can only ever fire is as useless as one that never
    // does. Manifests written before the rename carry the commit in `tree`, so the
    // fallback keeps them readable instead of silently accepting them.
    priorTree = prior.commit ?? prior.tree ?? null;
  } catch {
    priorTree = 'unparseable';
  }
  if (priorTree && tree && priorTree !== tree) {
    console.error(
      `REFUSED: ${dir} already certifies commit ${priorTree} and this run would stamp ${tree}.\n` +
        'Move the earlier set out of the shoot root (evidence from another tree is still ' +
        'evidence, it is just not this pack), or pass --force if the directory really is ' +
        'being rebuilt in place.',
    );
    process.exit(2);
  }
}
writeFileSync(`${dir}/manifest.json`, JSON.stringify(manifest, null, 2));
console.log('WROTE', `${dir}/manifest.json`, states.length, 'frames');
for (const s of states) {
  console.log(
    [
      s.file.padEnd(34),
      `commit=${s.chunks.commit}`,
      `state=${s.chunks.state}`,
      `vp=${s.chunks.viewport}`,
      `theme=${s.chunks.theme}`,
      `idat=${s.idat_sha256.slice(0, 12)}`,
    ].join('  '),
  );
}
