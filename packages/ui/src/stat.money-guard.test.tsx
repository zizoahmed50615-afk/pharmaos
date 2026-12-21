import { render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

/**
 * THE GUARD THAT REFUSES A MONEY FIGURE WITH NO FORMATTER, PROVED TO STILL FIRE.
 *
 * `Stat` throws when it is handed `money` and no formatter is registered, because printing the raw amount
 * would be the weak contract wearing the strong one's clothes. `src/app/providers.tsx` registers the app's
 * formatter once, and `test/setup.ts` registers it too so a render test that mounts a page outside that root
 * renders what the product prints.
 *
 * That global registration is exactly how a guard stops being watched: with a formatter set everywhere, no
 * test can reach the refusal by accident any more, and a guard nobody can show failing is a guard nobody has
 * proved works. So this file reaches it on purpose, through a fresh module registry where nothing has been
 * registered, and proves both directions - refused with no formatter, rendered with one.
 */
describe('Stat, money and the formatter guard', () => {
  it('stat.money-without-a-formatter-is-refused', async () => {
    vi.resetModules();
    const { Stat } = await import('./stat');
    expect(() =>
      render(<Stat label="الإجمالي" money={{ amount: '10', currency: 'EGP' }} />),
    ).toThrow(/before any formatter was registered/);
  });

  it('stat.money-with-a-formatter-is-rendered-through-it', async () => {
    vi.resetModules();
    const { Stat, setMoneyFormatter } = await import('./stat');
    setMoneyFormatter((amount, currency) => `${amount} ${currency}`);
    const { container } = render(
      <Stat label="الإجمالي" money={{ amount: '10', currency: 'EGP' }} />,
    );
    expect(container.textContent).toContain('10 EGP');
  });
});
