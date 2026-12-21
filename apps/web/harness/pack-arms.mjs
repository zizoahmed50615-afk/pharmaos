/**
 * THE ARMS EVERY PACK MUST COVER, IN ONE PLACE.
 *
 * Measured on 2026-12-19/20: 55 run directories held 88 `-desktop-` frames and exactly 0 at 768 or 1024. A
 * width nobody shoots is a width where a layout defect lives undisturbed for as long as nobody looks, and a
 * 10-inch tablet on a till is the most likely place this product actually runs. The home lane found a real
 * defect at 768 and 1024 on its first look there, which is what makes this a requirement rather than a taste.
 *
 * 768 IS REQUIRED AS OF 2026-12-20, AND IT IS THE ONLY REQUIRED ARM THAT IS BOTH FINGER-WIDTH AND PORTRAIT.
 * Contract line 6 names 320, 390 and 768 as the widths where a finger is the input, and names 768 as the
 * counter tablet. The arms were desktop 1440, mid 1024 and narrow 390 - so the one width the contract calls a
 * counter had no required frame, and the only tablet a pack ever shot was a landscape 1024, which the same
 * line calls a pointer context. A pack could cover every required arm and still never show the screen on the
 * device this product most likely runs on. 1024 stays required: a back-office screen is where the tables are.
 * 320 stays optional, per the same reasoning as before - the phone is covered at 390.
 *
 * The arm is the label in the frame name (`<state>-<page>-<arm>-<theme>.png`), because that is what a pack
 * records and what every reader already parses. A pack that does not cover a required arm is not a pack of
 * the screen - it is a pack of the part of the screen somebody happened to look at.
 */
// THE HYBRID TILL IS ITS OWN ARM. `desktop` is a 1440 screen with a mouse; `desktop-coarse` is the same
// screen with a touchscreen on the counter, and it is the arm that hid 77 controls under the 44 floor for a
// whole night because the pack had decided 1440 was a pointer screen. A width is not a device class.
export const ARM_WIDTHS = {
  small: 320,
  narrow: 390,
  tablet: 768,
  mid: 1024,
  desktop: 1440,
  'desktop-coarse': 1440,
};

/** The arms every pack must cover, in the order a reader expects them. */
export const REQUIRED_ARMS = ['desktop', 'mid', 'tablet', 'narrow'];

/** Arms a pack may cover without being incomplete. */
export const OPTIONAL_ARMS = ['small', 'desktop-coarse'];

/** The `HARNESS_WIDTHS` value that covers every required arm. tablet is 768 wide and 1024 tall - portrait,
 * because the counter tablet stands up and a landscape 1024 is the width a back-office screen gets. */
// desktop-coarse is IN the default set: an optional arm nobody shoots is an arm nobody has. It is the
// same 1440 viewport with a coarse pointer, so the pair reads as one screen measured two ways.
export const DEFAULT_WIDTHS =
  '1440:1000:desktop,1440:1000:desktop-coarse,1024:768:mid,768:1024:tablet,390:844:narrow';

/**
 * The required arms a set of labels does not cover. Empty means the set is complete.
 * Unknown labels are ignored: a lane that shoots a fifth width is not wrong, it is early.
 */
export function missingArms(labels) {
  const seen = new Set(labels);
  return REQUIRED_ARMS.filter((arm) => !seen.has(arm));
}
