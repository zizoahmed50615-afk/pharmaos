/**
 * Which setup step to show — pure logic, so it can be tested without a DOM.
 *
 * The screen never decides the order itself: the device's readiness report names
 * the ONE action still missing, and this maps it to the step that owns it. That
 * keeps the wizard and the finish gate reading the same truth (a wizard that
 * invents its own order drifts from the server the first time a step changes).
 */

export const SETUP_STEP_KEYS = ['license', 'till', 'printer', 'catalog', 'ready'] as const;
export type SetupStepKey = (typeof SETUP_STEP_KEYS)[number];

/** Which step an outstanding action belongs to. */
export const ACTION_STEP: Record<string, SetupStepKey> = {
  activate_license: 'license',
  // A first install has no branch and no counter: naming the counter creates the
  // pharmacy's one branch at the same time, so both actions are this one screen.
  create_branch: 'till',
  create_owner: 'till',
  create_till: 'till',
  set_printer: 'printer',
  test_print: 'printer',
  import_catalog: 'catalog',
  // The recovery key is shown once, during the desktop wizard; if it is still
  // missing at the end, the final screen is where the owner is told.
  export_backup_key: 'ready',
  // Credentials the vendor supplies: a warning on the final screen, not a step.
  contact_supplier: 'ready',
};

/** The step to show for a readiness report's `next_action` (null = all clear). */
export function stepForNextAction(nextAction: string | null | undefined): SetupStepKey {
  if (!nextAction) return 'ready';
  return ACTION_STEP[nextAction] ?? 'ready';
}

export function stepIndex(step: SetupStepKey): number {
  return SETUP_STEP_KEYS.indexOf(step);
}

/**
 * The step the screen shows, given the step the device is on and what the owner picked.
 *
 * The strip is navigation, so the owner can pick a step - but only one the device has
 * reached. "Reached" is not "finished": a step that is done is still reachable, because
 * the reason an owner goes back is usually that something in it was wrong, and a step
 * ahead of the report's step is not, because the device is not there yet. This lives
 * here rather than in the component so the rule is tested without a DOM - a clamp that
 * only exists inside a click handler is a rule nothing can assert.
 */
export function resolveStep(
  derived: SetupStepKey,
  picked: SetupStepKey | null | undefined,
): SetupStepKey {
  if (!picked) return derived;
  return stepIndex(picked) <= stepIndex(derived) ? picked : derived;
}

/** Whether a step is one the owner may navigate to from where the device is now. */
export function isReachable(derived: SetupStepKey, key: SetupStepKey): boolean {
  return stepIndex(key) <= stepIndex(derived);
}

/**
 * Whether the owner's detour should end because the wizard moved on.
 *
 * The screen clears the picked step when the server's next action changes - but not every change
 * means "you finished the step you were on". Readiness refreshes on its own, and a background refresh
 * that changes the next action would otherwise yank an owner who had gone back to fix a typo forward
 * to wherever the device now is, with no word and no reason. So the detour ends only when the step it
 * was on has been passed: the derived step moved past the picked one.
 */
export function shouldClearPick(
  previousDerived: SetupStepKey | null,
  nextDerived: SetupStepKey,
  picked: SetupStepKey | null | undefined,
): boolean {
  if (!picked) return false;
  if (!previousDerived) return false;
  if (previousDerived === nextDerived) return false;
  return stepIndex(nextDerived) > stepIndex(picked);
}
