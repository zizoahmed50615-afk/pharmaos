/**
 * The brand, inline (brand assets of 16 Dec).
 *
 * These were <img src="/brand/*.svg">. Two things that cannot do:
 * - `currentColor` does not cross into an <img>: the file's own default colour
 *   wins, so the lockup's wordmark was #0F172A - black - on a dark sidebar, and
 *   the word "Pharma" vanished, leaving only the blue "OS". Inlined, the wordmark
 *   inherits the shell's text colour and reads in both themes.
 * - an <img> cannot use the page's font stack, so the <text> wordmark fell back
 *   to whatever the renderer had. Inline, it uses the app's own font.
 *
 * The mark keeps its brand colours (blue capsule, green dots) - a logo's colours
 * are not a theme token. The mono variant is the one that must follow the ground,
 * and it does, because it is currentColor throughout.
 */
import { cn } from '@pharmaos/ui';

export function BrandLockup({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 520 120"
      // Explicit width and height, and shrink-0: in a flex row the browser
      // gives an SVG with w-auto almost no width, and the artwork then clips
      // inside it - the first capture of this showed the mark sitting on top of
      // the word and "Pharma" gone.
      width={150}
      height={35}
      role="img"
      aria-label="PharmaOS"
      data-brand="lockup"
      // direction:ltr on the artwork itself. The app is RTL, and an inline SVG
      // inherits that: the <text> then lays "PharmaOS" out right-to-left, so
      // "OS" landed on top of the mark and the word disappeared. A logo's
      // lettering does not follow the interface's direction.
      style={{ direction: 'ltr' }}
      className={cn('h-[var(--brand-mark-height)] w-[var(--brand-mark-width)] shrink-0', className)}
    >
      <g transform="translate(0 10)">
        <g transform="rotate(-45 50 50)">
          <path d="M50 31H27A19 19 0 0 0 27 69H50Z" fill="var(--brand-blue)" />
          <g fill="var(--brand-green)">
            <circle cx="56" cy="36" r="2.8" />
            <circle cx="56" cy="50" r="2.8" />
            <circle cx="56" cy="57" r="2.8" />
            <circle cx="56" cy="64" r="2.8" />
            <circle cx="63" cy="36" r="2.8" />
            <circle cx="63" cy="43" r="2.8" />
            <circle cx="63" cy="50" r="2.8" />
            <circle cx="63" cy="64" r="2.8" />
            <circle cx="70" cy="43" r="2.6" />
            <circle cx="70" cy="50" r="2.6" />
            <circle cx="70" cy="57" r="2.6" />
            <circle cx="77" cy="36" r="2.4" />
            <circle cx="77" cy="50" r="2.4" />
            <circle cx="77" cy="57" r="2.4" />
            <circle cx="77" cy="64" r="2.4" />
            <circle cx="84" cy="43" r="2.1" />
            <circle cx="84" cy="50" r="2.1" />
            <circle cx="84" cy="57" r="2.1" />
          </g>
        </g>
      </g>
      <text
        x="116"
        y="80"
        font-family="Inter, Helvetica, Arial, sans-serif"
        font-size="68"
        font-weight="500"
        letter-spacing="-1.4"
        fill="currentColor"
      >
        Pharma
        <tspan font-weight="800" fill="var(--brand-blue)">
          OS
        </tspan>
      </text>
    </svg>
  );
}

export function BrandMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 100 100"
      role="img"
      aria-label="PharmaOS"
      data-brand="mark"
      className={cn('size-12', className)}
    >
      <g transform="rotate(-45 50 50)">
        <path d="M50 31H27A19 19 0 0 0 27 69H50Z" fill="var(--brand-blue)" />
        <g fill="var(--brand-green)">
          <circle cx="56" cy="36" r="2.8" />
          <circle cx="56" cy="50" r="2.8" />
          <circle cx="56" cy="57" r="2.8" />
          <circle cx="56" cy="64" r="2.8" />
          <circle cx="63" cy="36" r="2.8" />
          <circle cx="63" cy="43" r="2.8" />
          <circle cx="63" cy="50" r="2.8" />
          <circle cx="63" cy="64" r="2.8" />
          <circle cx="70" cy="43" r="2.6" />
          <circle cx="70" cy="50" r="2.6" />
          <circle cx="70" cy="57" r="2.6" />
          <circle cx="77" cy="36" r="2.4" />
          <circle cx="77" cy="50" r="2.4" />
          <circle cx="77" cy="57" r="2.4" />
          <circle cx="77" cy="64" r="2.4" />
          <circle cx="84" cy="43" r="2.1" />
          <circle cx="84" cy="50" r="2.1" />
          <circle cx="84" cy="57" r="2.1" />
        </g>
      </g>
    </svg>
  );
}

/** One colour, whatever the ground is: for print, stamps and single-ink contexts. */
export function BrandMarkMono({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 100 100"
      role="img"
      aria-label="PharmaOS"
      data-brand="mark-mono"
      className={cn('size-12', className)}
    >
      <g transform="rotate(-45 50 50)" fill="currentColor">
        <path d="M50 31H27A19 19 0 0 0 27 69H50Z" />
        <circle cx="56" cy="36" r="3" />
        <circle cx="56" cy="50" r="3" />
        <circle cx="56" cy="57" r="3" />
        <circle cx="56" cy="64" r="3" />
        <circle cx="63" cy="36" r="3" />
        <circle cx="63" cy="43" r="3" />
        <circle cx="63" cy="50" r="3" />
        <circle cx="63" cy="64" r="3" />
        <circle cx="70" cy="43" r="2.8" />
        <circle cx="70" cy="50" r="2.8" />
        <circle cx="70" cy="57" r="2.8" />
        <circle cx="77" cy="36" r="2.6" />
        <circle cx="77" cy="50" r="2.6" />
        <circle cx="77" cy="57" r="2.6" />
        <circle cx="77" cy="64" r="2.6" />
        <circle cx="84" cy="43" r="2.3" />
        <circle cx="84" cy="50" r="2.3" />
        <circle cx="84" cy="57" r="2.3" />
      </g>
    </svg>
  );
}
