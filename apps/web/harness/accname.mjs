/**
 * THE ACCESSIBLE NAME, BY THE SPEC'S OWN ORDER, WITH THE RUNG THAT ANSWERED.
 *
 * The pack recorded `name: aria-label || textContent || placeholder` - three rungs, one of which always
 * answers. A four-rung fallback cannot fail: a control with no name and a control with a good one wrote
 * the same field, so an assertion on it could not tell them apart, and the purchases lane reported a
 * `name` finding that "could not have failed" because the value was always there. That is the pack
 * equivalent of a state that pins a dictionary sentence - an instrument that cannot fail.
 *
 * So the chain is the accessible-name algorithm's order and nothing else:
 *   aria-label            the author's own words for the control
 *   aria-labelledby       the text of the ids it names
 *   label                 a <label for> or an ancestor <label>
 *   content               ONLY for the elements the spec gives a name from content (button, link,
 *                         menuitem, tab, option, checkbox, radio) - a button's visible text IS its name
 *   none                  nothing, recorded as nothing
 *
 * `placeholder` is not in the chain at all: it is a description, not a name, and it is what made a text
 * field with no label look named. `textContent` is not in the chain for an input either, for the same
 * reason - it is the same defect wearing a different rung.
 *
 * The function is exported as source as well as as a function: PACK_EXPR interpolates the source, so the
 * bytes the browser evaluates are the bytes this file's test exercises. One definition, two consumers.
 */
export const accName = (el) => {
  const clean = (value) =>
    String(value == null ? '' : value)
      .replace(/\s+/g, ' ')
      .trim();
  const aria = clean(el.getAttribute('aria-label'));
  if (aria) return { name: aria, nameSource: 'aria-label' };
  const ids = clean(el.getAttribute('aria-labelledby'));
  if (ids) {
    const text = clean(
      ids
        .split(' ')
        .map((id) => (typeof document === 'undefined' ? null : document.getElementById(id)))
        .filter(Boolean)
        .map((node) => node.textContent)
        .join(' '),
    );
    if (text) return { name: text, nameSource: 'aria-labelledby' };
  }
  const labels = el.labels ? Array.prototype.slice.call(el.labels) : [];
  const labelText = clean(labels.map((label) => label.textContent).join(' '));
  if (labelText) return { name: labelText, nameSource: 'label' };
  const wrapping = typeof el.closest === 'function' ? el.closest('label') : null;
  if (wrapping && wrapping !== el) {
    const text = clean(wrapping.textContent);
    if (text) return { name: text, nameSource: 'label-wrapping' };
  }
  const tag = String(el.tagName || '').toLowerCase();
  const role = clean(el.getAttribute('role'));
  const nameFromContent =
    ['button', 'a', 'option'].indexOf(tag) >= 0 ||
    ['button', 'link', 'menuitem', 'tab', 'option', 'checkbox', 'radio'].indexOf(role) >= 0;
  if (nameFromContent) {
    const text = clean(el.textContent);
    if (text) return { name: text, nameSource: 'content' };
  }
  return { name: '', nameSource: 'none' };
};

/** The same function as source, for the expression the harness evaluates in the page. */
export const ACCNAME_SOURCE = accName.toString();
