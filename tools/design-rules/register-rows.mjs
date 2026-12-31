// ONE CLASSIFICATION, TWO READERS. The aggregate (apps/web/scripts/check-register.mjs) and the publisher
// (tools/design-rules/publish-register-record.mjs) both decide what a row's exit code means. They had a
// copy each, and on 31 December 2026 the copies disagreed inside one run: the aggregate exited 0 with
// "0 not PASS, 0 could not be measured" while the durable record it published said "2 row(s) did not
// pass: check:app-serves, check:pack-verifier". Both were reading the same four rows; the aggregate
// consulted tools/design-rules/gate-environments.json and excluded the rows declared measurable only in
// `local`, and the publisher mapped 78 to NOT MEASURED and 69 to ABSTAINED without ever reading it.
//
// The durable one was wrong, which is the worst direction: a file on a ref that a reader fetches a month
// from now is the one nobody can re-run. So the rule lives here once, and both readers import it. A second
// copy is how this happened; a second copy is what the guard in check-register-readers-agree.mjs refuses.
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));

export const ENV_FILE = resolve(HERE, 'gate-environments.json');
export const GATE_ENV = process.env.PHARMAOS_GATE_ENV || 'ci';

export function loadDeclaration(file = ENV_FILE) {
  try {
    const parsed = JSON.parse(readFileSync(file, 'utf8'));
    const known = Array.isArray(parsed.environments) ? parsed.environments : ['ci', 'local'];
    const fallback = Array.isArray(parsed.default) ? parsed.default : known;
    const gates = parsed.gates ?? {};
    const nowhere = Object.entries(gates)
      .filter(([, v]) => !Array.isArray(v?.measurable_in) || v.measurable_in.length === 0)
      .map(([g]) => g);
    const unknown = Object.values(gates)
      .flatMap((v) => (Array.isArray(v?.measurable_in) ? v.measurable_in : []))
      .filter((e) => !known.includes(e));
    return { known, fallback, gates, nowhere, unknown, read: true };
  } catch (error) {
    return { known: ['ci', 'local'], fallback: ['ci', 'local'], gates: {}, nowhere: [], unknown: [], read: false, error };
  }
}

export const envDeclaration = loadDeclaration();

export const measurableHere = (gate, env = GATE_ENV) =>
  (envDeclaration.gates[gate]?.measurable_in ?? envDeclaration.fallback).includes(env);

export const notMeasurableReason = (gate) =>
  envDeclaration.gates[gate]?.reason ?? 'the declaration names no reason, which is itself a defect in the declaration';

// THE VERDICT A ROW'S OWN EXIT CODE SUPPORTS. 69 is this tree's "not applicable" and is a declared
// abstention only when its own first line says so; a 69 that says nothing is a gate that abstained without
// declaring it, and a silent abstention is a non-verdict like any other.
export function rowVerdict(row) {
  if (row === undefined || row.code === null || row.code === undefined) {
    return { label: 'NOT RUN', red: true };
  }
  switch (row.code) {
    case 0:
      return { label: 'PASS', red: false };
    case 1:
      return { label: 'FAIL', red: true };
    case 124:
      return { label: 'HUNG', red: true };
    case 78:
      return { label: 'NOT MEASURED', red: true };
    case 69:
      return String(row.first_line ?? '')
        .trim()
        .startsWith('NOT APPLICABLE')
        ? { label: 'ABSTAINED', red: false }
        : { label: 'ABSTAINED, undeclared', red: true };
    default:
      return { label: `exit ${row.code}`, red: true };
  }
}

// THE BUCKET, WHICH IS THE THING BOTH READERS MUST AGREE ON. A row whose gate is declared not measurable
// in this environment and which produced no verdict is NOT MEASURABLE HERE - not a failure, not an
// abstention against the budget, and not "could not be measured". A row that FAILED is untouched by the
// declaration: the declaration says this environment cannot MEASURE the row, not that a failure here does
// not count.
export function bucketOf(row, { env = GATE_ENV } = {}) {
  const verdict = rowVerdict(row);
  if (verdict.label === 'PASS') return verdict;
  const noVerdict = verdict.label === 'NOT MEASURED' || verdict.label.startsWith('ABSTAINED');
  if (noVerdict && !measurableHere(row.step, env)) {
    return { label: 'NOT MEASURABLE HERE', red: false, reason: notMeasurableReason(row.step) };
  }
  return verdict;
}
