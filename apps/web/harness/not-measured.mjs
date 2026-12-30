/**
 * A row that measured nothing refuses the gate, unless a line in the gate file says why it cannot be
 * measured there.
 *
 * Four gates printed "a not-measured row is not a pass" and then exited 0. The sentence was true about
 * the row and false about the process: a gate that prints a disclaimer and reports success is the same
 * shape as the false passes this programme exists to remove.
 *
 * The distinction that keeps the rule honest is between "we did not look" and "there is nothing to look
 * at". The first is a fixture gap, and it must not read as a pass - but it is not a product defect
 * either, and a gate that cannot tell the two apart becomes a permanent red nobody reads. So a row may
 * be excluded only by a declaration beside the rule: the row, and what makes the measurement
 * meaningless there. The declaration is printed every run, so the exclusion list is visible in the same
 * output as the result rather than buried in a commit.
 *
 * THE THREE STATES, AND THERE IS NO FOURTH. A row is green (measured, rule held), red (measured, rule did
 * not hold), or NOT MEASURED WITH A REASON - the last of which exits 78 and says what was missing. Two
 * shapes that are neither, and both were measured on the night of 29-30 December 2026: a gate that could
 * not attach to a browser and CRASHED instead of saying so (check:labels threw a TypeError on an undefined
 * page and took a green JS job down with it), and a gate that counted an unattached row as a FAILING PAGE
 * (check:icons went red about icon sides on a page nothing had looked at). An instrument that cannot run
 * must never print as either of the other two, because a red gets worked and a green gets quoted, and both
 * are lies about a run that never measured anything. The attach-and-retry shape that gets this right is
 * check-capture-mode.mjs (commit 2cc4cc8): retry on a fresh port, keep chrome's stderr, and exit 78 with a
 * sentence when it still cannot attach.
 *
 * @param {Map<string, string>} exclusions row key -> why this row cannot measure anything
 * @param {string} what the noun for a row in this gate
 */
export function ledger(exclusions, what) {
  return {
    /** True when this row is declared unmeasurable; the declaration is the only way out. */
    excluded(key) {
      return exclusions.has(key);
    },
    /** Print the declarations, or say there are none. Silence would be an undeclared exclusion. */
    print() {
      if (exclusions.size === 0) {
        console.log(`  no declared exclusions: every ${what} row has to measure something`);
        return;
      }
      console.log(
        `  declared exclusions (${exclusions.size}), each a row whose measurement is meaningless there:`,
      );
      for (const [row, why] of exclusions) console.log(`    ${row} - ${why}`);
    },
  };
}
