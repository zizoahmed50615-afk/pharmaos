// The exit semantics of a capture pass, asserted as EXIT CODES rather than as printed sentences.
//
// "A gate's message is not its guard": the refusal lives in the exit expression, not in the sentence a
// reader finds in a log. So these tests assert what the function DOES to the process, not what it says.
import { describe, expect, it, vi } from 'vitest';

import { sweepVerdict } from '../../harness/sweep-verdict.mjs';

const io = (): { exit: ReturnType<typeof vi.fn>; stderr: ReturnType<typeof vi.fn> } => {
  const exit = vi.fn();
  const stderr = vi.fn();
  return { exit, stderr };
};

describe('sweepVerdict', () => {
  it('a sweep that ran and passed does not stop the pass', () => {
    const { exit } = io();
    expect(sweepVerdict('bidi', { status: 0 }, { ...io(), exit })).toBe('pass');
    expect(exit).not.toHaveBeenCalled();
  });

  it('a sweep that found something is RED and does not stop the pass', () => {
    const { exit } = io();
    // A FINDING IS A ROW. This case used to pass `{status: 1}` with no output and expect
    // 'red', which asserted the wrong thing: a nonzero exit with nothing printed is a
    // sweep that measured nothing, and calling it red is how a crashed instrument gets
    // read as a product finding. The row is what makes it evidence, so the test prints
    // one, in the shape the sweeps actually emit.
    const sweep = { status: 1, stdout: 'bidi at 390px: 2 mirrored runs\n' };
    expect(sweepVerdict('bidi', sweep, { ...io(), exit })).toBe('red');
    // The whole point: a red gate is a fact about the product, not a capture failure.
    expect(exit).not.toHaveBeenCalled();
  });

  it('a sweep that exited nonzero without printing a row is CRASHED, not red', () => {
    const { exit } = io();
    // The direction that matters: no rows means the instrument measured nothing, so the
    // result is not a finding and must not reach a reader as one.
    expect(sweepVerdict('bidi', { status: 1, stdout: '' }, { ...io(), exit })).toBe('crashed');
    expect(exit).toHaveBeenCalledWith(1);
  });

  it('a sweep that never started is NOT RUN and exits 1', () => {
    const { exit } = io();
    expect(sweepVerdict('bidi', { error: new Error('spawn failed') }, { ...io(), exit })).toBe(
      'not-run',
    );
    expect(exit).toHaveBeenCalledWith(1);
  });

  it('a sweep killed by a signal is NOT RUN and exits 1', () => {
    const { exit } = io();
    expect(sweepVerdict('bidi', { status: null, signal: 'SIGTERM' }, { ...io(), exit })).toBe(
      'not-run',
    );
    expect(exit).toHaveBeenCalledWith(1);
  });

  it('a sweep that ended without a status is NOT RUN and exits 1', () => {
    const { exit } = io();
    expect(sweepVerdict('bidi', { status: null }, { ...io(), exit })).toBe('not-run');
    expect(exit).toHaveBeenCalledWith(1);
  });
});
