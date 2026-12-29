// Interpret child-sweep status without calling a crashed instrument a product finding.
// A nonzero exit with rows is evidence from a sweep that ran. A nonzero exit with no rows
// is not a finding: the instrument did not measure anything and the result is not usable.
const rowEvidence = (output) =>
  /(?:^|\n)\s*[A-Za-z0-9_.-]+(?:\/[^:\n]+)? at \d+px:/m.test(output) ||
  /\b\d+ page-state-width rows\b/.test(output) ||
  /\b\d+ page-width rows\b/.test(output);

export function sweepVerdict(name, sweep, io = {}) {
  const writeErr = io.stderr ?? ((text) => process.stderr.write(text));
  const fail = io.exit ?? ((code) => process.exit(code));

  if (!sweep.error && sweep.status === 0) return 'pass';

  if (sweep.stderr) writeErr(sweep.stderr);

  if (sweep.error) {
    writeErr(
      `render: NOT RUN - the ${name} sweep never started: ${sweep.error.message}. ` +
        'A pass whose gate did not run is not evidence; no frame from this pass may be used.\n',
    );
    fail(1);
    return 'not-run';
  }
  if (sweep.status === null || sweep.signal) {
    const how = sweep.signal ? `was killed by ${sweep.signal}` : 'ended without an exit status';
    writeErr(
      `render: NOT RUN - the ${name} sweep ${how} before it reported. ` +
        'A killed sweep has not passed and has not failed; it has not run. ' +
        'No frame from this pass may be used.\n',
    );
    fail(1);
    return 'not-run';
  }

  const output = String(sweep.stdout ?? '');
  if (!rowEvidence(output)) {
    writeErr(
      `render: CRASHED - the ${name} sweep exited ${sweep.status} without printing any result rows. ` +
        'This is not a finding; the sweep measured nothing, so its result is not usable.\n',
    );
    fail(1);
    return 'crashed';
  }

  // A sweep that printed rows and exited nonzero is a red result, whether the rows name a
  // product finding or a coverage refusal. Keep the child's output intact so the row tells
  // the caller which one it was. A row is the evidence that distinguishes this from a crash.
  const summary = output
    .split(/\r?\n/)
    .find((line) => /\b(?:page-state-width|page-width) rows\b/.test(line));
  writeErr(
    `render: RED - the ${name} sweep printed result rows and exited ${sweep.status}` +
      (summary ? ` (${summary.trim()})` : '') +
      '. Its row-level result is not a capture failure.\n',
  );
  return 'red';
}
