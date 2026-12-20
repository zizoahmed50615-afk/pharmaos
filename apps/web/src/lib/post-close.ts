/**
 * What the Z screen says about money that moved after the drawer closed.
 *
 * The frozen figures never move, so the same report printed at two times can honestly show two
 * different post-close figures. A document that changes silently is a claim; one that dates
 * itself is a record - which is why every sentence here carries `as_of`, and why there is no
 * branch that prints the figure alone.
 *
 * The third case is the one worth pinning: `null` means the API did not report the figure at
 * all, and the screen must say NOTHING rather than «لا حركة بعد الإغلاق». A zero is a fact about
 * the drawer; silence is a fact about the response, and the two are not interchangeable.
 */
import type { PostCloseMovement } from './api';

export type PostCloseLine =
  | { kind: 'none' }
  | {
      kind: 'moved';
      key: 'cashier.post_close_alert';
      params: { count: string; amount: string; at: string };
    }
  | { kind: 'still'; key: 'cashier.post_close_none'; params: { at: string } };

export function postCloseLine(
  postClose: PostCloseMovement | null | undefined,
  amount: (value: string) => string,
  at: (value: string) => string,
): PostCloseLine {
  if (!postClose) return { kind: 'none' };
  if (postClose.count > 0) {
    return {
      kind: 'moved',
      key: 'cashier.post_close_alert',
      params: {
        count: String(postClose.count),
        amount: amount(postClose.cash_total),
        at: at(postClose.as_of),
      },
    };
  }
  return { kind: 'still', key: 'cashier.post_close_none', params: { at: at(postClose.as_of) } };
}
