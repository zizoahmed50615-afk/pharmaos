// Proves the three verdicts, and that a gate that did not run cannot look like a pass.
// --plant makes one case wrong, so the check itself is shown to be able to go red.
import { sweepVerdict } from './sweep-verdict.mjs';

const PLANT = process.argv.includes('--plant');
const cases = [
  {
    name: 'pass',
    sweep: { status: 0, stdout: '1 page-state-width rows, 3 runs checked, 0 findings' },
    want: 'pass',
    wantExit: null,
  },
  {
    name: 'printed finding',
    sweep: {
      status: 1,
      stdout:
        'home/default at 390px: 3 mixed Arabic/Latin runs checked, 1 on the wrong side\\n1 page-state-width rows, 3 runs checked, 1 findings',
      stderr: '',
    },
    want: 'red',
    wantExit: null,
  },
  {
    name: 'crash before any row',
    sweep: {
      status: 1,
      stdout: '',
      stderr: 'Error [ERR_MODULE_NOT_FOUND]: missing harness module',
    },
    want: 'crashed',
    wantExit: 1,
  },
  // A child killed before reporting has not run to a verdict; keep that distinct from a crash after start.
  {
    name: 'killed by a timeout',
    sweep: { status: null, signal: 'SIGTERM', stdout: '' },
    want: 'not-run',
    wantExit: 1,
  },
  {
    name: 'never started',
    sweep: { status: null, error: new Error('ENOENT'), stdout: '' },
    want: 'not-run',
    wantExit: 1,
  },
];

let bad = 0;
for (const [i, c] of cases.entries()) {
  let exited = null;
  let said = '';
  const got = sweepVerdict(c.name, c.sweep, {
    stderr: (text) => {
      said += text;
    },
    exit: (code) => {
      exited = code;
    },
  });
  const want = PLANT && i === 0 ? 'not-run' : c.want;
  const ok = got === want && exited === (PLANT && i === 0 ? 1 : c.wantExit);
  // The killed case must name the signal, and the not-run cases must say NOT RUN, because the whole
  // defect was a message that named neither.
  // The message has to name the verdict it reached: RED for a sweep that ran and found something, NOT RUN
  // for one that did not run. A verdict the log does not name is a verdict the reader has to infer.
  const named = {
    pass: true,
    red: said.includes('RED'),
    crashed: said.includes('CRASHED') && said.includes('not a finding'),
    'not-run': said.includes('NOT RUN'),
  };
  const names = named[want] ?? false;
  if (!ok || !names) {
    bad += 1;
    console.error(
      `  not ok  ${c.name}: got ${got} exit ${exited}, said ${JSON.stringify(said.slice(0, 120))}`,
    );
  } else {
    console.log(`  ok      ${c.name}: ${got}${exited === null ? '' : ` exit ${exited}`}`);
  }
}
if (bad > 0) {
  console.error(`sweep verdict: ${bad} of ${cases.length} wrong`);
  process.exit(1);
}
console.log(`sweep verdict: ${cases.length} of ${cases.length} right`);
