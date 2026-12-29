import { describe, expect, it } from 'vitest';

import {
  SETUP_STEP_KEYS,
  isReachable,
  resolveStep,
  shouldClearPick,
  stepForNextAction,
  stepIndex,
} from './setup-steps';

/**
 * The setup screen shows the step the DEVICE says is next, never a fixed order of
 * its own — these tests pin that mapping, because a wizard that drifts from the
 * server is how a person ends up on a green screen with an unfinished install.
 */
describe('setup steps', () => {
  it('opens on the licence when that is what the device is missing', () => {
    expect(stepForNextAction('activate_license')).toBe('license');
  });

  it('maps every readiness action to the step that fixes it', () => {
    expect(stepForNextAction('create_till')).toBe('till');
    // A fresh install has no branch either; the counter screen makes both.
    expect(stepForNextAction('create_branch')).toBe('till');
    expect(stepForNextAction('create_owner')).toBe('till');
    expect(stepForNextAction('set_printer')).toBe('printer');
    expect(stepForNextAction('test_print')).toBe('printer');
    expect(stepForNextAction('import_catalog')).toBe('catalog');
  });

  it('ends on the verdict when nothing is left, including for vendor warnings', () => {
    expect(stepForNextAction(null)).toBe('ready');
    expect(stepForNextAction(undefined)).toBe('ready');
    expect(stepForNextAction('contact_supplier')).toBe('ready');
    expect(stepForNextAction('export_backup_key')).toBe('ready');
  });

  it('never hides the screen on an action it does not know', () => {
    // A new server-side action must land on the final screen, where the owner
    // sees the open checks — not on step 1 of 5 that they already finished.
    expect(stepForNextAction('something_new')).toBe('ready');
  });

  it('numbers the steps in the order they are shown', () => {
    expect(SETUP_STEP_KEYS.map(stepIndex)).toEqual([0, 1, 2, 3, 4]);
  });
});

/**
 * The strip is navigation, so these pin what it may do. The defect they exist for: the
 * wizard drew five spans and walked forward only, so a first-run owner who mistyped the
 * counter name could not correct it and the only route to a fix was a support call.
 */
describe('the step strip', () => {
  it('shows the device step when the owner has picked nothing', () => {
    expect(resolveStep('printer', null)).toBe('printer');
    expect(resolveStep('printer', undefined)).toBe('printer');
  });

  it('lets the owner go back to a finished step', () => {
    // The case that matters: step 3 in progress, step 1 wrong.
    expect(resolveStep('printer', 'license')).toBe('license');
    expect(resolveStep('catalog', 'till')).toBe('till');
  });

  it('lets the owner stay on a step the device has reached but not finished', () => {
    expect(resolveStep('till', 'till')).toBe('till');
  });

  it('refuses a step the device has not reached, and shows the device step instead', () => {
    expect(resolveStep('license', 'catalog')).toBe('license');
    expect(resolveStep('till', 'ready')).toBe('till');
    expect(isReachable('license', 'printer')).toBe(false);
  });

  it('calls every step up to the device step reachable, finished or not', () => {
    expect(SETUP_STEP_KEYS.filter((k) => isReachable('catalog', k))).toEqual([
      'license',
      'till',
      'printer',
      'catalog',
    ]);
  });
});

describe('the detour an owner takes back to a finished step', () => {
  it('ends when the step they were on has been passed', () => {
    // They went back to step 1, then the device advanced to step 2: the detour is over.
    expect(shouldClearPick('till', 'printer', 'license')).toBe(true);
  });

  it('survives a readiness change that does not pass their step', () => {
    // The device moved BACKWARDS - a new blocker appeared at an earlier step - while the owner sat
    // on the last step. Their step is still one the device has reached, so nothing yanks them; the
    // wizard does not throw a person out of the screen they are reading because a check changed
    // under them.
    expect(shouldClearPick('catalog', 'printer', 'catalog')).toBe(false);
  });

  it('ends the detour as soon as the device passes the step they went back to', () => {
    expect(shouldClearPick('license', 'till', 'license')).toBe(true);
    expect(shouldClearPick('till', 'printer', 'license')).toBe(true);
  });

  it('does nothing when the owner has picked nothing or the step did not change', () => {
    expect(shouldClearPick('till', 'printer', null)).toBe(false);
    expect(shouldClearPick('till', 'till', 'license')).toBe(false);
    expect(shouldClearPick(null, 'till', 'license')).toBe(false);
  });
});
