/**
 * Which answer the import route gave, read from the field that names it.
 *
 * The route has three answers - a zero-write preview, a committed import, and an execute
 * that refused to write anything - and for a while a caller had to infer which one it got
 * from `dry_run` and `aborted`. Two booleans that only happen to agree with the answer is
 * how a preview gets read as a commit: the screen offers "apply" over a cart of numbers it
 * already applied, or shows a committed import as if nothing had been written.
 *
 * The server sets `outcome` on every path now. These two functions are the only place the
 * screen decides anything from it, so the decision is testable without a network and the
 * contradiction case - booleans that disagree with the named answer - has a name.
 */
import type { CatalogImportReport } from './api';

export function isAborted(report: CatalogImportReport): boolean {
  return report.outcome === 'aborted';
}

export function canApply(report: CatalogImportReport): boolean {
  // Only a preview of the current file may be applied, and only once.
  return report.outcome === 'preview';
}
