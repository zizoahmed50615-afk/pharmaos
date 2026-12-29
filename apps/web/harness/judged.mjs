// ONE RULE FOR AN UNJUDGED ROW, SO TWO GATES CANNOT HOLD OPPOSITE ONES.
//
// Measured 28 Dec 2026: check:bidi refused with "a not-measured row refuses the gate: it says the gate had
// nothing to look at on that screen" while check:dialog-reach printed
//   PASS  12 passed, 0 failed, 14 not run of 26 row(s) ...
// and exited 0. Two gates in one register, opposite standards for the same fact - a declared row nobody judged -
// and the one that exits 0 is the one a reader trusts.
//
// THE RULE: a declared row is judged, or it is scoped out WITH A REASON IN THE RECORD, or the gate refuses.
// A reason is not a diagnostic. "no visible, enabled trigger matched (no panel)" says what the probe saw; it
// does not say the row is out of scope, and it must not be read as if it did - the finding behind it is that
// the trigger does not exist on that screen at that width, and a reader has to be able to see that sentence.
//
// Usage:
//   import { assertJudged } from './judged.mjs';
//   const verdict = assertJudged({ gate: 'check:dialog-reach', rows });
//   console.log(verdict.line);
//   if (!verdict.ok) process.exit(1);
//
// A row is { id, verdict: 'pass' | 'fail' | 'not-run', scope?: string }. `scope` is the declared reason the row
// is outside the measurement, and it is printed with the row - never inferred from a diagnostic.

export function assertJudged({ gate, rows }) {
  const unjudged = [];
  const scoped = [];
  for (const row of rows) {
    if (row.verdict === 'not-run') {
      const scope = (row.scope ?? '').trim();
      if (scope === '') unjudged.push(row);
      else scoped.push({ ...row, scope });
    }
  }
  const judged = rows.filter((r) => r.verdict === 'pass' || r.verdict === 'fail');
  const failed = judged.filter((r) => r.verdict === 'fail');

  for (const row of scoped) {
    console.log(`  SCOPED OUT  ${row.id}: ${row.scope}`);
  }

  if (unjudged.length) {
    const names = unjudged.slice(0, 6).map((r) => r.id).join(', ');
    return {
      ok: false,
      unjudged,
      scoped,
      line:
        `NOT JUDGED  ${gate}: ${unjudged.length} of ${rows.length} declared row(s) were neither judged nor ` +
        `scoped out with a reason (${names}${unjudged.length > 6 ? ', ...' : ''}). A row the gate had nothing ` +
        'to look at is a finding about the screen, and it refuses until it is judged or declared out of scope ' +
        'in the same record as the row.',
    };
  }
  if (failed.length) {
    return { ok: false, unjudged, scoped, line: `FAIL  ${gate}: ${failed.length} row(s) failed.` };
  }
  if (judged.length === 0) {
    return {
      ok: false,
      unjudged,
      scoped,
      line: `NOT RUN  ${gate}: no row was judged at all, so "nothing is wrong" would mean nothing.`,
    };
  }
  return {
    ok: true,
    unjudged,
    scoped,
    line:
      `JUDGED  ${gate}: ${judged.length} of ${rows.length} declared row(s) judged, ` +
      `${scoped.length} scoped out with a reason, 0 unjudged.`,
  };
}

// THE PREDICATE PROVES ITSELF BOTH WAYS, in the same invocation that uses it: a set with an unjudged row must
// refuse and a set where every row is judged or scoped must pass. A predicate that only ever says yes is the
// defect it exists to catch.
export function selfTest() {
  const cases = [
    {
      name: 'a declared row nobody judged',
      rows: [
        { id: 'a@390', verdict: 'pass' },
        { id: 'b@390', verdict: 'not-run' },
      ],
      want: false,
    },
    {
      name: 'the same row scoped out with a reason',
      rows: [
        { id: 'a@390', verdict: 'pass' },
        { id: 'b@390', verdict: 'not-run', scope: 'the trigger does not exist on this screen at this width' },
      ],
      want: true,
    },
    {
      name: 'nothing judged at all',
      rows: [{ id: 'a@390', verdict: 'not-run', scope: 'out of scope, with a reason' }],
      want: false,
    },
    {
      name: 'a failure',
      rows: [
        { id: 'a@390', verdict: 'pass' },
        { id: 'b@390', verdict: 'fail' },
      ],
      want: false,
    },
  ];
  let bad = 0;
  for (const c of cases) {
    const got = assertJudged({ gate: 'self-test', rows: c.rows }).ok;
    const ok = got === c.want;
    bad += ok ? 0 : 1;
    console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${c.name}: expected ${c.want ? 'judged' : 'refused'}, got ${got ? 'judged' : 'refused'}`);
  }
  return bad === 0;
}
