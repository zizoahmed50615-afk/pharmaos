'use client';

/**
 * THE LAST THING BETWEEN A PAGE'S RENDER ERROR AND AN EMPTY WINDOW.
 *
 * Measured 2026-12-19, on this tree: `?plant=empty` answers one endpoint 200 with a payload
 * whose shape the page did not expect, the page throws during render, and because nothing
 * above it caught the throw React unmounted the whole root - no header, no rail, no tabs, no
 * write controls, an empty body, at 1440 AND at 390. Two screens did it: the cashier's Z
 * panel (`z.cash_in_session.total` on `data: []`) and the tills status screen (`status.name`
 * on `data: []`).
 *
 * Both of those are fixed where they belong - each reads its response through a shape check
 * now, and each has its own failure branch with a retry. This is the net underneath, for the
 * page that has not been written yet: a response the app cannot parse must not be able to
 * take the application away, because a 200 carries no error the request pipeline can see, so
 * there is no banner, no retry and no clue for the person at the counter.
 *
 * It renders INSIDE the shell, so the frame survives and only the page's region is replaced.
 * The sentence says the page could not be drawn and names the way out; the retry re-mounts
 * the region, which is the same act as reloading except that it keeps the shell, the tabs and
 * an unfinished sale.
 */
import * as React from 'react';

import { Button } from '@pharmaos/ui';

interface Props {
  children: React.ReactNode;
  /** Translated sentence for the failure. The shell passes the app's own copy. */
  message: string;
  /** Translated label for the retry control. */
  retryLabel: string;
}

interface State {
  failed: boolean;
  /** Bumped by the retry, so the region re-mounts instead of re-rendering the same throw. */
  attempt: number;
}

export class PageBoundary extends React.Component<Props, State> {
  override state: State = { failed: false, attempt: 0 };

  static getDerivedStateFromError(): Partial<State> {
    return { failed: true };
  }

  override componentDidCatch(error: unknown) {
    // The shell has no console of its own and a swallowed error is how a class of defect
    // survives: leave the trace where a diagnostic bundle can pick it up.
    console.error('page render failed', error);
  }

  override render() {
    if (!this.state.failed) {
      return <React.Fragment key={this.state.attempt}>{this.props.children}</React.Fragment>;
    }
    return (
      <div
        data-page-boundary=""
        className="mx-auto flex max-w-md flex-col items-center gap-3 py-12 text-center"
      >
        <p role="alert" className="text-sm font-medium text-danger">
          {this.props.message}
        </p>
        <Button
          variant="outline"
          onClick={() => this.setState((s) => ({ failed: false, attempt: s.attempt + 1 }))}
        >
          {this.props.retryLabel}
        </Button>
      </div>
    );
  }
}
