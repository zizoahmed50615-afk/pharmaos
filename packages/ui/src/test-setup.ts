import '@testing-library/jest-dom/vitest';

/**
 * RESIZEOBSERVER, WHICH JSDOM DOES NOT HAVE.
 *
 * Ten of this package's tests failed on "ResizeObserver is not defined" the moment a component
 * measured its own overflow (overflow-fade.tsx:145, reached through Modal's scrolling body). jsdom
 * implements no layout, so it ships no ResizeObserver - and every browser this product runs in has
 * had one since 2020, so the absence is a fact about the test environment, not about the code.
 *
 * This stub is deliberately inert: it records nothing and fires nothing, because jsdom cannot
 * produce a resize. What the tests assert is the render path (the cue is drawn from the measured
 * edges, the dialog traps focus, Escape closes the top one), and none of that needs a real
 * observation. A test that wanted to assert the cue appearing after a resize must call the
 * callback itself, which this stub keeps a handle to.
 */
class ResizeObserverStub implements ResizeObserver {
  static instances: ResizeObserverStub[] = [];
  readonly targets: Element[] = [];
  constructor(public readonly callback: ResizeObserverCallback) {
    ResizeObserverStub.instances.push(this);
  }
  observe(target: Element): void {
    this.targets.push(target);
  }
  unobserve(target: Element): void {
    const index = this.targets.indexOf(target);
    if (index >= 0) this.targets.splice(index, 1);
  }
  disconnect(): void {
    this.targets.length = 0;
  }
  /** Fire the observer for every target, the way a layout change would. */
  trigger(): void {
    this.callback(
      this.targets.map((target) => ({ target }) as ResizeObserverEntry),
      this as unknown as ResizeObserver,
    );
  }
}

if (typeof globalThis.ResizeObserver === 'undefined') {
  globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;
}
