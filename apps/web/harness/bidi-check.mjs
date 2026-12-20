// The bidi check, as one self-contained expression, so the pack and a probe run the
// SAME code. A check that is copied into a probe proves the copy.
//
// For every text node that mixes Arabic with a Latin run, each Latin run's characters
// are measured one at a time and must sit left to right in logical order on one line.
// A run that comes apart or reads backwards is a violation, with the string, the run
// and the x positions attached. It cannot see a placeholder - that has no text node to
// range over - so a field's own direction governs its hint.
export const BIDI_CHECK = `  // A bidi check that does not need a human eye: for every text node that mixes
  // Arabic with a Latin run, the characters of each Latin run are measured one by
  // one, and they must sit left to right in logical order on one line. A run that
  // comes apart, or that reads backwards, is a violation with the string and the x
  // positions attached. This is what a frame showed by eye when the POS serial field
  // laid its Arabic hint out left to right; it is here so the next one is caught by a
  // pack instead. A placeholder has no text node to range over, so this covers
  // rendered text only - the field's own direction is what governs its hint.
(() => {
    const ARABIC = /[\u0600-\u06ff]/;
    const LATIN = /[A-Za-z0-9]/;
    const violations = [];
    let checked = 0;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      const text = node.textContent || '';
      if (!ARABIC.test(text) || !LATIN.test(text)) continue;
      const host = node.parentElement;
      if (!host) continue;
      const cs = getComputedStyle(host);
      if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') continue;
      const rect = host.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;
      const range = document.createRange();
      const measured = [];
      for (let i = 0; i < text.length; i += 1) {
        range.setStart(node, i);
        range.setEnd(node, i + 1);
        const r = range.getBoundingClientRect();
        measured.push({ ch: text[i], x: r.left, y: Math.round(r.top), w: r.width });
      }
      checked += 1;
      let run = [];
      const flush = () => {
        if (run.length < 2) { run = []; return; }
        const sameLine = run.every((c) => c.y === run[0].y);
        const ascending = run.every((c, i) => i === 0 || c.x > run[i - 1].x - 0.5);
        if (!sameLine || !ascending) {
          violations.push({
            text: text.replace(/\\s+/g, ' ').trim().slice(0, 80),
            run: run.map((c) => c.ch).join(''),
            xs: run.map((c) => Math.round(c.x)),
            ys: run.map((c) => c.y),
            sameLine,
            ascending,
            path: (() => { const cls = (host.className || '').toString().trim().split(/\\s+/).filter(Boolean).slice(0, 2).join('.'); return host.tagName.toLowerCase() + (cls ? '.' + cls : ''); })(),
          });
        }
        run = [];
      };
      for (const c of measured) {
        if (LATIN.test(c.ch)) run.push(c);
        else flush();
      }
      flush();
    }
    // THE SECOND QUESTION, WHICH THIS CHECK WAS NOT ASKING. The loop above measures runs of
    // LETTERS, so it never saw a file name come apart: "(.license)" broke into the run "license"
    // (in order, so it passed) while the dot painted at the wrong end, and
    // "activate-pharmaos.bat" broke at its hyphens into three runs that each read correctly. The
    // rendered string was inside-out and the sweep scored zero, on a screen whose instructions a
    // pharmacist copies rather than reads.
    //
    // A token is a run of code characters - letters, digits, dot, hyphen, underscore, slash - that
    // either starts with a dot or contains a separator BETWEEN alphanumerics. A sentence's own
    // full stop is not a token separator ("ETA." is an RTL sentence ending, and its period
    // belongs at the line's end); a dotfile and a file name are.
    const TOKEN = /\\.?[A-Za-z0-9][A-Za-z0-9._\\-\\/]*/g;
    const tokenViolations = [];
    let tokensChecked = 0;
    const twalker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (twalker.nextNode()) {
      const node = twalker.currentNode;
      const text = node.textContent || '';
      if (!text) continue;
      const host = node.parentElement;
      if (!host) continue;
      const cs = getComputedStyle(host);
      if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') continue;
      const box = host.getBoundingClientRect();
      if (box.width === 0 || box.height === 0) continue;
      TOKEN.lastIndex = 0;
      let m;
      while ((m = TOKEN.exec(text)) !== null) {
        const token = m[0];
        const isDotfile = token.startsWith('.');
        const hasInnerSeparator = /[A-Za-z0-9][._\\-\\/][A-Za-z0-9]/.test(token);
        if (!isDotfile && !hasInnerSeparator) continue;
        const range = document.createRange();
        const chars = [];
        for (let i = 0; i < token.length; i += 1) {
          const at = m.index + i;
          range.setStart(node, at);
          range.setEnd(node, at + 1);
          const r = range.getBoundingClientRect();
          chars.push({ ch: token[i], x: r.left, y: Math.round(r.top) });
        }
        tokensChecked += 1;
        const sameLine = chars.every((c) => c.y === chars[0].y);
        const ascending = chars.every((c, i) => i === 0 || c.x > chars[i - 1].x - 0.5);
        if (!sameLine || !ascending) {
          tokenViolations.push({
            text: text.replace(/\\s+/g, ' ').trim().slice(0, 80),
            token,
            xs: chars.map((c) => Math.round(c.x)),
            sameLine,
            ascending,
          });
        }
      }
    }
    const all = violations.concat(tokenViolations.map((t) => ({ ...t, kind: 'token' })));
    return {
      checked,
      tokensChecked,
      violations: all.slice(0, 8),
      violationCount: all.length,
      tokenViolationCount: tokenViolations.length,
    };
})()`;
