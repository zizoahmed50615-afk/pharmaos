/**
 * The dark block covers every token the light block defines (plan item 12,
 * round 2).
 *
 * The plan asks for one block that redefines the SAME variables. The failure
 * that follows a hand-maintained list is a colour added to :root and forgotten
 * in the dark block, which shows up as a light patch on a dark page. This reads
 * the stylesheet and fails on the first missing token, so the list cannot drift.
 *
 * COMMENTS IN globals.css ARE STRIPPED BEFORE ANYTHING IS PARSED, and that is not tidiness. A comment
 * may name a token ("unchanged from --text-faint: ..."), and a token named inside a comment used to
 * open a match that ran on to the next real semicolon and swallowed the declaration after it - so this
 * test reported --text-disabled missing from a dark block that declares it (31 Dec 2026, and it made
 * the JS check red on every open PR). Write comments freely: the reader ignores them.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const css = readFileSync(resolve(process.cwd(), 'src/app/globals.css'), 'utf8');

/** The declarations inside one CSS block, as name -> value. */
function declarationsIn(selector: string): Map<string, string> {
  const start = css.indexOf(selector);
  if (start === -1) throw new Error(`no block for ${selector}`);
  const open = css.indexOf('{', start);
  const close = css.indexOf('}', open);
  // COMMENTS COME OUT BEFORE THE DECLARATIONS ARE READ, AND THEY HAVE TO. The pattern below matches
  // `--name: value;` and a comment holds no semicolon of its own, so a token NAMED INSIDE A COMMENT
  // starts a match that runs on to the next real semicolon and swallows the declaration after it.
  // Measured 31 Dec 2026: the dark block declares --text-disabled, the comment above it said
  // "unchanged from --text-faint: ...", and this test reported --text-disabled missing. The stylesheet
  // was right and this reader was wrong, which is the one thing a gate must never be.
  const body = css.slice(open + 1, close).replace(/\/\*[\s\S]*?\*\//g, '');
  const out = new Map<string, string>();
  for (const match of body.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/g)) {
    out.set(match[1] as string, (match[2] as string).trim());
  }
  return out;
}

/** Only the tokens whose value is a colour: fonts and radii need no dark twin. */
/** Every token NAME a block declares, whatever its value's shape.
 *
 * The dark-blocks-nothing-new rule is about names: a token defined only in dark is a
 * colour that silently stays light. Comparing colour VALUES was the wrong instrument -
 * a light value that aliases another token (`var(--surface)`) is not a colour literal,
 * so the light block looked as though it lacked a token it defines, and the check went
 * red on a correct stylesheet. */
function tokenNames(selector: string): Set<string> {
  return new Set(declarationsIn(selector).keys());
}

function colourTokens(selector: string): Map<string, string> {
  const colours = new Map<string, string>();
  for (const [name, value] of declarationsIn(selector)) {
    if (/^#|^rgb|^hsl|^color-mix/.test(value)) colours.set(name, value);
  }
  return colours;
}

describe('dark tokens', () => {
  it('theme.dark-defines-every-light-token: no colour can silently stay light', () => {
    // THE ONE EXEMPTION, AND IT IS NOT A SCREEN COLOUR. --paper is the printer's page: globals.css says at the token
    // that "a printer's page is white in either theme", and the only rule that reads it is the print rule that
    // stops the roll's blank area being tinted. Giving it a dark value would either change nothing (the print rule
    // is the only reader) or make a printed receipt dark, so the rule this test enforces - every colour that
    // describes the SCREEN is defined in both blocks - is right and this token is outside it.
    const NOT_A_SCREEN_COLOUR = new Set(['--paper']);
    const light = colourTokens(':root');
    const dark = colourTokens("[data-theme='dark']");
    const missing = [...light.keys()].filter(
      (token) => !dark.has(token) && !NOT_A_SCREEN_COLOUR.has(token),
    );
    expect(missing).toEqual([]);
  });

  it('theme.dark-defines-nothing-the-light-block-does-not-know', () => {
    const light = tokenNames(':root');
    const dark = tokenNames("[data-theme='dark']");
    const extra = [...dark].filter((token) => !light.has(token));
    expect(extra).toEqual([]);
  });

  it('theme.warning-and-success-stay-apart-in-the-dark: the two the cashier reads', () => {
    const start = css.indexOf("[data-theme='dark']");
    const body = css.slice(start, css.indexOf('}', start));
    const value = (name: string) =>
      new RegExp(`${name}\\s*:\\s*([^;]+);`).exec(body)?.[1]?.trim() ?? '';
    const success = value('--success');
    const warning = value('--warning');
    const danger = value('--danger');
    expect(success).toBeTruthy();
    expect(warning).toBeTruthy();
    expect(new Set([success, warning, danger]).size).toBe(3);
  });

  it('theme.print-is-always-light: the receipt is black on white', () => {
    // The FIRST real print block, matched with its brace: the phrase also
    // appears in a comment, and a second print block further down belongs to
    // the receipt's own visibility rules, not to the tokens.
    const printStart = css.indexOf('@media print {');
    expect(printStart).toBeGreaterThan(-1);
    // Walk the braces rather than guessing at the closing text: the block holds
    // a nested selector, so the first '}' is not its end.
    const open = css.indexOf('{', printStart);
    let depth = 0;
    let end = open;
    for (let i = open; i < css.length; i += 1) {
      if (css[i] === '{') depth += 1;
      if (css[i] === '}') {
        depth -= 1;
        if (depth === 0) {
          end = i;
          break;
        }
      }
    }
    const printBody = css.slice(open, end);
    // The block must override the dark theme too, not only :root: a receipt
    // printed while the screen is dark is the case that matters.
    expect(printBody).toContain("[data-theme='dark']");
    expect(printBody).toContain('--page-bg: #ffffff');
    expect(printBody).toContain('--text: #0f172a');
    // --text-disabled IS DECLARED HERE AND WAS MEASURED BY NOTHING UNTIL 1 JAN 2027. It is the third of
    // its three declarations - :root light, [data-theme='dark'], and this print block - and the print
    // value is not either of the other two (#7d8896 against #86909e and #94a3b8) because disabled text on
    // paper needs more contrast than disabled text on a screen. Removing it left every theme test green,
    // which is why it is asserted here by name: the print block is the one place a reader cannot see the
    // value on a screen, so nothing but this line can notice it going missing.
    expect(printBody).toContain('--text-disabled: #7d8896');
  });
});
