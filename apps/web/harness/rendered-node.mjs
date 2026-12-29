/** Responsive routes can keep both desktop and mobile copies in the DOM. Select
 * the in-viewport copy the user can see, not the first DOM match. Keep this
 * function self-contained so the capture runner can evaluate it in Chrome.
 *
 * THE TYPES ARE WRITTEN OUT because this file is JavaScript: without them
 * `matches` is inferred from its default as `() => boolean`, and a caller passing
 * a predicate on the node - which is the whole point of the parameter - fails
 * `tsc --noEmit` while running perfectly. The tree was "clean" and did not
 * compile, and only the gate that runs the compiler could say so.
 *
 * @param {string} selector
 * @param {(node: Element) => boolean} [matches]
 * @param {ParentNode} [root]
 * @returns {Element | undefined}
 */
export function renderedNode(selector, matches = () => true, root = document) {
  return Array.from(root.querySelectorAll(selector)).find((node) => {
    if (!matches(node) || node.closest('[hidden],[aria-hidden="true"]')) return false;
    const box = node.getBoundingClientRect();
    if (
      !box.width ||
      !box.height ||
      box.bottom <= 0 ||
      box.right <= 0 ||
      box.top >= window.innerHeight ||
      box.left >= window.innerWidth
    )
      return false;
    const style = getComputedStyle(node);
    return style.display !== 'none' && style.visibility === 'visible';
  });
}
