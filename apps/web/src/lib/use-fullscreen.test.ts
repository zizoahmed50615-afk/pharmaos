// @vitest-environment jsdom
/**
 * The way into fullscreen (plan item 12).
 *
 * The hook only observed the browser's state until item 12, so nothing in the
 * product could enter it - a counter on a touch screen has no F11. These are the
 * three things that can go wrong with the way in: asking for it when already in,
 * giving it back when already out, and the browser refusing the request.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { isFullscreen, setFullscreen } from './use-fullscreen';

const asFullscreen = (on: boolean) => {
  Object.defineProperty(document, 'fullscreenElement', {
    configurable: true,
    get: () => (on ? document.documentElement : null),
  });
};

afterEach(() => {
  asFullscreen(false);
  vi.restoreAllMocks();
});

describe('fullscreen state', () => {
  it('fullscreen.null-document-is-not-fullscreen', () => {
    expect(isFullscreen(null)).toBe(false);
  });

  it('fullscreen.reads-the-document', () => {
    asFullscreen(false);
    expect(isFullscreen(document)).toBe(false);
    asFullscreen(true);
    expect(isFullscreen(document)).toBe(true);
  });
});

describe('entering and leaving', () => {
  it('fullscreen.asks-only-when-it-has-to', async () => {
    const request = vi.fn(async () => undefined);
    const exit = vi.fn(async () => undefined);
    Object.defineProperty(document.documentElement, 'requestFullscreen', {
      configurable: true,
      value: request,
    });
    Object.defineProperty(document, 'exitFullscreen', { configurable: true, value: exit });

    asFullscreen(false);
    await setFullscreen(true);
    expect(request).toHaveBeenCalledTimes(1);
    expect(exit).not.toHaveBeenCalled();

    // Already in: asking again is a second request the browser would reject.
    asFullscreen(true);
    await setFullscreen(true);
    expect(request).toHaveBeenCalledTimes(1);

    await setFullscreen(false);
    expect(exit).toHaveBeenCalledTimes(1);

    // Already out: nothing to exit.
    asFullscreen(false);
    await setFullscreen(false);
    expect(exit).toHaveBeenCalledTimes(1);
  });

  it('fullscreen.a-refusal-does-not-reach-the-click-handler', async () => {
    // The browser refuses without a user gesture, and a kiosk may refuse
    // outright. The state comes from fullscreenchange, so a refusal has to be
    // swallowed here rather than thrown at the button.
    Object.defineProperty(document.documentElement, 'requestFullscreen', {
      configurable: true,
      value: vi.fn(async () => {
        throw new TypeError('API can only be initiated by a user gesture');
      }),
    });
    asFullscreen(false);
    await expect(setFullscreen(true)).resolves.toBeUndefined();
    expect(isFullscreen(document)).toBe(false);
  });
});
