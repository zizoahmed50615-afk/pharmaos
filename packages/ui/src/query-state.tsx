'use client';

import * as React from 'react';

import { Button } from './button';
import { EmptyState } from './empty-state';
import { Spinner } from './spinner';

export interface QueryStateProps {
  /** The list query is still loading its first page. */
  isLoading: boolean;
  /** The list query failed — renders a translated error + retry instead of
   * an "empty" state (network failure must never look like no-data). */
  isError: boolean;
  // OPTIONAL, BECAUSE SOME FAILURES HAVE NOTHING TO RETRY. A permission refusal is the case that
  // forced it: the screen used to offer a retry beside a sentence saying the read will refuse this
  // person every time, which is a control that lies about what the screen can do.
  onRetry?: () => void;
  /** Data arrived but the list is empty. */
  isEmpty: boolean;
  emptyText: string;
  /** Optional second line under the empty message: the mechanic, when the state needs one. */
  emptyDescription?: string;
  /** Optional CTA rendered under the empty message. */
  emptyAction?: React.ReactNode;
  /** Error text for the message (caller translates via formatApiErrorMessage). */
  errorText: string;
  /** Injected retry label (caller translates — e.g. t('common.retry')). */
  retryLabel: string;
  /** Rendered when loaded and non-empty. */
  children: React.ReactNode;
}

/**
 * The three states every list owes its user (CLAUDE.md UX rules): loading /
 * error-with-retry / empty-with-message. Replaces the repeated
 * `data ?? []`-renders-as-empty pattern across pages.
 */
export function QueryState({
  isLoading,
  isError,
  onRetry,
  isEmpty,
  emptyText,
  emptyDescription,
  emptyAction,
  errorText,
  retryLabel,
  children,
}: QueryStateProps) {
  if (isLoading) {
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    );
  }
  if (isError) {
    // C2-4, from the score: at 390 a failed list was a card 200px tall at the top of an
    // 844px screen with 450px of empty surface under it, which reads as a page that stopped
    // loading rather than one that failed and is waiting. The panel takes the height it is
    // given and centres, so the sentence and its retry sit where the eye looks for them
    // instead of floating above a void.
    return (
      <div className="flex flex-col items-center justify-center gap-3 py-10 text-center max-sm:min-h-[var(--empty-min-h)]">
        {/* THE FAILURE IS ANNOUNCED, NOT ONLY PAINTED. This <p> carried the sentence in text-danger and
            no live region carried it, so a screen reader heard nothing from the one state that exists to
            say the screen failed: the only live region on a failed list was the toaster host, empty because
            nothing had been toasted. role="alert" is the message element itself, not the panel, so the
            announcement is the sentence and not the retry control's label; it fires when the error branch
            mounts or when the sentence changes, and a plain re-render does not repeat it. */}
        <p role="alert" className="text-sm font-medium text-danger">
          {errorText}
        </p>
        {/* C2-2: this is the control a person reaches for when the screen has already failed,
            and it was 36 tall on a phone while every other control on the page was 44. */}
        {/* THE FLOOR FOLLOWS THE FINGER, NOT THE VIEWPORT'S NAME. This was `max-sm:h-11`: the
            compact 36px control came back at 640, so a tablet at 768 - a finger device - was handed
            a mouse-sized retry. The floor holds up to 1024, where the arms are desktop widths and
            target size is recorded rather than failed. Fixed here, in the rule, not per screen.
            These four lines were written as a `//` comment in this children position, so JSX read them
            as literal text and every failed list in the product printed them above the retry button. */}
        {onRetry ? (
          <Button variant="outline" size="sm" className="max-lg:h-11" onClick={onRetry}>
            {retryLabel}
          </Button>
        ) : null}
      </div>
    );
  }
  if (isEmpty) {
    // THE EMPTY BRANCH IS THE PRIMITIVE, not a second, quieter implementation of it. Every list
    // screen in the app reaches this branch - tills, notifications, alerts, customers, catalog,
    // receivables, finance, compliance - so a bare <p> here was eight screens showing one grey
    // line with no glyph and no next step. The message and the action are the same two things
    // EmptyState draws; passing them through keeps every caller's copy exactly as it was.
    return (
      <EmptyState compact title={emptyText} description={emptyDescription} action={emptyAction} />
    );
  }
  return <>{children}</>;
}
