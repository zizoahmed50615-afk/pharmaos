// Records a gate's verdict as a FACT, on the tree it ran on.
//
// The manifest used to take the list of green gates as a parameter, which is a promise: it says
// whatever the person building the pack believed, and that person wants the pack to look good.
// So a gate run writes here instead, and the row carries the sha it actually ran against - which
// is what lets the manifest refuse a result from another tree.
//
// Usage, from apps/web:
//   node harness/gate-record.mjs --out /tmp/gates.json --gate money --verdict pass
//   node harness/gate-record.mjs --out /tmp/gates.json --gate i18n --run "npm run check:i18n"
//
// --run takes the verdict from the command's exit code and the note from its last output line.
import { execSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';

const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const out = opt('out', '/tmp/gates.json');
const gate = opt('gate');
if (!gate) {
  console.error('gate-record: --gate is required');
  process.exit(2);
}
const runCmd = opt('run', '');
let verdict = opt('verdict', '');
let note = opt('note', '');
if (runCmd) {
  try {
    execSync(runCmd, { stdio: 'pipe', encoding: 'utf8' });
    verdict = 'pass';
  } catch (e) {
    verdict = 'fail';
    const both = `${e.stdout || ''}\n${e.stderr || ''}`.split('\n').filter(Boolean);
    const last = both.reverse().find((l) => /^(FAIL|PASS)\b/.test(l.trim())) || both[0] || '';
    note = last.trim();
  }
}
if (!verdict) {
  console.error('gate-record: give --verdict or --run');
  process.exit(2);
}

const sha = execSync('git rev-parse --short HEAD', { encoding: 'utf8' }).trim();
const file = existsSync(out) ? JSON.parse(readFileSync(out, 'utf8')) : { sha, rows: [] };
if (file.sha !== sha) {
  // A new tree: the old rows describe a different build and must not travel with it.
  file.sha = sha;
  file.rows = [];
}
file.rows.push({ gate, verdict, note, at: new Date().toISOString() });
file.recorded_at = new Date().toISOString();
writeFileSync(out, JSON.stringify(file, null, 2) + '\n');
console.log(`${gate}: ${verdict}${note ? ' - ' + note : ''} (sha ${sha})`);
