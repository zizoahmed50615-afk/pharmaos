/**
 * The device's copy of the till's draft (the fast one, not the true one).
 *
 * cart-persistence.ts already keeps every tab's cart on the device so a reload
 * brings the lines back. What it cannot say is whose cart it was, when it was
 * last touched, or whether the server has a newer answer - and a restore has to
 * say all three ("draft from Mostafa, 14:20"). This is that small envelope,
 * stored beside the lines.
 *
 * The rules, all of them visible in the tests:
 *
 * - TWELVE HOURS, the same clock the server runs. A device copy that outlives
 *   the server's draft restores a cart the till no longer has.
 * - THE SERVER WINS. This copy is read only when the server could not answer at
 *   all (offline, restart before the network is up), and the banner says so.
 * - NEVER THROWS. A full disk or a refused write must not stop the POS from
 *   opening; the cashier keeps selling in memory.
 */

import type { ParkedSaleCartLine } from './api';
import type { StorageLike } from './cart-persistence';
import { DRAFT_TTL_MS } from './pos-draft';

/** One key for the till's draft. The lines stay in the cart payload; this is the envelope. */
export const DRAFT_STORAGE_KEY = 'pharmaos.pos.draft';

export const DRAFT_STORAGE_VERSION = 1;

export interface StoredDraft {
  version: number;
  draftId: string;
  cashierName: string;
  lastModifiedAt: string;
  lines: ParkedSaleCartLine[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** Read the device's copy of the draft, or null when there is none worth using. */
export function readStoredDraft(
  storage: StorageLike | null,
  now: number = Date.now(),
): StoredDraft | null {
  try {
    const raw = storage!.getItem(DRAFT_STORAGE_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed)) return null;
    if (parsed.version !== DRAFT_STORAGE_VERSION) return null;
    if (typeof parsed.draftId !== 'string' || parsed.draftId === '') return null;
    if (typeof parsed.lastModifiedAt !== 'string') return null;
    if (typeof parsed.cashierName !== 'string') return null;
    if (!Array.isArray(parsed.lines) || parsed.lines.length === 0) return null;
    const saved = Date.parse(parsed.lastModifiedAt);
    if (!Number.isFinite(saved) || now - saved > DRAFT_TTL_MS) return null;
    return {
      version: DRAFT_STORAGE_VERSION,
      draftId: parsed.draftId,
      cashierName: parsed.cashierName,
      lastModifiedAt: parsed.lastModifiedAt,
      lines: parsed.lines as ParkedSaleCartLine[],
    };
  } catch {
    return null;
  }
}

/** Write the device's copy. Returns whether it landed. */
export function writeStoredDraft(
  storage: StorageLike | null,
  draft: Omit<StoredDraft, 'version'>,
): boolean {
  try {
    storage!.setItem(
      DRAFT_STORAGE_KEY,
      JSON.stringify({ version: DRAFT_STORAGE_VERSION, ...draft }),
    );
    return true;
  } catch {
    return false;
  }
}

/** Forget the device's copy: the sale completed, the draft was discarded, or it expired. */
export function clearStoredDraft(storage: StorageLike | null): boolean {
  try {
    storage!.removeItem(DRAFT_STORAGE_KEY);
    return true;
  } catch {
    return false;
  }
}

/** `window.localStorage`, or null in the server render. */
export function draftStorage(): StorageLike | null {
  return typeof window === 'undefined' ? null : window.localStorage;
}
