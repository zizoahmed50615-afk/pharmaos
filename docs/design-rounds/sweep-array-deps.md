# Sweep: a fresh array literal in a dependency position

**Why this exists.** On 18 Dec 2026 the reports page had one, and it made the page unusable for its
primary interaction: `availableTabs` was a fresh array literal on every render, it was the dependency
of the effect that reads `?tab=` from the URL, so that effect re-ran on every render and wrote the
URL's tab back over every choice. A pharmacist landing on `/reports?tab=sales` could not open another
tab - not with a mouse, not with a keyboard. Eight review rounds missed it because every round drove a
harness page whose URL carries no `?tab=`. The shape is a one-line grep, so it was swept.

**How the sweep works, and what it is not.** A regex scan of `apps/web/src` for an identifier bound to
an array or object literal (`const x = [`, `const x = {`, with or without a type annotation), excluding
bindings on a line that also names `useMemo`, `useState` or `useRef`, and then for any dependency array
`}, [...])` that names one of those identifiers. It is a static approximation, not a type-aware check:
it does not see literals built by a function call, a spread of a fresh object, a default parameter, or
a dependency reached through a variable. A clean result means "no instance of the shape I can see",
not "no instance exists".

**Result, 18 Dec 2026.** 128 files under `apps/web/src` (`.tsx` and `.ts`), **0 dependency arrays
reference a fresh array or object literal**. The detector was validated on the pre-fix reports page
(`git show 9e788ad7^:apps/web/src/app/(app)/reports/page.tsx`), where it flags `availableTabs` - so a
zero here is the detector passing, not the detector failing quietly.

**The class, kept as a rule.** A value that is rebuilt on every render must not sit in a dependency
array. If it has to be a dependency, memoise it on the things that actually change - the reports page
memoises on the three permission booleans - and if it does not have to be, do not list it.

**The test that holds it.** `apps/web/src/app/(app)/reports/page.render.test.tsx` renders the page
with `window.location` set to `/reports?tab=sales`, clicks another tab and asserts the selection
changed; a second case asserts the strip is one tab stop and that an arrow press moves the selection.
Both fail on the pre-fix tree - `expected 'المبيعات' to be 'المخزون'` - and pass with the memoisation.
