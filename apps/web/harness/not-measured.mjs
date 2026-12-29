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
