/**
 * A STATE MARK THAT SURVIVES GREYSCALE.
 *
 * Every place the product said "online / offline" or "healthy / failed" with a coloured dot said it in
 * HUE alone: a green disc and a red disc at 1.06:1 luminance separation are the same grey disc in a
 * greyscale frame, and the same disc to a reader with deuteranopia. The word beside the dot carries the
 * state, so nothing was broken for a sighted reader - which is exactly why it shipped.
 *
 * The shape is the carrier, not a border added for decoration: a filled disc, a hollow ring and a filled
 * square are three marks that stay apart with the colour turned off. `data-state-shape` names the shape
 * so `tools/design-rules/check-state-contrast.mjs` can verify the difference exists instead of trusting
 * a comment.
 *
 * The colour still matters: it is what a reader with colour vision sees first. What changed is that it
 * is no longer the only thing.
 */
export type StateMark = 'success' | 'warning' | 'danger';

const SHAPE: Record<StateMark, string> = {
  // Filled disc - "this is fine".
  success: 'rounded-full bg-[var(--success)]',
  // Hollow ring - "look at this". The hole is the difference; it reads at 6px where a second hue does not.
  warning: 'rounded-full border-2 border-[var(--warning)] bg-transparent',
  // Filled square - "stop". A square against a disc is a corner, and a corner survives greyscale.
  // rounded-none, not rounded-[1px]: a square is the absence of a radius, and a raw 1px
  // value is a design value nobody chose (the design gate says so, and it is right).
  danger: 'rounded-none bg-[var(--danger)]',
};

const NAME: Record<StateMark, string> = {
  success: 'filled-disc',
  warning: 'hollow-ring',
  danger: 'filled-square',
};

export function StateDot({
  state,
  size = 'size-2',
  className = '',
}: {
  state: StateMark;
  size?: string;
  className?: string;
}) {
  return (
    <span
      aria-hidden
      data-state-dot={state}
      data-state-shape={NAME[state]}
      className={`inline-block shrink-0 ${size} ${SHAPE[state]} ${className}`}
    />
  );
}
