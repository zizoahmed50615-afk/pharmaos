function inspectPrefixes(value, path, issues) {
  if (!value || typeof value !== 'object') return;
  if (Array.isArray(value)) {
    value.forEach((item, index) => inspectPrefixes(item, `${path}[${index}]`, issues));
    return;
  }
  for (const [key, child] of Object.entries(value)) {
    if (key.endsWith('Prefix')) {
      const base = key.slice(0, -'Prefix'.length);
      const length = value[`${base}Length`];
      const truncated = value[`${base}Truncated`];
      if (
        typeof child !== 'string' ||
        !Number.isInteger(length) ||
        length < child.length ||
        truncated !== child.length < length
      ) {
        issues.push(`${path}.${key} has an unmarked or inconsistent prefix`);
      }
    }
    inspectPrefixes(child, `${path}.${key}`, issues);
  }
}

function requireArrayItemsWithPrefix(items, key, label, issues) {
  if (!Array.isArray(items)) {
    issues.push(`${label} is missing`);
    return;
  }
  for (const [i, item] of items.entries()) {
    if (
      !item ||
      typeof item !== 'object' ||
      typeof item[key] !== 'string' ||
      Object.hasOwn(item, key === 'textPrefix' ? 'text' : 'name')
    ) {
      issues.push(`${label}[${i}] has no explicit ${key} field`);
    }
  }
}

export function validatePackText(pack, actualBodyText) {
  const issues = [];
  if (typeof actualBodyText !== 'string') {
    issues.push('the live page body text could not be read');
  } else if (
    typeof pack?.bodyText !== 'string' ||
    pack.bodyText !== actualBodyText ||
    pack.bodyTextLength !== actualBodyText.length ||
    pack.bodyTextTruncated !== false
  ) {
    issues.push('bodyText is not the complete live page text');
  }

  requireArrayItemsWithPrefix(pack?.elements, 'textPrefix', 'elements', issues);
  requireArrayItemsWithPrefix(pack?.focusOrder, 'namePrefix', 'focusOrder', issues);
  requireArrayItemsWithPrefix(pack?.liveRegions, 'textPrefix', 'liveRegions', issues);
  for (const [i, group] of (pack?.duplicates?.text ?? []).entries()) {
    if (typeof group?.text !== 'string' || group.textLength !== group.text.length) {
      issues.push(`duplicates.text[${i}] is not complete or has no matching length`);
    }
  }
  inspectPrefixes(pack, 'pack', issues);
  return { ok: issues.length === 0, issues };
}
