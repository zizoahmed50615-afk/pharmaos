import type { ReactNode } from 'react';

/**
 * The app's export control: one bordered target, defined once.
 *
 * Export used to be a bare text link on the reports page and a bordered control on the
 * catalogue page. The owner's ruling of 18 Dec 2026 is that the bordered control wins, and
 * the reason is not visual: a bare link is a hit target the size of its glyphs, and a
 * pharmacist exporting a report is a thumb on a phone. The minimum height is 44px at touch
 * sizes and drops back to the control's own padding from `sm` up, where the pointer is.
 *
 * The catalogue draws its own bordered anchor with the same shape (`catalog/page.tsx:181-190`);
 * it should adopt this component, which is a one-line change for that page's owner. A shared
 * primitive in `@pharmaos/ui` is the design lane's file, so this stays in the app until that
 * move happens - one component, not two that happen to match.
 */
export function ExportLink({
  href,
  className,
  children,
}: {
  href: string;
  /** Layout only: where the control sits in its own row. Shape belongs to the component. */
  className?: string;
  children: ReactNode;
}) {
  return (
    <a
      href={href}
      className={
        'inline-flex min-h-11 items-center justify-center rounded-md border border-border px-3 py-2 ' +
        // THE FLOOR KEYS TO THE POINTER, NOT TO THE WINDOW. `sm:min-h-0` dropped the 44px minimum at 640px and
        // up, which is a statement about a laptop and not about the thing in front of the person: a tablet held
        // in two hands, or a touch screen on a counter, is 1024px wide and has a finger. The gate measured the
        // reports export at 90x40 on a 1440px viewport with a coarse pointer - the size the class was supposed
        // to prevent, in the configuration it never considered. `pointer-fine` says what the rule meant: the
        // minimum drops when the thing pressing is a mouse.
        // THE INK TOKEN, NOT THE FILL TOKEN. `primary-600` is a FILL in the dark theme - #2563eb, chosen
        // so a white label on it measures 5.17:1 - and the same number used as ink on the dark surface
        // measures 3.43:1, below the floor and inconsistent with every other accent on the screen, which
        // is lightened to #93c5fd. `primary-700` is the ink in dark (7.4:1 on the badge it was tuned for)
        // and a darker blue than the fill in light, so one token is right in both themes.
        'text-sm font-medium text-primary-700 hover:bg-primary-50 precise:min-h-0 ' +
        (className ?? '')
      }
    >
      {children}
    </a>
  );
}
