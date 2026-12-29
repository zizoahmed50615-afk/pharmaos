/**
 * THE SIDECAR IS A CONTRACT WITH FOUR READERS AND ONE WRITER, SO IT IS WRITTEN DOWN HERE.
 *
 * `render.mjs` writes a sidecar beside every frame. Four things read them: `pack-readme.mjs` generates a
 * pack's document from them, `verify-pack.mjs` checks the bytes and the grid, `check-pack-verifier.mjs` checks
 * their contents, and the scorer measures the screen from them. Nothing published the shape, so a lane that
 * wrote its own shape produced a pack whose measurements existed only for the person who wrote it: the admin
 * pack at `9082d696` carried 72 sidecars with `state` and none of the measurement keys the scorer reads, so
 * the screen could not be scored at all - not because its pixels were wrong, but because its numbers were in
 * another language.
 *
 * So the required set is the intersection every reader already depends on, and a sidecar missing any of it is
 * a FINDING rather than a zero. That is the whole rule: an absent measurement must not read as a measurement
 * of absence. Extra fields stay allowed and encouraged - the admin lane's `method` string and the
 * checkbox-row note are exactly what a sidecar should carry - so this list is a floor and not a schema in the
 * restrictive sense.
 *
 * THE FILENAME IS PART OF THE CONTRACT. Every key has to be recoverable from the frame's own name, because a
 * reader that derives a path and finds nothing reports absence rather than a naming mistake: the notifications
 * pack shot two drawer states as `DRAWER-healthy-<arm>-<theme>` while every other frame is
 * `<state>-<page>-<arm>-<theme>`, so the reader took `frames[].state`, built the path, found no sidecar, and
 * reported a null `hitAreas` that looked exactly like a pack with no measurements in it. One shape:
 * `<state>-<page>-<arm>-<theme>.png` beside `<state>-<page>-<arm>-<theme>.pack.json`.
 *
 * `hitAreas.controls[]` is required to be a LIST. A null there is the same defect one step further on: a pack
 * whose verifier reported a clean 80 while its hit areas were null was counting frames, not checking them.
 */
export const REQUIRED_SIDECAR_FIELDS = [
  'state',
  'commit',
  'tree',
  'theme',
  'viewport',
  'bodyText',
  'clippedText',
  'bidi',
  'hitAreas',
];

/** Fields inside `hitAreas` a reader needs: the control list, and the box and name of each control. */
export const REQUIRED_HITAREA_FIELDS = ['controls'];

/** Fields inside `viewport` that make two frames distinguishable. */
export const REQUIRED_VIEWPORT_FIELDS = ['name', 'width', 'height'];

/**
 * What a sidecar is missing, as a list of names. Empty means it carries everything the readers use.
 * The assertion block is checked too, because a frame that records no verdict cannot be told from one whose
 * verdict nobody wrote down.
 */
export function missingSidecarFields(record) {
  const missing = [];
  if (!record || typeof record !== 'object' || Array.isArray(record))
    return ['(the sidecar is not an object)'];
  for (const field of REQUIRED_SIDECAR_FIELDS) {
    const value = record[field];
    if (value === undefined || value === null) missing.push(field);
  }
  const hitAreas = record.hitAreas;
  if (hitAreas && typeof hitAreas === 'object') {
    for (const field of REQUIRED_HITAREA_FIELDS) {
      if (!Array.isArray(hitAreas[field])) missing.push(`hitAreas.${field} (not a list)`);
    }
  }
  const viewport = record.viewport;
  if (viewport && typeof viewport === 'object') {
    for (const field of REQUIRED_VIEWPORT_FIELDS) {
      if (viewport[field] === undefined || viewport[field] === null)
        missing.push(`viewport.${field}`);
    }
  }
  const measured = record.assertion?.measured;
  if (!measured || typeof measured !== 'object' || measured.ok === undefined)
    missing.push('assertion.measured.ok');
  return missing;
}
