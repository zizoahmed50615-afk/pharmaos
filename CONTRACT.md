# CONTRACT

Rules that bind every change in this repository. Short on purpose: a rule nobody can quote from memory is a rule nobody follows.

## A test that has never been executed says so on its first line

A test that has never been run is committed with its first line saying so, and naming why it could not run (no database, no interpreter, no network). A test that has run is committed without that line. The line comes off in the commit that runs it.

Why: on 2026-12-18 three Python tests were committed that had never executed. One asserted `vendor_accepted_kids() == ()` against a function returning `frozenset[str]` - False in every environment, on every product, always. It sat in a file nobody ran, written on a box with the wrong interpreter. Nothing downstream could tell intent from evidence, and the cost was hours. The first line is the cheapest signal available, and the only one that survives being read out of context.
