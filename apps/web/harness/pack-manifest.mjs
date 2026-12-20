// The manifest a capture pack carries, generated rather than written by hand.
//
// A pack is only worth what it claims, and the claims that matter are the ones that change
// under you: the sha, the build id, how the frames were captured, which gates were green at
// that moment, and the ROLE each frame was captured as. Two of those were learned the hard
// way tonight - a frame from an admin session does not describe a cashier's screen, and a
// tree can be green on twelve gates while failing the one nobody ran.
//
// Usage, from apps/web (where .next lives):
//   node harness/pack-manifest.mjs --dir /downloads --tag inventory-rounds \
//     --roles roles.json --gates "i18n,design,colour,money" [--mode "headed (xvfb)"]
//
// roles.json is {"<frame filename>": "<role>", ...}; a frame with no entry is reported as
// "unstated" rather than assumed to be admin, because that assumption is the defect.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';

const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const dir = opt('dir', '/downloads');
const tag = opt('tag', 'pack');
const rolesPath = opt('roles', '');
const gatesFile = opt('gates-file', '/tmp/gates.json');
const mode = opt('mode', process.env.REAL_HEADED === '0' ? 'headless' : 'headed (xvfb)');
// The runtime config is a fact about what the frames describe, exactly like the role: a pack shot
// under the development config is evidence about the screens and is NOT a production boot. No
// default - an unstated config prints NOT STATED rather than being assumed to be production.
const runtime = opt('runtime', '');

const run = (cmd, args) => {
  // stderr is captured too: a gate that fails usually says why on stderr, and a manifest that
  // reports the last line of stdout instead would quote the sentence that says "as required".
  try {
    return { ok: true, out: execFileSync(cmd, args, { encoding: 'utf8', stdio: 'pipe' }).trim() };
  } catch (e) {
    const both = `${e.stdout || ''}\n${e.stderr || ''}`;
    const verdict = both.split('\n').find((l) => /^(FAIL|PASS)\b/.test(l.trim()));
    return { ok: false, out: (verdict || both).trim().split('\n')[0] || 'failed' };
  }
};

const root = run('git', ['rev-parse', '--show-toplevel']).out || process.cwd();
const sha = run('git', ['rev-parse', '--short', 'HEAD']);
const branch = run('git', ['rev-parse', '--abbrev-ref', 'HEAD']);
const dirty = run('git', ['status', '--porcelain']);
const buildIdPath = path.join(process.cwd(), '.next', 'BUILD_ID');
const buildId = existsSync(buildIdPath) ? readFileSync(buildIdPath, 'utf8').trim() : '(no .next/BUILD_ID)';

// The guard that already existed, and that nobody had run on the fold.
const keyGuard = run('node', [path.join(root, 'tools/design-rules/check-rehearsal-key.mjs')]);

const roles = rolesPath && existsSync(rolesPath) ? JSON.parse(readFileSync(rolesPath, 'utf8')) : {};
const frames = existsSync(dir)
  ? readdirSync(dir).filter((f) => f.endsWith('.png') && f.includes(tag)).sort()
  : [];

const lines = [];
lines.push(`# Pack manifest - ${tag}`);
lines.push('');
lines.push('| field | value |');
lines.push('|---|---|');
// Untracked capture scripts are not a modified tree, and saying DIRTY for them would cry wolf on
// every pack. Modified tracked files are a different matter and are named individually.
const dirtyLines = dirty.out ? dirty.out.split('\n').filter(Boolean) : [];
const modified = dirtyLines.filter((l) => !l.startsWith('??'));
const untracked = dirtyLines.filter((l) => l.startsWith('??'));
const treeState = modified.length
  ? `MODIFIED: ${modified.map((l) => l.slice(3)).join(', ')}`
  : untracked.length
    ? `clean, ${untracked.length} untracked capture script(s) - no tracked file modified`
    : 'clean';
lines.push(`| sha | \`${sha.out}\` (${branch.out === 'HEAD' ? 'detached' : branch.out}) - ${treeState} |`);
lines.push(`| build id | \`${buildId}\` |`);
lines.push(`| capture mode | ${mode} |`);
lines.push(`| runtime config | ${runtime || 'NOT STATED - do not assume production'} |`);
// Gates are READ, never accepted as a parameter: a manifest that echoes what its author typed
// says whatever the author believed. No artifact means NOT RUN, and an artifact from another
// sha means the pack is refused, because a gate result from a different tree is the "measuring
// the wrong tree" failure in one line.
let gateBlock = '';
let gateRefusal = '';
if (!existsSync(gatesFile)) {
  gateBlock = '| gates | NOT RUN - no gate artifact at capture time |';
} else {
  const g = JSON.parse(readFileSync(gatesFile, 'utf8'));
  if (g.sha !== sha.out) {
    gateRefusal = `gate artifact is for ${g.sha}, tree is ${sha.out} - refusing to emit a pack`;
  } else {
    const rows = (g.rows || []).map((r) => `${r.gate}: ${r.verdict}${r.note ? ' (' + r.note + ')' : ''}`);
    gateBlock = `| gates (read from the run, sha ${g.sha}) | ${rows.length ? rows.join('; ') : 'NOT RUN - artifact empty'} |`;
  }
}
lines.push(gateBlock || '| gates | NOT RUN |');
lines.push(`| rehearsal-key guard | ${keyGuard.ok ? 'PASS' : 'FAIL - ' + keyGuard.out} |`);
lines.push('');
lines.push('| frame | role |');
lines.push('|---|---|');
for (const f of frames) lines.push(`| \`${f}\` | ${roles[f] ?? 'unstated - do not assume admin'} |`);
lines.push('');
lines.push(
  keyGuard.ok
    ? 'The trust set was clean when these frames were shot.'
    : 'The trust set was NOT clean when these frames were shot: the rehearsal-key guard failed on ' +
        'this tree. That does not change a pixel - the frames are evidence about the screens - but ' +
        'this pack may not be read as a certified build.',
);
// Stated in EVERY pack, not only when something is red: the frames are evidence about the
// screens, and what a pack may claim is a separate question from what it may show.
lines.push('');
lines.push(
  'These frames are evidence about the screens. They are not a certified build: a pack claims ' +
    'only what its gates and its guard reported, at the sha above.',
);
if (gateRefusal) {
  console.error('pack-manifest: ' + gateRefusal);
  process.exit(3);
}
process.stdout.write(lines.join('\n') + '\n');
