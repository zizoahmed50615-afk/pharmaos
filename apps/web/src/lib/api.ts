/**
 * Typed API client — unified ApiResponse envelope (packages/shared).
 * Cookies are first-party via the Next.js rewrite proxy to 127.0.0.1.
 * Mutating requests carry the CSRF header (double-submit pattern).
 */

import type { ApiResponse } from '@pharmaos/shared';

import type { ReviewBasis } from './ddi-claim';
import { getLocale } from './format';
import { clearIdempotencyKey, idempotencyKeyFor } from './idempotency';

export class ApiRequestError extends Error {
  constructor(
    public readonly code: string,
    message: string,
    /** The envelope's `error.details`, when the API sent any (e.g. the password
     *  policy's list of violated rule codes, which the form translates). */
    public readonly details?: unknown,
    /**
     * THE STATUS THE API ANSWERED WITH, which this error used to throw away.
     *
     * The envelope's code is not the whole answer: the maintenance gate and a dead database
     * both answer 503 with a code of their own, and the only thing that tells a screen "come
     * back in a moment, the sale is safe" from "this request was wrong" is the status and the
     * Retry-After beside it. `undefined` when no response arrived at all (the local service is
     * down), which is a different state from any status.
     */
    public readonly status?: number,
    /** `Retry-After` in seconds, when the API said when it would answer (503, 429). */
    public readonly retryAfterSeconds?: number | null,
  ) {
    super(message);
  }
}

/**
 * `Retry-After`, as the seconds it asks for.
 *
 * The header is either a delay in seconds ("2") or an HTTP date, and the API's maintenance gate
 * sends the first. A value this cannot read is null rather than a guess: a screen that invents a
 * wait and then retries into a server that is still down has taught the cashier to distrust it.
 */
export function retryAfterSeconds(
  header: string | null | undefined,
  now = Date.now(),
): number | null {
  const value = (header ?? '').trim();
  if (value === '') return null;
  if (/^\d+$/.test(value)) return Number(value);
  const at = Date.parse(value);
  if (Number.isNaN(at)) return null;
  return Math.max(0, Math.ceil((at - now) / 1000));
}

function readCsrfCookie(): string | null {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(/(?:^|;\s*)pharmaos_csrf=([^;]+)/);
  return match?.[1] ?? null;
}

let refreshPromise: Promise<boolean> | null = null;

async function tryRefreshToken(): Promise<boolean> {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    try {
      const res = await fetch('/api/v1/auth/refresh', {
        method: 'POST',
        credentials: 'include',
      });
      if (!res.ok) return false;
      const data = (await res.json()) as ApiResponse<unknown>;
      return !!data?.success;
    } catch {
      return false;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}

/**
 * The body as a stable string, or null when it cannot be canonicalised.
 *
 * A FormData upload has no stable serialisation here (every request gets a fresh
 * multipart boundary), so it gets NO key rather than a key that changes on every
 * attempt and pretends to protect a retry it cannot.
 */
function idempotencySignature(body: BodyInit | null | undefined): string | null {
  if (body === undefined || body === null) return '';
  if (typeof body === 'string') return body;
  return null;
}

export async function apiFetch<T>(path: string, init?: RequestInit, isRetry = false): Promise<T> {
  const method = init?.method ?? 'GET';
  const headers = new Headers(init?.headers);
  // Server-side fallback messages follow the request language (wave هـ).
  headers.set('Accept-Language', getLocale());
  // FormData sets its own multipart boundary — never override it (catalog import).
  if (
    !headers.has('Content-Type') &&
    init?.body &&
    !(typeof FormData !== 'undefined' && init.body instanceof FormData)
  ) {
    headers.set('Content-Type', 'application/json');
  }
  // EVERY mutating request carries a retry key, minted in one place (lib/idempotency.ts)
  // and sent as the header the server accepts everywhere. This is the whole fix for the
  // class of defect that made refunds and parked sales impossible from the interface:
  // two routes expected a header, their callers sent only a body, and the server answered
  // 400 while the screen said it worked. A caller that sets the header itself keeps it.
  let idempotencyScope: string | null = null;
  if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
    const csrf = readCsrfCookie();
    if (csrf) headers.set('X-CSRF-Token', csrf);
    if (!headers.has('Idempotency-Key')) {
      const signature = idempotencySignature(init?.body);
      if (signature !== null) {
        idempotencyScope = `${method} ${path}`;
        headers.set('Idempotency-Key', idempotencyKeyFor(idempotencyScope, signature));
      }
    }
  }

  let response: Response;
  try {
    response = await fetch(path, { ...init, headers, credentials: 'include' });
  } catch {
    // The local API is unreachable (device service down, proxy not ready).
    // Surface it as a stable code so the shell renders an actionable error
    // screen with a retry button instead of hanging on the spinner forever.
    throw new ApiRequestError('E-SYS-001', 'Local service unreachable.');
  }
  let body: ApiResponse<T> | null = null;
  try {
    body = (await response.json()) as ApiResponse<T>;
  } catch {
    body = null;
  }
  const isAuthError = response.status === 401 || body?.error?.code === 'E-AUTH-001';
  if (
    !isRetry &&
    isAuthError &&
    !path.startsWith('/api/v1/auth/login') &&
    !path.startsWith('/api/v1/auth/refresh')
  ) {
    const ok = await tryRefreshToken();
    if (ok) {
      return apiFetch<T>(path, init, true);
    }
    if (typeof window !== 'undefined' && !window.location.pathname.startsWith('/login')) {
      window.location.href = '/login';
    }
  }

  if (!body || !body.success || body.data === undefined) {
    throw new ApiRequestError(
      body?.error?.code ?? 'E-SYS-001',
      body?.error?.message ?? '',
      (body?.error as { details?: unknown } | undefined)?.details,
      // THE TWO FACTS THE ENVELOPE DOES NOT CARRY. A 503 from the maintenance gate and a 503
      // from a dead database are the same status and different promises; the Retry-After is
      // what lets a screen say when instead of "something went wrong".
      response.status,
      retryAfterSeconds(response.headers.get('Retry-After')),
    );
  }
  // The attempt landed, so the next identical request is a NEW request, not a replay
  // of this one. A failure keeps the key: that is what makes a retry after a timeout
  // land on the document the server may already have created.
  if (idempotencyScope !== null) clearIdempotencyKey(idempotencyScope);
  return body.data;
}

/**
 * One integer from a counter endpoint (plan item 18).
 *
 * A read that comes back without a count REJECTS rather than resolving to 0.
 * A counter is a number the pharmacist acts on (an expired batch left on the
 * shelf), so a missing answer must never be dressed up as "nothing to do".
 */
export async function getCounterCount(path: string): Promise<number> {
  const data = await apiFetch<{ count?: number }>(path);
  const count = data?.count;
  if (typeof count !== 'number' || !Number.isFinite(count)) {
    throw new ApiRequestError('E-SYS-001', 'Counter endpoint returned no count.');
  }
  return count;
}

export interface SessionUser {
  id: string;
  username: string;
  full_name: string;
  role: string | null;
  /** THE EFFECTIVE PERMISSION CODES, resolved by the server from role_permissions by role_id. */
  permissions?: string[];
  /**
   * TRUE WHILE THE ACCOUNT HOLDS A TEMPORARY PASSWORD (an administrator's reset, a first-run
   * account). The server refuses every route except /auth/me, the password change and logout
   * with E-AUTH-007, so the shell renders the password form instead of the app.
   */
  password_change_required?: boolean;
}

/** F-08c: an enrolled account's password step returns a challenge, not a session. */
export type LoginResponse =
  | { user: SessionUser; csrf_token: string; totp_required?: false }
  | { totp_required: true; challenge: string };

export function login(username: string, password: string) {
  return apiFetch<LoginResponse>('/api/v1/auth/login', {
    method: 'POST',
    body: JSON.stringify({ username, password }),
  });
}

/** Second step of an enrolled account's login: a TOTP or recovery code. */
export function verifyTotp(challenge: string, code: string) {
  return apiFetch<{ user: SessionUser; csrf_token: string; second_factor: string }>(
    '/api/v1/auth/totp/verify',
    { method: 'POST', body: JSON.stringify({ challenge, code }) },
  );
}

export interface TotpStatus {
  enrolled: boolean;
  pending: boolean;
  confirmed_at: string | null;
  recovery_codes_remaining: number;
}

export function getTotpStatus() {
  return apiFetch<TotpStatus>('/api/v1/auth/totp/status');
}

export function enrolTotp() {
  return apiFetch<{ secret: string; otpauth_uri: string }>('/api/v1/auth/totp/enrol', {
    method: 'POST',
  });
}

export function confirmTotp(code: string) {
  return apiFetch<{ recovery_codes: string[] }>('/api/v1/auth/totp/confirm', {
    method: 'POST',
    body: JSON.stringify({ code }),
  });
}

export function disableTotp(password: string) {
  return apiFetch<{ disabled: boolean }>('/api/v1/auth/totp/disable', {
    method: 'POST',
    body: JSON.stringify({ password }),
  });
}

export function fetchMe(signal?: AbortSignal) {
  // The signal is the caller's deadline, and it reaches the socket: the shell aborts this read when it has
  // waited long enough, so a request that never answers is dropped rather than left pending behind a card.
  return apiFetch<{ user: SessionUser }>('/api/v1/auth/me', { signal });
}

export interface SetupStatus {
  users: number;
  branches: number;
  setup_complete: boolean;
  last_completed_step: string;
  backup_key_exported: boolean;
  /**
   * The device's own zone and the zone the pharmacy's books are kept for. When they
   * differ, receipts print in the DEVICE's zone (the business date uses the same
   * setting, so a receipt that disagreed with the day's takings would be worse) and
   * the shell says so once a session. The product never corrects it: a pharmacy that
   * moved markets should be able to run on its own zone, and one that did not should
   * see the difference before an auditor does.
   */
  device_timezone: string;
  market_timezone: string;
  timezone_mismatch: boolean;
}

export function getSetupStatus() {
  return apiFetch<SetupStatus>('/api/v1/system/setup-status');
}

/** F-08: change your own password. Every other session is signed out; the
 *  caller keeps working on the fresh pair the API sets as cookies. */
export function changePassword(currentPassword: string, newPassword: string) {
  return apiFetch<{ changed: boolean; sessions_revoked: boolean }>('/api/v1/auth/password/change', {
    method: 'POST',
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
}

export function logout() {
  return apiFetch<{ logged_out: boolean }>('/api/v1/auth/logout', { method: 'POST' });
}

// ---- Device license (P4-M2 gate; M3 activation UI pending) ----

export interface LicenseStatus {
  status: string;
  hwid: string | null;
  valid_until: string | null;
  days_left: number | null;
  /** When the grace window closes; null unless there is a licence. */
  grace_until?: string | null;
  needs_activation: boolean;
  /** Non-sensitive local recovery hint; absent on older API builds. */
  diagnostic?: string | null;
  /**
   * The licence is running on a machine it was not issued for. The API has always sent these two
   * (routers/license.py `LicenseStatusData`); the type did not carry them, so the one screen that could
   * say it could not. `device_mismatch_deadline` is null in the ordinary case - a licence on its own
   * machine has no deadline to show.
   */
  device_mismatch?: boolean;
  device_mismatch_deadline?: string | null;
  /**
   * When the correction window closes, or null. A device whose clock came back may sell until this
   * instant (72 hours, once per rolling year); the strip names the date so nobody finds out by being
   * refused a sale.
   */
  clock_correction_until?: string | null;
}

/**
 * The device code on its own: `GET /api/v1/license/device`.
 *
 * WHY THIS IS A SECOND READ AND NOT A FIELD ON THE ONE ABOVE. Every consumer of the hwid read it
 * from `/license/status`, which is the endpoint whose failure produces the "could not read the
 * licence" state - so the code went missing on exactly the screen a support call opens with, and
 * the card could not tell "this device has no code" from "we could not read it". The narrower
 * route answers from the snapshot the server already holds, sends the hwid and nothing else, and
 * is allowlisted exactly where `/license/status` is.
 */
export interface LicenseDevice {
  hwid: string | null;
}

/** Allowlisted endpoint (no session needed) — feeds the activation screen. */
export function getLicenseStatus() {
  return apiFetch<LicenseStatus>('/api/v1/license/status');
}

/** Allowlisted like the status read, and narrow on purpose: the code, nothing else. */
export function getLicenseDevice() {
  return apiFetch<LicenseDevice>('/api/v1/license/device');
}

/**
 * Activate (or renew) with a raw .license container — the endpoint reads the
 * raw request body, so the file goes as octet-stream, NOT multipart/JSON.
 * Allowlisted pre-session (fresh devices activate before any login).
 */
export function activateLicense(file: Blob) {
  return apiFetch<LicenseStatus>('/api/v1/license/activate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: file,
  });
}

// ---- User & role management (P1-M3; super_admin only) ----

export interface PermissionWithSource {
  code: string;
  /** `role` when the person's role grants it, `grant` when it was granted to them personally.
   *  Computed per read, not stored: if the role changes tomorrow the same grant may become
   *  load-bearing, and a stored source would then be a claim about the past wearing the present
   *  tense. A code both halves grant is reported as `role`. */
  source: 'role' | 'grant';
}

export interface UserPermissionExtra {
  code: string;
  reason: string;
  expires_at: string | null;
  granted_at: string;
  granted_by: string | null;
}

export interface UserEffectivePermissions {
  user_id: string;
  permissions: PermissionWithSource[];
  extras: UserPermissionExtra[];
}

export interface ManagedUser {
  id: string;
  username: string;
  full_name: string;
  role: string | null;
  phone: string | null;
  is_active: boolean;
  created_at: string;
  /**
   * WHEN THIS PERSON LAST STARTED A SESSION. `null` is not "unknown" - it is "never signed in",
   * and the list says so in words rather than leaving a cell empty.
   */
  last_login_at?: string | null;
  /**
   * WHAT THE PERSON MAY DO BESIDES THEIR ROLE. The API declares it on UserOut with
   * `default: []`, and the web type did not carry it - so the harness fixture could not either,
   * and `fixture-contract.test.ts` failed on a field the server has always sent. It is a list of
   * grants, each a record of strings; a person whose access is their role alone carries an empty
   * list, which is the declared default rather than a placeholder.
   */
  permissions: PermissionWithSource[];
}

export interface CreateUserInput {
  username: string;
  full_name: string;
  password: string;
  role_code: string;
  phone?: string | null;
}

export function getUserPermissions(id: string) {
  return apiFetch<UserEffectivePermissions>(`/api/v1/users/${id}/permissions`);
}

export function grantUserPermission(
  id: string,
  input: { code: string; reason: string; expires_at?: string | null },
) {
  return apiFetch<UserEffectivePermissions>(`/api/v1/users/${id}/permissions`, {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function revokeUserPermission(id: string, code: string) {
  return apiFetch<UserEffectivePermissions>(
    `/api/v1/users/${id}/permissions/${encodeURIComponent(code)}`,
    { method: 'DELETE' },
  );
}

export function listUsers() {
  return apiFetch<ManagedUser[]>('/api/v1/users?limit=100');
}

/** One page of accounts, with the total that page is drawn from. */
export interface UserListQuery {
  skip?: number;
  limit?: number;
  /** Substring of username or full name. */
  q?: string;
  /** Role code, exactly. */
  role?: string;
  /** The account switch. Omitted means both. */
  active?: boolean;
  sort?: 'username' | 'full_name' | 'role' | 'created_at' | 'last_login_at';
  direction?: 'asc' | 'desc';
}

/**
 * THE LIST THE SCREEN ACTUALLY ASKS FOR. `listUsers` above is the old shape - the first hundred,
 * no filters, no total - and it stays for the callers that only need a roster (the roles screen's
 * person picker). This one carries the page and the count together, because a screen that says
 * "1-25 of 47" needs both from the same request: two calls can disagree, and then the number under
 * the table describes a list that is no longer on it.
 */
export function searchUsers(params: UserListQuery = {}) {
  const search = new URLSearchParams();
  if (params.skip !== undefined) search.set('skip', String(params.skip));
  if (params.limit !== undefined) search.set('limit', String(params.limit));
  if (params.q) search.set('q', params.q);
  if (params.role) search.set('role', params.role);
  if (params.active !== undefined) search.set('active', String(params.active));
  if (params.sort) search.set('sort', params.sort);
  if (params.direction) search.set('direction', params.direction);
  const qs = search.toString();
  return apiFetchWithMeta<ManagedUser[]>(`/api/v1/users${qs ? `?${qs}` : ''}`);
}

/** One person's whole page: profile, sales, drawers, returns, permissions, management. */
export interface StaffSummary {
  profile: {
    id: string;
    username: string;
    full_name: string;
    phone: string | null;
    role: string | null;
    role_name: string | null;
    is_active: boolean;
    created_at: string;
    last_login_at: string | null;
    branches: { id: string; name: string }[];
  };
  window: { date_from: string; date_to: string };
  sales: {
    count: number;
    total: string;
    average_invoice: string | null;
    recent: {
      id: string;
      invoice_number: string;
      business_day: string;
      total: string;
      payment_method: string;
      status: string;
    }[];
  };
  drawers: {
    count: number;
    open_now: boolean;
    total_difference: string | null;
    sessions: {
      id: string;
      business_day: string;
      opened_at: string;
      closed_at: string | null;
      opening_float: string;
      expected_cash: string | null;
      counted_cash: string | null;
      difference: string | null;
      status: string;
    }[];
  };
  returns: {
    count: number;
    total: string;
    recent: {
      id: string;
      return_number: string;
      business_day: string;
      total: string;
      reason: string | null;
    }[];
  };
  /**
   * The complete permission catalogue with the effective answer for each code, including DENY rows.
   * `null` means the IAM backbone is not in this build - which is not the same as "holds nothing".
   */
  permissions:
    | {
        code: string;
        granted: boolean;
        source: 'role' | 'user_allow' | 'user_deny' | 'none' | 'unknown';
        role_granted: boolean;
        effect: string | null;
        expires_at: string | null;
        risk_level: string;
        requires_step_up: boolean;
        scope: string;
      }[]
    | null;
  management: { can_manage: boolean | null };
  iam: boolean;
  /**
   * The job record (20261223000400), separate from the login account. `hire_date_recorded: false`
   * means nobody entered a hire date — the page says so rather than showing a date derived from
   * the account's creation, which would be a fact nobody can trace.
   */
  employment: {
    hire_date: string | null;
    hire_date_recorded: boolean;
    job_title: string | null;
    employment_status: string;
    employment_status_label_ar: string | null;
    status_effective_from: string | null;
    record_source: string;
    history: {
      at: string;
      action: string;
      changes: Record<string, { from: string | null; to: string | null }>;
      reason: string | null;
      actor: { id: string | null; username: string | null; full_name: string | null };
    }[];
  };
  /** Counters and the newest of (sign-in, audited act, document written). */
  overview: {
    counters: { invoices: number; returns: number; cancellations: number; drawers: number };
    last_activity_at: string | null;
  };
  /**
   * The sales list, with the SERVER's totals beside it. `count`/`total`/`discount_total` cover the
   * whole window; the rows are a page of it. Nothing on the screen may sum the rows: a total
   * computed from a page is a number about the page, not about the person.
   */
  sales_history: {
    count: number;
    total: string;
    discount_total: string;
    rows: {
      id: string;
      invoice_number: string;
      business_day: string;
      created_at: string;
      state: string;
      customer: { id: string; name: string | null } | null;
      line_count: number;
      subtotal: string;
      discount_amount: string;
      tax_amount: string;
      net_of_discount: string;
      total: string;
      paid: string;
      due: string;
      returned_total: string;
      payment_method: string;
      currency_code: string;
    }[];
  };
  /** Four roles, four groups: who created, who performed, who approved, who took the money. */
  financial_activity: {
    currency_code: string | null;
    created: { by_method: MoneyByMethod[] };
    performed: {
      refunds: MoneyTotal;
      collections: MoneyTotal;
    };
    received: { by_method: MoneyByMethod[] };
    approved: {
      cancellations: MoneyTotal;
      returns: { count: number };
      discounts: { count: number };
    };
  };
  returns_and_cancellations: {
    returns: {
      rows: {
        id: string;
        return_number: string;
        business_day: string;
        invoice_number: string;
        total: string;
        currency_code: string;
        refund_method: string;
        reason: string | null;
        line_count: number;
        damaged_lines: number;
        approved_by: { id: string; username: string | null } | null;
      }[];
    };
    cancellations: {
      rows: {
        id: string;
        invoice_id: string;
        invoice_number: string;
        reason: string;
        total: string;
        currency_code: string;
        cancelled_at: string;
        cancelled_by: { id: string; username: string | null };
        approved_by: { id: string; username: string | null };
        their_role: 'performed' | 'approved';
      }[];
    };
    exceptional_discounts: {
      rows: {
        invoice_id: string;
        invoice_number: string;
        business_day: string;
        discount_amount: string;
        currency_code: string;
        manual_percent: string | null;
        approved_by: { id: string; username: string | null } | null;
      }[];
    };
  };
  /**
   * The figures, and the sentence that says what they are not. `comparison_note_key` is returned WITH
   * the totals on purpose: a screen that has already drawn a ranking will not add the caveat
   * underneath it.
   */
  analytics: {
    window: { date_from: string; date_to: string; period: string };
    currency_code: string | null;
    sales: {
      count: number;
      total: string;
      average_invoice: string | null;
      tax_total: string;
      discount_total: string;
    };
    customers_served: number;
    returns: { count: number; total: string };
    cancellations: { count: number };
    collections: { count: number; total: string };
    top_products: {
      name_ar: string | null;
      name: string | null;
      revenue: string;
      quantity: string;
    }[];
    trend: { bucket: string; count: number; total: string }[];
    comparison: {
      shifts: number;
      days_worked: number;
      branches: { id: string; name: string }[];
    };
    comparison_note_key: string;
  };
  /** What this account can act through right now: paired phones, and drawers held open. */
  sessions: {
    mobile: {
      session_id: string;
      platform: string | null;
      app_version: string | null;
      issued_at: string | null;
      last_seen_at: string | null;
      expires_at: string | null;
    }[];
    open_drawers: {
      id: string;
      branch_name: string;
      business_day: string;
      opened_at: string;
      opening_float: string;
      expected_cash: string | null;
    }[];
    count: number;
  };
}

/** Money and its unit, or an explicit absence (`amount: null` = the source had nothing to sum). */
export interface MoneyTotal {
  amount: string | null;
  currency_code: string | null;
  count: number;
}

export interface MoneyByMethod extends MoneyTotal {
  method: string;
}

/**
 * One entry of a person's timeline.
 *
 * `role` is what the READ person was to the event — actor, approver, subject, counterparty — which
 * is what lets one list answer both "what did they do" and "what did they approve". `sequence` is
 * the ordering key: rows written in one transaction share `at`, so the server orders by sequence
 * and this list must never re-sort by time.
 */
export interface StaffTimelineEntry {
  source: string;
  id: string;
  sequence: number | null;
  at: string;
  action: string;
  family: string;
  role: string;
  actor: { id: string | null; username: string | null; full_name: string | null };
  approver: { id: string | null; username: string | null } | null;
  reason: string | null;
  entity: { type: string | null; id: string | null; reference: string | null };
  subject_label: string | null;
  amount: string | null;
  currency_code: string | null;
  amount_direction: 'in' | 'out' | null;
  branch: { id: string | null; name: string | null };
  links: { entity_type: string; entity_id: string; relation: string }[];
}

export interface StaffTimeline {
  entity: { type: string; id: string };
  window: { date_from: string; date_to: string } | null;
  entries: StaffTimelineEntry[];
  total: number;
  next_offset: number | null;
}

export function getStaffSummary(userId: string, params: { from?: string; to?: string } = {}) {
  const search = new URLSearchParams();
  if (params.from) search.set('date_from', params.from);
  if (params.to) search.set('date_to', params.to);
  const qs = search.toString();
  return apiFetch<StaffSummary>(`/api/v1/staff/${userId}${qs ? `?${qs}` : ''}`);
}

/**
 * One page of a person's whole chain: what they did, what they approved, and what was done to them.
 *
 * Its own request rather than a section of the summary because it is unbounded: a pharmacist with
 * two years of history has tens of thousands of events. Paged by `offset`, and the server returns
 * `total` so the screen can say how much it is not showing.
 */
export function getStaffTimeline(
  userId: string,
  params: { from?: string; to?: string; limit?: number; offset?: number } = {},
) {
  const search = new URLSearchParams();
  if (params.from) search.set('date_from', params.from);
  if (params.to) search.set('date_to', params.to);
  if (params.limit !== undefined) search.set('limit', String(params.limit));
  if (params.offset !== undefined) search.set('offset', String(params.offset));
  const qs = search.toString();
  return apiFetch<StaffTimeline>(`/api/v1/staff/${userId}/timeline${qs ? `?${qs}` : ''}`);
}

/** The branches a person may work in (F-001). An empty list means none, not every one. */
export function getUserBranches(userId: string) {
  return apiFetch<{ branch_ids: string[] }>(`/api/v1/users/${userId}/branches`);
}

export function setUserBranches(userId: string, branchIds: string[]) {
  return apiFetch<{ branch_ids: string[] }>(`/api/v1/users/${userId}/branches`, {
    method: 'PUT',
    body: JSON.stringify({ branch_ids: branchIds }),
  });
}

export function createUser(input: CreateUserInput) {
  return apiFetch<ManagedUser>('/api/v1/users', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function changeUserRole(id: string, roleCode: string) {
  return apiFetch<ManagedUser>(`/api/v1/users/${id}/role`, {
    method: 'POST',
    body: JSON.stringify({ role_code: roleCode }),
  });
}

export function setUserActive(id: string, active: boolean) {
  return apiFetch<ManagedUser>(`/api/v1/users/${id}/active`, {
    method: 'POST',
    body: JSON.stringify({ active }),
  });
}

export function updateUserProfile(
  id: string,
  values: { full_name?: string; phone?: string | null; set_phone?: boolean },
) {
  return apiFetch<ManagedUser>(`/api/v1/users/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(values),
  });
}

export function resetUserPassword(id: string, newPassword: string) {
  return apiFetch<{ reset: boolean }>(`/api/v1/users/${id}/reset-password`, {
    method: 'POST',
    body: JSON.stringify({ new_password: newPassword }),
  });
}

export function deleteUser(id: string) {
  return apiFetch<{ deleted: boolean }>(`/api/v1/users/${id}`, {
    method: 'DELETE',
  });
}

// ---- Branch & settings (P1-M4) ----

export interface BranchInfo {
  id: string;
  name: string;
  country_code: string;
  currency_code: string;
  is_active: boolean;
}

export interface BranchSettings {
  id: string;
  branch_id: string;
  pharmacy_name: string;
  pharmacy_logo: string | null;
  license_number: string | null;
  address: string | null;
  phone: string | null;
  tax_registration_no: string | null;
  eta_enrolled: boolean;
  /** The ETA seller block: the pharmacy's own registration data, as the authority holds it. */
  eta_branch_code: string | null;
  eta_activity_code: string | null;
  eta_address_country: string | null;
  eta_address_governate: string | null;
  eta_address_region_city: string | null;
  eta_address_street: string | null;
  eta_address_building_number: string | null;
  /** The branch's EPTTS location code — the GLN of this site. Null until the site is registered. */
  eda_location_code: string | null;
  return_policy: string | null;
  thank_you_message: string | null;
  paper_size: '80mm' | 'A4' | 'A5';
  show_pharmacist_signature: boolean;
  show_qr_code: boolean;
  max_discount_percent: number;
}

export function listBranches() {
  return apiFetch<BranchInfo[]>('/api/v1/branches');
}

export function createBranch(name: string) {
  return apiFetch<BranchInfo>('/api/v1/branches', {
    method: 'POST',
    body: JSON.stringify({ name }),
  });
}

/** One product sharing an active ingredient with the pack in hand. */
export interface MedicationAlternative {
  medication_id: string;
  name: string;
  trade_name: string;
  scientific_name: string | null;
  strength: string | null;
  dosage_form: string | null;
  route: string | null;
  manufacturer: string | null;
  on_hand: string;
  selling_price: string | null;
  match: string;
  requires_warning: boolean;
  warning: string | null;
  strength_distance: number;
}

export interface MedicationAlternatives {
  source: {
    medication_id: string;
    name: string;
    trade_name: string;
    scientific_name: string | null;
    strength: string | null;
    dosage_form: string | null;
    route: string | null;
  } | null;
  /** ingredient | scientific_name | none - what the match was made on. */
  basis: string;
  items: MedicationAlternative[];
  counts: Record<string, number>;
  note: string;
}

/**
 * Same active ingredient, ranked by how interchangeable each pack is.
 *
 * The route exists already (`/catalog/medications/{id}/alternatives`); the sale
 * screen calls it when a line has no stock, so the pharmacist can offer the
 * alternative without leaving the sale in progress.
 */
export function getMedicationAlternatives(medicationId: string, branchId: string, limit = 6) {
  return apiFetch<MedicationAlternatives>(
    `/api/v1/catalog/medications/${medicationId}/alternatives?branch_id=${branchId}&limit=${limit}`,
  );
}

export function getSettings(branchId: string) {
  return apiFetch<BranchSettings | null>(`/api/v1/branches/${branchId}/settings`);
}

export function putSettings(branchId: string, values: Record<string, unknown>) {
  return apiFetch<BranchSettings>(`/api/v1/branches/${branchId}/settings`, {
    method: 'PUT',
    body: JSON.stringify(values),
  });
}

// ---- Owner backup controls ----

export interface ManualBackupResult {
  file_name: string;
  size_bytes: number;
  sha256: string;
  secondary_file_name: string | null;
  cloud_uploaded: boolean;
  pruned_count: number;
}

export function createManualBackup() {
  return apiFetch<ManualBackupResult>('/api/v1/system/backup/create', {
    method: 'POST',
  });
}

export function restoreBackup(file: File, password: string, confirmation: string) {
  const form = new FormData();
  form.set('file', file);
  form.set('password', password);
  form.set('confirmation', confirmation);
  return apiFetch<{ file_name: string; report: Record<string, unknown> }>(
    '/api/v1/system/backup/restore',
    { method: 'POST', body: form },
  );
}

export function exportBackupKey(password: string) {
  return apiFetch<{ backup_key: string }>('/api/v1/system/backup/export-key', {
    method: 'POST',
    body: JSON.stringify({ password }),
  });
}

export function updateBranch(branchId: string, values: Record<string, unknown>) {
  return apiFetch<BranchInfo>(`/api/v1/branches/${branchId}`, {
    method: 'PATCH',
    body: JSON.stringify(values),
  });
}

// ---- Tax profile (P2-M6) ----

export interface TaxProfile {
  id: string;
  name: string;
  // Rates arrive as numbers: the API sends a rate as a number and the screen formats it.
  vat_rate: number;
  medicine_vat_rate: number | null;
  einvoice_system: string | null;
}

export function getTaxProfile(branchId: string) {
  return apiFetch<TaxProfile | null>(`/api/v1/branches/${branchId}/tax-profile`);
}

export function updateTaxProfile(
  profileId: string,
  values: {
    name: string;
    vat_rate: string;
    medicine_vat_rate: string | null;
    einvoice_system: string | null;
  },
) {
  return apiFetch<TaxProfile>(`/api/v1/tax-profiles/${profileId}`, {
    method: 'PATCH',
    body: JSON.stringify(values),
  });
}

// ---- Catalog editor: packaging levels & barcodes (P1-M7 UI; API since M5) ----

export interface Unit {
  id: string;
  name_ar: string;
  name_en: string | null;
}

export interface PackagingLevel {
  id: string;
  level: number;
  unit_id: string;
  name_ar: string;
  qty_in_parent: string | null;
  is_sellable: boolean;
  selling_price: string;
  is_default_sale: boolean;
  price_source: string;
}

export interface Barcode {
  id: string;
  barcode: string;
  barcode_type: string;
  packaging_id: string | null;
  is_primary: boolean;
}

export interface MedicationIngredientItem {
  ingredient_id: string;
  name: string;
  mapping_status: string;
  mapping_source: string;
  /** How the link was reviewed: human, machine-extracted, or no claim. */
  review_basis: ReviewBasis;
  /** True only when a human stands behind this specific link. */
  review_verified: boolean;
}

export interface DdiIngredientOption {
  ingredient_id: string;
  name: string;
}

export interface MedicationDetail {
  id: string;
  trade_name: string;
  trade_name_ar: string | null;
  scientific_name: string | null;
  manufacturer: string | null;
  drug_class: string | null;
  route: string | null;
  requires_prescription: boolean;
  controlled_substance: boolean;
  storage_conditions: string | null;
  eda_registration_no: string | null;
  gtin: string | null;
  is_active: boolean;
  packaging: PackagingLevel[];
  barcodes: Barcode[];
  ingredients?: MedicationIngredientItem[];
}

/** One packaging level as submitted by the editor (server validates the set). */
export interface PackagingLevelInput {
  level: number;
  unit_id: string;
  name_ar: string;
  qty_in_parent: string | null;
  selling_price: string;
  is_sellable: boolean;
  is_default_sale: boolean;
}

export function listUnits() {
  return apiFetch<Unit[]>('/api/v1/catalog/units');
}

export function getMedication(id: string) {
  return apiFetch<MedicationDetail>(`/api/v1/medications/${id}`);
}

export function updateMedication(id: string, values: Record<string, unknown>) {
  return apiFetch<MedicationDetail>(`/api/v1/medications/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(values),
  });
}

export function deleteMedication(id: string) {
  return apiFetch<{ deleted: boolean }>(`/api/v1/medications/${id}`, { method: 'DELETE' });
}

export function putPackaging(id: string, levels: PackagingLevelInput[], priceSource = 'manual') {
  return apiFetch<PackagingLevel[]>(`/api/v1/medications/${id}/packaging`, {
    method: 'PUT',
    body: JSON.stringify({ levels, price_source: priceSource }),
  });
}

export function searchDdiIngredients(search: string, limit = 20) {
  const params = new URLSearchParams({ search, limit: String(limit) });
  return apiFetch<DdiIngredientOption[]>(`/api/v1/catalog/ddi-ingredients?${params.toString()}`);
}

export function putMedicationIngredients(id: string, ingredientIds: string[]) {
  return apiFetch<MedicationIngredientItem[]>(`/api/v1/medications/${id}/ingredients`, {
    method: 'PUT',
    body: JSON.stringify({ ingredient_ids: ingredientIds }),
  });
}

export function addBarcode(
  id: string,
  input: {
    barcode: string;
    barcode_type?: string;
    packaging_id?: string | null;
    is_primary?: boolean;
  },
) {
  return apiFetch<Barcode>(`/api/v1/medications/${id}/barcodes`, {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function deleteBarcode(id: string, barcodeId: string) {
  return apiFetch<{ deleted: boolean }>(`/api/v1/medications/${id}/barcodes/${barcodeId}`, {
    method: 'DELETE',
  });
}

// ---- Inventory: stock on hand, batches, receiving, adjustments (P1-M7) ----

export interface InventoryBranch {
  id: string;
  name: string;
  currency_code: string;
}

export interface InventoryRow {
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  cached_quantity: string;
  min_stock_level: string | null;
  max_stock_level: string | null;
  reorder_point: string | null;
  shelf_location: string | null;
  low_stock: boolean;
  selling_price: string | null;
  /**
   * THE BATCH THE TILL WOULD DISPENSE FIRST, and null when no batch is recorded.
   *
   * Null rather than an empty string on purpose: the cell has to tell "no batch recorded" apart
   * from "a batch whose code is blank", and only one of those is worth saying out loud. The list
   * used to carry no batch code at all, so the only place it appeared was the batches modal.
   */
  batch_code: string | null;
  /**
   * THE TWO NUMBERS THE ROW COULD NOT DEFEND BEFORE. `cached_quantity` is the derived cache;
   * `on_hand_quantity` is what the batch rows add up to, and `sellable_quantity` is what the till can
   * dispense. `stock_disagrees` is the cache disagreeing with the batches it is derived from. The
   * server has sent all three since the stock-truth round and the screen drew none of them, so a row
   * could show a figure the counter could not sell one unit of and say nothing about it.
   */
  on_hand_quantity: string;
  sellable_quantity: string;
  stock_disagrees: boolean;
}

export interface ReceiptPriceCheck {
  id?: string;
  batch_id?: string;
  packaging_id?: string;
  medication_id?: string;
  unit_cost?: string | null;
  pack_factor?: string;
  cost_per_sale_unit: string | null;
  selling_price: string;
  margin_percent: number | null;
  public_price_on_file: string | null;
  public_price_observed: string | null;
  gap_egp: string | null;
  // 'above_approved' is a legal exposure in Egypt and is rendered as such; it is
  // never merged with 'below_approved', which is the pharmacy's own margin call.
  verdict: 'match' | 'above_approved' | 'below_approved' | 'no_public_price';
  verdict_basis: 'file' | 'observed' | 'none';
  corroboration: 'confirms' | 'contradicts' | 'first_observation' | 'none';
  exact_match: boolean | null;
  move_guard_passed: boolean | null;
  move_ratio: number | null;
  corroborated: boolean;
  created_at?: string | null;
  trade_name?: string;
  trade_name_ar?: string | null;
  batch_number?: string;
  pack_name_ar?: string;
  supplier_name?: string | null;
}

export interface Batch {
  id: string;
  branch_id: string;
  medication_id: string;
  trade_name?: string;
  trade_name_ar?: string | null;
  /** Units in this lot that are NOT sellable until a pharmacist releases them. */
  held_quantity: string;
  batch_number: string;
  expiry_date: string;
  quantity: string;
  purchase_price: string;
  supplier_id: string | null;
  status: string;
  received_at: string;
  // What the receipt recorded for this batch: margin and the comparison with the
  // approved price. Absent for a batch received without a packaging level.
  price_check?: ReceiptPriceCheck | null;
}

export interface Supplier {
  id: string;
  name: string;
}

export interface Gs1Parse {
  gtin: string | null;
  expiry_date: string | null;
  batch_number: string | null;
  serial_number: string | null;
  medication: {
    id: string;
    trade_name: string;
    trade_name_ar: string | null;
    gtin: string | null;
  } | null;
}

export interface ReceiveInput {
  branch_id: string;
  medication_id: string;
  batch_number: string;
  expiry_date: string;
  quantity: string;
  purchase_price: string;
  selling_price?: string | null;
  supplier_id?: string | null;
  // Optional packaging level: quantity/purchase_price are at that level
  // (e.g. boxes) and the server converts them to the smallest unit.
  packaging_id?: string | null;
  // P2-M3 (review C2): 2D pack-serial capture on receive (EDA track & trace).
  gtin?: string | null;
  serials?: string[];
  // Shelf slot for first receipt (M2/M4): set only when the slot is NULL.
  shelf_location?: string | null;
  // The public price printed on the supplier's invoice, when the operator read
  // one off it. Optional: it is evidence, and a guessed witness is worthless.
  public_price?: string | null;
}

export function listInventoryBranches() {
  return apiFetch<InventoryBranch[]>('/api/v1/inventory/branches');
}

export function listInventory(
  branchId: string,
  opts: { search?: string; lowStock?: boolean; shelf?: string; zone?: string; sort?: string } = {},
) {
  const params = new URLSearchParams({ branch_id: branchId, limit: '100' });
  if (opts.search) params.set('search', opts.search);
  if (opts.lowStock) params.set('low_stock', 'true');
  if (opts.shelf) params.set('shelf', opts.shelf);
  if (opts.zone) params.set('zone', opts.zone);
  if (opts.sort) params.set('sort', opts.sort);
  return apiFetch<InventoryRow[]>(`/api/v1/inventory?${params.toString()}`);
}

/** One row of a shelf's contents: a batch of a medicine recorded on that slot. */
export type ShelfContentRow = {
  medication_id: string;
  trade_name_ar: string | null;
  trade_name: string;
  batch_id: string | null;
  batch_number: string | null;
  expiry_date: string | null;
  quantity: string | null;
  status: string | null;
  shelf_location: string | null;
};
export type ShelfContents = {
  shelf: string;
  basis: string;
  medicines: number;
  rows: ShelfContentRow[];
};

export function shelfContents(branchId: string, shelf: string) {
  const params = new URLSearchParams({ branch_id: branchId, shelf });
  return apiFetch<ShelfContents>(`/api/v1/inventory/shelf-contents?${params.toString()}`);
}

/** One recorded move of a medication's shelf slot, read back from the audit trail. */
export type ShelfMove = {
  created_at: string;
  actor_username: string | null;
  shelf_old: string | null;
  shelf_new: string | null;
  source: string | null;
};

export function shelfHistory(branchId: string, medicationId: string) {
  const params = new URLSearchParams({
    branch_id: branchId,
    medication_id: medicationId,
    limit: '50',
  });
  return apiFetch<ShelfMove[]>(`/api/v1/inventory/shelf-history?${params.toString()}`);
}

/**
 * The same list WITH the total the server already counts.
 *
 * `listInventory` returns the rows and throws the envelope's meta away, and the screen then has
 * no way to know that what it drew is a page of a longer shelf. The API caps a page at 100 and
 * reports `meta.total`; a screen that shows a subset of a counted set has to be able to say so,
 * so this variant keeps the count and takes the offset a caller needs to ask for the next page.
 */
export interface InventoryPage {
  rows: InventoryRow[];
  total: number;
}

export async function listInventoryPage(
  branchId: string,
  opts: {
    search?: string;
    lowStock?: boolean;
    shelf?: string;
    zone?: string;
    sort?: string;
    skip?: number;
    limit?: number;
  } = {},
): Promise<InventoryPage> {
  const params = new URLSearchParams({
    branch_id: branchId,
    limit: String(opts.limit ?? 100),
  });
  if (opts.skip) params.set('skip', String(opts.skip));
  if (opts.search) params.set('search', opts.search);
  if (opts.lowStock) params.set('low_stock', 'true');
  if (opts.shelf) params.set('shelf', opts.shelf);
  if (opts.zone) params.set('zone', opts.zone);
  if (opts.sort) params.set('sort', opts.sort);
  const { data, meta } = await apiFetchWithMeta<InventoryRow[]>(
    `/api/v1/inventory?${params.toString()}`,
  );
  return { rows: data, total: meta.total ?? data.length };
}

export function listBatches(
  branchId: string,
  opts: { medicationId?: string; status?: string } = {},
) {
  const params = new URLSearchParams({ branch_id: branchId, limit: '100' });
  if (opts.medicationId) params.set('medication_id', opts.medicationId);
  if (opts.status) params.set('status', opts.status);
  return apiFetch<Batch[]>(`/api/v1/inventory/batches?${params.toString()}`);
}

/**
 * WHERE THE SOLD UNITS OF A LOT WENT.
 *
 * The other half of traceability: every other batch route asks about the box on the shelf, and a recall
 * asks about the boxes that left the building. A recall notice names a LOT, so this takes the lot number
 * and the server resolves every batch in the branch carrying it - one lot can arrive in two deliveries.
 * Read-only.
 */
export function traceLot(branchId: string, batchNumber: string) {
  const params = new URLSearchParams({ branch_id: branchId, batch_number: batchNumber });
  return apiFetch<LotTrace>(`/api/v1/inventory/lots/trace?${params.toString()}`);
}

export type LotTraceInvoice = {
  /** What opens the receipt. The number below is what a person reads aloud; both, not one. */
  invoice_id: string;
  invoice_number: string;
  business_day: string;
  sold_at: string;
  status: string;
  quantity: string;
  qty_smallest: string;
  /** Null on a walk-in sale, which is most of them: the receipt is real and the buyer is not on it. */
  customer_name: string | null;
};

export type LotTrace = {
  lot: string;
  batches: {
    id: string;
    batch_number: string;
    expiry_date: string | null;
    status: string;
    on_hand: string;
    medication_name: string;
  }[];
  invoices: LotTraceInvoice[];
  totals: { batches: number; invoices: number; with_customer: number; walk_in: number };
};

export function parseGs1(code: string) {
  return apiFetch<Gs1Parse>(`/api/v1/catalog/parse-gs1?code=${encodeURIComponent(code)}`);
}

export function listPriceChecks(
  branchId: string,
  params: {
    verdict?: string;
    corroboration?: string;
    medication_id?: string;
    since?: string;
    limit?: number;
  } = {},
) {
  const qs = new URLSearchParams({ branch_id: branchId });
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') qs.set(k, String(v));
  }
  return apiFetch<ReceiptPriceCheck[]>(`/api/v1/inventory/price-checks?${qs.toString()}`);
}

export function receiveStock(input: ReceiveInput) {
  return apiFetch<Batch>('/api/v1/inventory/receive', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function adjustBatch(batchId: string, quantityDelta: string, reason: string) {
  return apiFetch<Batch>(`/api/v1/inventory/batches/${batchId}/adjust`, {
    method: 'POST',
    body: JSON.stringify({ quantity_delta: quantityDelta, reason }),
  });
}

export function updateBatchPurchasePrice(
  batchId: string,
  input: { purchase_price: string; packaging_id?: string | null; reason: string },
) {
  return apiFetch<Batch>(`/api/v1/inventory/batches/${batchId}`, {
    method: 'PATCH',
    body: JSON.stringify(input),
  });
}

export function setBatchStatus(batchId: string, status: string, reason = '') {
  return apiFetch<Batch>(`/api/v1/inventory/batches/${batchId}/status`, {
    method: 'POST',
    body: JSON.stringify({ status, reason }),
  });
}

export function listSuppliers() {
  return apiFetch<Supplier[]>('/api/v1/inventory/suppliers');
}

export function createSupplier(name: string) {
  return apiFetch<Supplier>('/api/v1/inventory/suppliers', {
    method: 'POST',
    body: JSON.stringify({ name }),
  });
}

export interface DriftReport {
  drift: Array<{ medication_id: string; cached: string; truth: string }>;
  ok: boolean;
}

export function checkDrift(branchId: string) {
  return apiFetch<DriftReport>(`/api/v1/inventory/drift?branch_id=${branchId}`);
}

export function rebuildCache(branchId: string) {
  return apiFetch<{ rows: number }>('/api/v1/inventory/rebuild', {
    method: 'POST',
    body: JSON.stringify({ branch_id: branchId }),
  });
}

export interface StockSettingsInput {
  branch_id: string;
  medication_id: string;
  reorder_point?: string | null;
  min_stock_level?: string | null;
  max_stock_level?: string | null;
  shelf_location?: string | null;
}

export interface StockSettingsOut {
  branch_id: string;
  medication_id: string;
  cached_quantity: string;
  reorder_point: string | null;
  min_stock_level: string | null;
  max_stock_level: string | null;
  shelf_location: string | null;
}

export function updateStockSettings(input: StockSettingsInput) {
  return apiFetch<StockSettingsOut>('/api/v1/inventory/settings', {
    method: 'PATCH',
    body: JSON.stringify(input),
  });
}

// ---- Batch tracking (P2-M4): expiry alerts, batch report, expiry sweep ----

export type ExpiryBucketKey = 'expired' | 'within_30' | 'within_60' | 'within_90';
export type AlertSeverity = 'danger' | 'critical' | 'warning';

export interface ExpiryAlertBatch {
  batch_id: string;
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  batch_number: string;
  expiry_date: string;
  days_left: number;
  quantity: string;
  purchase_price: string;
  value: string;
  /** active = still on the shelf; anything else means somebody has pulled it. */
  status: BatchStatus;
}

export interface ExpiryBucket {
  severity: AlertSeverity;
  count: number;
  total_quantity: string;
  total_value: string;
  batches: ExpiryAlertBatch[];
}

export interface ExpiryAlerts {
  as_of: string;
  /** When the expiry sweep last ran on this branch, or null when there is no record. */
  last_sweep_at: string | null;
  windows: { critical_days: number; mid_days: number; warning_days: number };
  buckets: Record<ExpiryBucketKey, ExpiryBucket>;
  totals: { count: number; total_quantity: string; total_value: string };
}

export function getExpiryAlerts(branchId: string) {
  return apiFetch<ExpiryAlerts>(`/api/v1/inventory/expiry-alerts?branch_id=${branchId}`);
}

export type BatchStatus = 'active' | 'quarantined' | 'expired' | 'recalled' | 'depleted';

export interface BatchStatusCount {
  count: number;
  total_quantity: string;
  total_value: string;
}

export interface BatchReport {
  branch_id: string;
  by_status: Record<BatchStatus, BatchStatusCount>;
  sellable_value: string;
  locked_value: string;
  totals: { batch_count: number; total_value: string };
}

export function getBatchReport(branchId: string) {
  return apiFetch<BatchReport>(`/api/v1/inventory/batch-report?branch_id=${branchId}`);
}

// THE SWEEP ANSWERS WITH A RUN, NOT A COUNT. It commits per chunk so the row locks it holds stay
// bounded, and a request's single transaction cannot carry that - so the POST starts the run and
// this client reads the run until it reaches a terminal state. `swept` is null until there is a
// number, which is what makes "finished, nothing to sweep" distinguishable from "still running".
export interface ExpirySweepRun {
  run_id: string;
  state: 'running' | 'finished' | 'interrupted';
  swept: number | null;
  started_at: string;
  finished_at: string | null;
}

export function runExpirySweep() {
  return apiFetch<{ run_id: string; state: 'running' }>('/api/v1/inventory/expiry-sweep', {
    method: 'POST',
  });
}

export function getExpirySweepRun(runId: string) {
  return apiFetch<ExpirySweepRun>(`/api/v1/inventory/maintenance-runs/${runId}`);
}

/** Polls the run until it stops saying "running". Bounded by THE SERVER'S OWN CEILING, not by a
 *  number invented here: the reader calls a run `interrupted` after EXPIRY_SWEEP_RUN_CEILING_SECONDS
 *  (900) and this gives up at the same moment. A shorter ceiling here would have the screen declare
 *  a run dead while the server still considers it alive; a longer one would leave a spinner on a
 *  question the server has already answered. */
export const EXPIRY_SWEEP_RUN_CEILING_SECONDS = 900;

export async function awaitExpirySweep(
  runId: string,
  {
    intervalMs = 5000,
    ceilingMs = EXPIRY_SWEEP_RUN_CEILING_SECONDS * 1000,
  }: { intervalMs?: number; ceilingMs?: number } = {},
): Promise<ExpirySweepRun> {
  const attempts = Math.max(1, Math.ceil(ceilingMs / intervalMs));
  let last = await getExpirySweepRun(runId);
  for (let i = 0; i < attempts && last.state === 'running'; i += 1) {
    await new Promise((r) => setTimeout(r, intervalMs));
    last = await getExpirySweepRun(runId);
  }
  return last;
}

export interface MedOption {
  id: string;
  trade_name: string;
  trade_name_ar: string | null;
}

/** Catalog search for the receiving picker (a batch can be received for any med). */
export function searchMedications(term: string) {
  return apiFetch<MedOption[]>(`/api/v1/medications?limit=10&search=${encodeURIComponent(term)}`);
}

// ---- POS (P1-M8): scan, unit switching, sale ----

export interface PosSearchItem {
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  cached_quantity: string;
  available_quantity?: string;
  shelf_location: string | null;
  /**
   * The price the till would charge, resolved on the server from the default-sale
   * packaging level (the same rule the inventory list uses). Never computed here:
   * a client that derives a price of its own will eventually disagree with the
   * server that took the money. null means no packaging row exists to price.
   */
  price: string | null;
  /**
   * Pack strength as printed, e.g. '500mg'. null is "the catalogue does not
   * know", which is a different thing from "same as the row above it" - the row
   * must show nothing rather than guess.
   */
  strength: string | null;
  /** The INN, which is what separates two near-identical trade names. null = not on file. */
  scientific_name: string | null;
  /**
   * The tier the search matched in. The API maps its five layers to three tiers at
   * the boundary (catalog_search.match_tier): fts and prefix are 'exact', substring
   * is 'substring', trigram similarity and edit distance are 'fuzzy'. A fuzzy hit
   * can look nothing like what was typed, so the row says so.
   */
  match?: 'exact' | 'substring' | 'fuzzy';
}

export function searchPosMedications(branchId: string, term: string) {
  const params = new URLSearchParams({ branch_id: branchId, search: term });
  return apiFetch<PosSearchItem[]>(`/api/v1/pos/search?${params.toString()}`);
}

/** What a stock figure IS - the endpoint answers one record per line and the record says.
 *
 * THE ANSWER CARRIED THIS AND THE CLIENT THREW IT AWAY. `/pos/stock` used to answer a map of
 * counts with `counted` and `unusable` beside it, and the client read only the map: `Number(qty)`
 * survived, the provenance died at the merge, and the screen could not tell a figure the ledger
 * holds from one nobody has ever checked. A boolean could say "counted" and could never say
 * WHEN - which is the difference between a figure a pharmacist took this morning and one that
 * has not been checked since the last stocktake.
 */
export interface PosStockUnusable {
  reason: string;
  batchNumber: string;
  expiryDate: string;
}

export type PosStockEntry =
  | { state: 'counted'; quantity: string; countedAt: string | null }
  | { state: 'never_counted' }
  | {
      state: 'unsellable';
      quantity: string;
      countedAt: string | null;
      unusable: PosStockUnusable;
    };

/** The answer as the map the cart merges: one record per medication id. */
export type PosStockAnswer = Record<string, PosStockEntry>;

type PosStockWireEntry =
  | { state: 'counted'; quantity: string; counted_at?: string | null }
  | { state: 'never_counted' }
  | {
      state: 'unsellable';
      quantity: string;
      counted_at?: string | null;
      unusable: { reason: string; batch_number: string; expiry_date: string };
    };

/**
 * Read the answer, or REFUSE it. A payload this does not recognise throws.
 *
 * The failure this exists to prevent already happened once: the client read a map of strings,
 * the endpoint began answering records, `Number(record)` produced NaN, the merge dropped every
 * line and the stock guard read "no answer" for the whole cart - a guard that fails open on
 * every sale and says nothing about it. A shape the client does not understand is a loud error
 * here, not a quietly blank screen.
 */
export function parsePosStock(body: Record<string, PosStockWireEntry> | undefined): PosStockAnswer {
  const answer: PosStockAnswer = {};
  for (const [id, row] of Object.entries(body ?? {})) {
    const state = (row as { state?: unknown } | undefined)?.state;
    if (state === 'never_counted') {
      answer[id] = { state: 'never_counted' };
      continue;
    }
    if (state === 'counted') {
      const line = row as Extract<PosStockWireEntry, { state: 'counted' }>;
      answer[id] = {
        state: 'counted',
        quantity: line.quantity,
        countedAt: line.counted_at ?? null,
      };
      continue;
    }
    if (state === 'unsellable') {
      const line = row as Extract<PosStockWireEntry, { state: 'unsellable' }>;
      answer[id] = {
        state: 'unsellable',
        quantity: line.quantity,
        countedAt: line.counted_at ?? null,
        unusable: {
          reason: line.unusable.reason,
          batchNumber: line.unusable.batch_number,
          expiryDate: line.unusable.expiry_date,
        },
      };
      continue;
    }
    throw new Error(
      `/pos/stock answered ${id} with no state this client understands ` +
        `(${JSON.stringify(state)}). The endpoint and the client disagree about the shape - ` +
        'refusing the answer rather than reading it as an empty shelf.',
    );
  }
  return answer;
}

export async function getPosStock(
  branchId: string,
  medicationIds: string[],
): Promise<PosStockAnswer> {
  const params = new URLSearchParams({ branch_id: branchId });
  for (const id of medicationIds) {
    params.append('medication_ids', id);
  }
  return parsePosStock(
    await apiFetch<Record<string, PosStockWireEntry>>(`/api/v1/pos/stock?${params.toString()}`),
  );
}

export interface PosLevel {
  id: string;
  level: number;
  name_ar: string;
  selling_price: string;
  is_default_sale: boolean;
  smallest_unit_factor?: string | null;
}

export interface PosScan {
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  packaging_id: string;
  packaging_name_ar: string;
  level: number;
  selling_price: string;
  requires_prescription: boolean;
  controlled_substance: boolean;
  /** Branch-scoped shelf slot (None when no branch given / never slotted). */
  shelf_location: string | null;
  /** Branch-scoped sellable stock in smallest unit (None when no branch given). */
  available_quantity?: string | null;
  /** F-09: shelf life of the batch this sale would pick, when it is short. */
  expiry_warning?: ExpiryWarning | null;
  levels: PosLevel[];
}

export interface ExpiryWarning {
  expiry_date: string;
  days_left: number;
  level: 'critical' | 'warning';
}

/** Exact barcode or full GS1 DataMatrix element string (Egyptian 2D codes).
 * branchId enriches the response with the branch-scoped shelf slot. */
export function posScan(code: string, branchId?: string) {
  const params = new URLSearchParams({ barcode: code });
  if (branchId) params.set('branch_id', branchId);
  return apiFetch<PosScan>(`/api/v1/pos/scan?${params.toString()}`);
}

export interface DdiInteractionAlert {
  interaction_id: string | null;
  ingredient_a: string;
  ingredient_b: string;
  ingredient_a_name?: string | null;
  ingredient_b_name?: string | null;
  severity: string | null;
  clinical_effect: string | null;
  mechanism: string | null;
  management: string | null;
  evidence_type: string | null;
  source_document_id: string | null;
  source_section: string | null;
  clinical_review_status?: string | null;
  runtime_action?: string | null;
  evidence_count?: number | null;
  source_document_ids?: string[];
  source_urls?: string[];
  evidence_excerpt?: string | null;
}

export interface DdiUnidentifiedItem {
  kind: 'dataset' | 'medication' | 'ingredient' | string;
  id: string;
  name?: string;
  reason: string;
}

/** How the ingredient identity behind a check was established. */
export type DdiIdentityBasis = 'reviewed' | 'machine' | 'missing';

export interface DdiIdentityBasisEntry {
  medication_id: string;
  basis: DdiIdentityBasis;
}

export interface DdiCheckResult {
  check_completed: boolean;
  /** Per medicine, and the basket as its weakest link. */
  identity_basis?: {
    basket: DdiIdentityBasis | null;
    medications: DdiIdentityBasisEntry[];
  };
  status:
    | 'dataset_unavailable'
    | 'check_failed_or_incomplete'
    | 'review_required'
    | 'interaction_warning'
    | 'completed_no_approved_interactions'
    | string;
  has_interactions: boolean;
  has_warnings: boolean;
  all_ingredients_identified: boolean;
  medication_ids: string[];
  mapped_medication_ids?: string[];
  ingredient_ids: string[];
  unidentified: DdiUnidentifiedItem[];
  identified_no_pairs_in_dataset: boolean;
  alerts: DdiInteractionAlert[];
  test_warnings: DdiInteractionAlert[];
  source_warnings: DdiInteractionAlert[];
  review_required: DdiInteractionAlert[];
  dataset_id: string | null;
  dataset_version: string | null;
  /** How the active release was reviewed. null when no release is available. */
  review_basis: ReviewBasis | null;
  /** True only for a human-attested release; gates every claim of review. */
  review_verified: boolean;
  dataset_scope: 'basket_only' | string;
  check_hash: string | null;
}

export interface DdiOverrideReason {
  code: string;
  label_ar: string;
  label_en: string;
  applies_to: 'major' | 'contraindicated' | 'all' | string;
}

export interface DdiAckResponse {
  token: string;
  expires_at: string;
  review_id: string;
}

export interface DdiBasketItemInput {
  medication_id: string;
  packaging_id: string;
  quantity: string;
}

/** Offline DDI pre-check. Candidates are returned separately from clinical alerts. */
export function checkPosDrugInteractions(input: {
  // REQUIRED, BECAUSE THE SERVER REQUIRES IT AND A TOKEN MINTED WITHOUT IT CAN NEVER BE SPENT.
  // `branch_id` was optional here while the API took it as optional, and the till sent
  // `branchId || undefined`, so a till with no branch minted an acknowledgment the sale would
  // refuse - a failure that arrived later, in the wrong place, as "acknowledgement does not match
  // this basket". The type follows the API now (74567858 made it a required uuid).
  branch_id: string;
  basket_items?: DdiBasketItemInput[];
  medication_ids?: string[];
  ingredient_ids?: string[];
}) {
  return apiFetch<DdiCheckResult>('/api/v1/pos/ddi-check', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

/**
 * A manager opens the sale a failed interaction check blocked.
 *
 * The manager's credentials are verified server-side and never stored; the grant is written to the
 * DDI audit log, naming the failure, before the token is returned. `failure` is required by the API
 * as well as here - an override that cannot say what it overrode is not a record of anything.
 */
export function issueDdiOverride(input: {
  branch_id: string;
  basket_items: DdiBasketItemInput[];
  failure: string;
  approver_username: string;
  approver_password: string;
}) {
  return apiFetch<{ token: string; approved_by_name: string; failure: string; expires_at: string }>(
    '/api/v1/pos/ddi-override',
    { method: 'POST', body: JSON.stringify(input) },
  );
}

export function listDdiOverrideReasons() {
  return apiFetch<{ reasons: DdiOverrideReason[] }>('/api/v1/pos/ddi-override-reasons');
}

export function acknowledgeDdiFast(input: {
  branch_id: string;
  fingerprint_kind: 'full_check' | 'basket_only';
  fingerprint: string;
  kind: 'alerts_ack' | 'check_skipped';
  highest_severity?: string | null;
  decisions: Array<Record<string, unknown>>;
  dataset_version?: string | null;
}) {
  return apiFetch<DdiAckResponse>('/api/v1/pos/ddi-ack', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function reverifyDdiAck(input: {
  branch_id: string;
  target_username?: string;
  password: string;
  fingerprint_kind: 'full_check' | 'basket_only';
  fingerprint: string;
  kind?: 'alerts_ack' | 'check_skipped';
  decisions: Array<Record<string, unknown>>;
  dataset_version?: string | null;
}) {
  return apiFetch<DdiAckResponse>('/api/v1/auth/re-verify', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export interface PosSaleLine {
  medication_id: string;
  packaging_id: string;
  quantity: string;
  /** P2-M8 — required when the scanned item is requires_prescription=true. */
  prescription_item_id?: string;
  /**
   * A sale above the recorded stock, acknowledged by the cashier holding the box. Per line and
   * explicit: the server refuses an oversell line without it, so this is the only way to sell
   * past the shelf. `quantity_on_hand` is what the till believed it saw, recorded beside the
   * server's own figure.
   */
  acknowledge_oversell?: boolean;
  quantity_on_hand?: string;
  /**
   * A LINE SOLD BELOW WHAT ITS BATCH COST, acknowledged by the cashier who is selling it.
   *
   * The server refuses such a line with E-POS-002 until it carries this flag, and records the
   * variance under the cashier's name; on a branch whose settings refuse below-cost sales it
   * answers E-POS-003 instead, which no flag clears (sales_service._refuse_below_cost). The flag
   * was accepted by the route and sent by nobody, so the refusal offered an acknowledgement the
   * till had no way to give.
   */
  acknowledge_below_cost?: boolean;
}

export interface PosSaleItem {
  medication_id: string;
  batch_id: string;
  quantity: string;
  qty_smallest: string;
  line_total: string;
}

export interface PosSaleResult {
  invoice_id: string;
  invoice_number: string;
  currency_code: string;
  subtotal: string;
  discount_amount: string;
  tax_amount: string;
  total: string;
  points_redeemed: number;
  payment_method: string;
  /** WAVE 2: the money-ledger tender lines (one per method; two for a split). */
  payments?: Array<{
    method: 'cash' | 'card' | 'wallet' | 'bank_transfer' | 'credit' | 'store_credit';
    amount: string;
  }>;
  tendered_amount: string | null;
  change_amount: string | null;
  cash_session_id: string | null;
  customer_id: string | null;
  points_earned: number | null;
  items: PosSaleItem[];
}

export function createPosSale(
  input: {
    branch_id: string;
    lines: PosSaleLine[];
    /** Single-method sale. Send either this or `payments`, never both. */
    payment_method?: 'cash' | 'card';
    /** WAVE 2 split tender: omit `amount` on at most one line = the rest of the total. */
    payments?: Array<{
      method: 'cash' | 'card' | 'wallet' | 'bank_transfer' | 'credit' | 'store_credit';
      amount?: string;
    }>;
    tendered?: string;
    customer_id?: string;
    redeem_points?: number;
    // P2-M3 (review C2): 2D pack serials scanned for tracked meds at dispense.
    serials?: string[];
    // DDI-M5: single-use acknowledgment token bound to check_hash.
    ddi_ack_token?: string;
    // WAVE 1 (R-04): replaying the same key with the same sale returns the original
    // invoice instead of creating a second one. The key is no longer a field here:
    // apiFetch mints it and sends the `Idempotency-Key` header for every mutating
    // request (lib/idempotency.ts), which is the one place that decides what the key
    // is. The server still accepts the body field for older clients.
    // WAVE 2 / D-05: manual % discount off the gross total. The SERVER decides whether
    // the caller may do it alone; otherwise it answers E-DSC-001 and a manager's
    // single-use token (requestDiscountApproval) goes in `discount_approval_token`.
    discount_percent?: string;
    discount_approval_token?: string;
    /**
     * THE TOTAL THE CUSTOMER WAS TOLD, in the currency's own decimals ("128.50").
     *
     * The request carries no prices - the server prices the cart at submit - so a medicine whose
     * price moved between the scan and the pay press used to post at the new figure, silently, and
     * the gap surfaced at the drawer count. The server compares this to the total it computed and
     * answers 409 E-PRC-001 with both figures when they differ (sales_service.create_sale).
     *
     * Omitted, the sale posts at whatever the server computes. That is the defect: the guard is in
     * the server either way, and a client that does not send the figure never reaches it.
     */
    expected_total?: string;
  },
  options?: {
    /**
     * THE ATTEMPT'S OWN KEY (lib/sale-attempt.ts).
     *
     * apiFetch mints a key from the request content for every mutating call, and for a sale that is
     * not enough: that key lives in module state, so a reload loses it and the retry after a lost
     * response becomes a second invoice. The till persists the attempt and passes its key here, and
     * apiFetch keeps a header a caller has set.
     */
    idempotencyKey?: string;
  },
) {
  return apiFetch<PosSaleResult>('/api/v1/pos/sale', {
    method: 'POST',
    body: JSON.stringify(input),
    ...(options?.idempotencyKey ? { headers: { 'Idempotency-Key': options.idempotencyKey } } : {}),
  });
}

/** What the server says about a sale attempt, read back by its key. */
export interface SaleAttemptLookup {
  found: boolean;
  invoice_id: string | null;
  invoice_number: string | null;
  total: string | null;
  currency_code: string | null;
  payment_method: string | null;
  created_at: string | null;
}

/**
 * DID THIS ATTEMPT POST? The read behind the till's reconciliation.
 *
 * The invoice is written in the same transaction as the stock and the money and carries the
 * client's key, so `found: false` is a sale that never happened, not a missing answer.
 */
export function getSaleAttempt(branchId: string, idempotencyKey: string) {
  const params = new URLSearchParams({ branch_id: branchId, idempotency_key: idempotencyKey });
  return apiFetch<SaleAttemptLookup>(`/api/v1/pos/sale/attempt?${params.toString()}`);
}

export interface DiscountApproval {
  token: string;
  discount_percent: number;
  approved_by_name: string;
  expires_at: string;
}

/** A manager types their own credentials; the password is never stored or logged. */
export function requestDiscountApproval(input: {
  branch_id: string;
  discount_percent: string;
  approver_username: string;
  approver_password: string;
}) {
  return apiFetch<DiscountApproval>('/api/v1/pos/discount-approval', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

// ---- Customers + loyalty (P2-M5) ----

export interface CustomerSummary {
  id: string;
  name: string;
  phone: string | null;
  loyalty_points: number;
  is_active: boolean;
  has_national_id: boolean;
  has_insurance_number: boolean;
}

export interface CustomerDetail extends CustomerSummary {
  /** Null on every read now: the values come from revealCustomerIdentifiers and nowhere else. */
  national_id: string | null;
  insurance_number: string | null;
  /** True when THIS CALLER cannot reveal - a fact about the user, not about the response. */
  identifiers_withheld: boolean;
  notes: string | null;
  created_at: string;
}

export interface NewCustomer {
  name: string;
  phone?: string | null;
  national_id?: string | null;
  insurance_number?: string | null;
  notes?: string | null;
  /** "I saw the candidates and this is a different person." Without it the API answers 409. */
  acknowledge_duplicate?: boolean;
}

export interface LoyaltyTxn {
  id: string;
  points_delta: number;
  txn_type: string;
  reference_type: string | null;
  reference_id: string | null;
  reason: string | null;
  created_at: string;
}

export interface CustomerHistoryRow {
  invoice_id: string;
  invoice_number: string;
  created_at: string;
  total: string;
  currency_code: string;
  status: string;
}

export function listCustomers(opts: { search?: string; activeOnly?: boolean } = {}) {
  const params = new URLSearchParams({ limit: '100' });
  if (opts.search) params.set('search', opts.search);
  if (opts.activeOnly) params.set('active_only', 'true');
  return apiFetch<CustomerSummary[]>(`/api/v1/customers?${params.toString()}`);
}

export function getCustomer(id: string) {
  return apiFetch<CustomerDetail>(`/api/v1/customers/${id}`);
}

/**
 * A customer that looks like the one being created. The API answers 409 E-CUS-001 with these
 * before it writes anything, and the screen shows them rather than an "are you sure" box: a rule
 * gets dismissed, a name and a phone number and the last time they were here does not.
 */
export interface DuplicateCandidate {
  id: string;
  name: string | null;
  phone: string | null;
  /** Which keys matched: 'phone' and/or 'national_id'. */
  matched_on: string[];
  /** The last invoice this person bought, or null if they never have. */
  last_visit_at: string | null;
}

export function createCustomer(body: NewCustomer) {
  return apiFetch<CustomerDetail>('/api/v1/customers', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

// ---- The till's own customer read (POS) ----

/**
 * What the counter may know about a person: four facts and an identity.
 *
 * Deliberately NOT CustomerSummary. The customers screen's summary carries flags about
 * identifiers the till must never see (has_national_id, has_insurance_number) and none of the
 * money: the counter decides one thing - who owes this sale - so it gets the loyalty balance,
 * the outstanding balance and whether the account has credit terms, and nothing else. The
 * server answers this shape from /pos/customers, not from /customers.
 */
export interface PosCustomer {
  id: string;
  name: string;
  phone: string | null;
  loyalty_points: number;
  /** What this branch is owed, as the wire carries it ("128.50") - the figure a collection here settles. */
  balance: string;
  /**
   * What the customer owes across every branch ("380.00").
   *
   * The till leads with `balance` because a number the cashier cannot collect against is a
   * trap, and shows this beside it because a number that hides the real debt is a lie. Equal to
   * `balance` when the till has no branch context, and then the screen draws one line.
   */
  owed_all_branches: string;
  /** Null when the account has no credit terms: the till draws no on-account control at all. */
  credit_limit: string | null;
}

export function searchPosCustomers(term: string) {
  const params = new URLSearchParams({ search: term });
  return apiFetch<PosCustomer[]>(`/api/v1/pos/customers?${params.toString()}`);
}

export function getPosCustomer(id: string) {
  return apiFetch<PosCustomer>(`/api/v1/pos/customers/${id}`);
}

export function updateCustomer(id: string, patch: Partial<NewCustomer> & { is_active?: boolean }) {
  return apiFetch<CustomerDetail>(`/api/v1/customers/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  });
}

/**
 * NOT REACHABLE FROM THE UI, ON PURPOSE, AND NOT AN OVERSIGHT.
 *
 * This is a SOFT delete: it keeps the person's name and phone and marks the record inactive. Erasure -
 * the thing that removes the name - lives behind /privacy/* and is a different act with a different
 * audit trail. Whether a pharmacist may delete a customer from the profile screen is therefore a
 * records-retention question before it is a UI question, and it is on the legal-review list rather than
 * decided in a page. The tab's own behaviour for a record that disappears is built and tested
 * (`setTabName(href, null)` drops the name and leaves the kind); it is simply not reachable until that
 * decision lands.
 */
export function deleteCustomer(id: string) {
  return apiFetch<{ deleted: boolean }>(`/api/v1/customers/${id}`, { method: 'DELETE' });
}

export function listLoyalty(id: string) {
  return apiFetch<{ balance: number; transactions: LoyaltyTxn[] }>(
    `/api/v1/customers/${id}/loyalty`,
  );
}

export function adjustLoyalty(id: string, pointsDelta: number, reason: string) {
  return apiFetch<CustomerDetail>(`/api/v1/customers/${id}/loyalty`, {
    method: 'POST',
    body: JSON.stringify({ points_delta: pointsDelta, reason }),
  });
}

export function customerHistory(id: string) {
  return apiFetch<CustomerHistoryRow[]>(`/api/v1/customers/${id}/history`);
}

// ---- Customer profile (22 Dec) — one read for one page -------------------------------
//
// The list answers "who is this". The profile answers "what happened to this person", and it
// is ONE request because it is one page: eight requests would be eight loading states and
// eight failure states, and the pharmacist would read whichever landed last.

export interface CustomerProfileLine {
  name: string;
  name_en: string | null;
  strength: string | null;
  unit: string;
  quantity: string;
  unit_price: string;
  line_total: string;
}

export interface CustomerProfileInvoice {
  id: string;
  invoice_number: string;
  created_at: string;
  total: string;
  currency_code: string;
  status: string;
  payment_method: string;
  lines: CustomerProfileLine[];
}

export interface CustomerProfileRxItem {
  name: string;
  name_en: string | null;
  prescribed: string;
  prescribed_smallest: string;
  dispensed_smallest: string;
  is_dispensed: boolean;
}

export interface CustomerProfilePrescription {
  id: string;
  reference: string;
  prescription_date: string;
  valid_until: string;
  status: string;
  doctor_name: string;
  created_at: string;
  items: CustomerProfileRxItem[];
}

export interface CustomerProfileReturn {
  id: string;
  return_number: string;
  created_at: string;
  total: string;
  currency_code: string;
  reason: string | null;
  refund_method: string;
  invoice_number: string;
  lines: Array<{ name: string; name_en: string | null; quantity: string; line_total: string }>;
}

export interface CustomerClinicalFlag {
  id: string;
  kind: 'allergy' | 'condition';
  label: string;
  severity: string | null;
  note: string | null;
  created_at: string;
}

export interface CustomerProfile {
  customer: CustomerDetail;
  is_anonymised: boolean;
  erased_at: string | null;
  /**
   * TRUE WHEN THE CALLER MAY NOT READ THE PURCHASE HISTORY.
   *
   * The API withholds the invoice LINES, the prescriptions and the return lines from a caller
   * without customers.history.view, and keeps the headers: a cashier taking a payment needs the
   * number, the status and what is owed. Without this flag the screen would draw an empty list
   * and the reader would conclude the person never bought anything - the two states are not the
   * same and only one of them is true.
   */
  history_withheld: boolean;
  account: {
    credit_limit: string | null;
    balance: string;
    available_credit: string | null;
    store_credit_balance: string;
    is_active: boolean;
  };
  clinical: { allergies: CustomerClinicalFlag[]; conditions: CustomerClinicalFlag[] };
  invoices: CustomerProfileInvoice[];
  prescriptions: CustomerProfilePrescription[];
  returns: CustomerProfileReturn[];
  loyalty: { balance: number; transactions: LoyaltyTxn[] };
  ledger: Array<{
    entry_type: string;
    amount: string;
    business_day: string;
    created_at: string;
    note: string | null;
    method: string | null;
  }>;
  store_credit: Array<{ entry_type: string; amount: string; created_at: string }>;
  last_interaction_at: string | null;
}

/** THE ONLY CALL THAT RETURNS A NATIONAL ID OR AN INSURANCE NUMBER.
 *
 * The profile read carries neither, on purpose: a page opened to look up a phone number is not a
 * request to see a person's national number, and the API writes a reveal row for this call only.
 * The value lives in the caller's state and nowhere else - never in the query cache, where it would
 * outlive the screen that asked for it and reappear without a reveal.
 */
export function revealCustomerIdentifiers(id: string) {
  return apiFetch<{ national_id: string | null; insurance_number: string | null }>(
    `/api/v1/customers/${id}/identifiers/reveal`,
    { method: 'POST' },
  );
}

export function getCustomerProfile(id: string) {
  return apiFetch<CustomerProfile>(`/api/v1/customers/${id}/profile`);
}

/** What this person has bought, per medicine, newest purchase first.
 *
 * GATED ON customers.history.view, not customers.view: the endpoint refuses a cashier, so a
 * screen that renders this must also check the permission before it asks - the API is the
 * enforcement, the check here is only to avoid drawing a guaranteed failure.
 *
 * Quantities arrive in SMALLEST UNITS with `smallest_unit` naming them. They are not summed
 * across medicines, because 30 tablets and 30 millilitres are not the same thing.
 */
export function getCustomerMedications(id: string) {
  return apiFetch<CustomerMedicationRow[]>(`/api/v1/customers/${id}/medications`);
}

/** Everything that happened with this person, newest first, in the shared timeline's shape. */
export function getCustomerTimeline(id: string, params: { limit?: number; offset?: number } = {}) {
  const search = new URLSearchParams();
  if (params.limit !== undefined) search.set('limit', String(params.limit));
  if (params.offset !== undefined) search.set('offset', String(params.offset));
  const query = search.toString();
  return apiFetch<CustomerTimeline>(`/api/v1/customers/${id}/timeline${query ? `?${query}` : ''}`);
}

/** This customer's figures. `not_computable` lists what the records cannot answer, and why. */
export function getCustomerAnalytics(id: string) {
  return apiFetch<CustomerAnalytics>(`/api/v1/customers/${id}/analytics`);
}

export type CustomerMedicationRow = {
  medication_id: string;
  name: string;
  name_en: string | null;
  scientific_name: string | null;
  strength: string | null;
  dosage_form: string | null;
  as_sold: boolean;
  quantity_smallest_total: string;
  smallest_unit: string | null;
  value_total: string;
  times_purchased: number;
  line_count: number;
  returned_smallest_total: string;
  first_purchased_at: string;
  last_purchased_at: string;
};

export type CustomerTimelineEntry = {
  id: string;
  chain_seq: number | null;
  at: string;
  action: string;
  family: string;
  role: string;
  actor: { id: string; username: string; full_name: string | null } | null;
  approver: { id: string; username: string; full_name: string | null } | null;
  reason: string | null;
  entity: { type: string; id: string | null; reference: string | null };
  links: Array<{ entity_type: string; entity_id: string; relation: string }>;
  amount: string | null;
  currency_code: string | null;
  amount_direction: string | null;
  branch: { id: string; name: string | null } | null;
  ip_address: string | null;
  metadata: Record<string, unknown>;
  tiebreak: string;
};

export type CustomerTimeline = {
  entity: { type: string; id: string };
  window: { since: string | null; until: string | null };
  entries: CustomerTimelineEntry[];
  total: number;
  next_offset: number | null;
};

export type CustomerAnalytics = {
  /** The currency every amount in this payload is in. Sent, not assumed. */
  currency_code: string;
  customer_id: string;
  relationship: {
    first_purchase_at: string | null;
    last_purchase_at: string | null;
    visit_days: number;
    invoices: number;
    cancelled_invoices: number;
    average_days_between_visits: number | null;
  };
  spending: { gross: string; returned: string; net: string; average_invoice: string | null };
  returns: { count: number; value: string };
  account: {
    balance: string;
    credit_charged: string;
    collected: string;
    payments: number;
    last_payment_at: string | null;
    settled_share: string | null;
  };
  rhythm: {
    busiest_weekday: { weekday: number; label: string; visits: number } | null;
    busiest_month: { month: number; label: string; visits: number } | null;
  };
  top_medicines_by_value: CustomerAnalyticsMedicine[];
  top_medicines_by_times: CustomerAnalyticsMedicine[];
  not_computable: Array<{ metric: string; reason: string }>;
};

export type CustomerAnalyticsMedicine = {
  medication_id: string;
  name: string;
  times_purchased: number;
  value_total: string;
  quantity_smallest_total: string;
  smallest_unit: string | null;
  last_purchased_at: string;
};

/** The same person, already on file. Asked before the form is submitted, not after. */
export function findDuplicateCustomers(opts: { phone?: string; nationalId?: string }) {
  const params = new URLSearchParams();
  if (opts.phone) params.set('phone', opts.phone);
  if (opts.nationalId) params.set('national_id', opts.nationalId);
  return apiFetch<Array<CustomerSummary & { matched_on: string[] }>>(
    `/api/v1/customers/duplicates?${params.toString()}`,
  );
}

export function addClinicalFlag(
  id: string,
  body: {
    kind: 'allergy' | 'condition';
    label: string;
    severity?: string | null;
    note?: string | null;
  },
) {
  return apiFetch<CustomerClinicalFlag>(`/api/v1/customers/${id}/clinical`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function removeClinicalFlag(id: string, flagId: string) {
  return apiFetch<{ deleted: boolean }>(`/api/v1/customers/${id}/clinical/${flagId}`, {
    method: 'DELETE',
  });
}

// ---- Cash sessions (P1-M10) ----

export interface CashSessionInfo {
  id: string;
  branch_id: string;
  cashier_id: string;
  /** F-06: the counter this drawer sits on; null when the gateway could not place it. */
  till_id: string | null;
  status: string;
  opening_float: string;
  opened_at: string;
  closed_at: string | null;
  /**
   * WHO CLOSED THE DRAWER. `closed_by` has been on the row since the first migration and no read sent it, so
   * the screen could not say who closed a till and the two-till conflict state could not exist. The name is
   * joined by the API so the screen needs no second request, and it falls back to the username because a full
   * name is optional on a user row.
   */
  closed_by: string | null;
  closed_by_name: string | null;
  expected_cash: string | null;
  counted_cash: string | null;
  discrepancy: string | null;
  closing_notes: string | null;
}

export interface CashSessionSummary {
  /**
   * THE PARTS OF `cash_count`, SO THE TOTAL CAN BE CHECKED RATHER THAN TRUSTED. A cash movement is any
   * cash in or out of the drawer - a sale payment, an instalment of a split payment, a refund, a deposit,
   * a withdrawal - and an invoice is a sale document, so the two counts are different populations and the
   * screen printed 18 movements beside 6 invoices with nothing reconciling them (seat 3, round 12).
   * `cash_payment_count + cash_refund_count + cash_in_count + cash_out_count === cash_count`, and the
   * fixture asserts it.
   */
  cash_payment_count: number;
  cash_count: number;
  cash_total: string;
  cash_refund_count: number;
  cash_refunded: string;
  card_count: number;
  card_total: string;
  card_refund_count: number;
  card_refunded: string;
  store_credit_refunded: string;
  /** WAVE 2 / D-03: debt collected this shift (already inside cash_total/card_total). */
  cash_collections: string;
  card_collections: string;
  cash_expense_count: number;
  cash_expenses: string;
  /** WAVE 2 / B-16: cash paid in to / out of the drawer outside a sale. */
  cash_in_count: number;
  cash_in_total: string;
  cash_out_count: number;
  cash_out_total: string;
  tendered_total: string;
  change_total: string;
  expected_cash: string;
}

export interface CashSessionRow {
  id: string;
  status: string;
  opening_float: string;
  opened_at: string;
  closed_at: string | null;
  closed_by: string | null;
  closed_by_name: string | null;
  expected_cash: string | null;
  counted_cash: string | null;
  discrepancy: string | null;
  closing_notes: string | null;
  cashier_username: string;
  cashier_full_name: string;
}

export interface DayZReport {
  date: string;
  sessions: CashSessionRow[];
  cash_in_session: { count: number; total: string };
  card_in_session: { count: number; total: string };
  cash_outside_sessions: { count: number; total: string };
  card_outside_sessions: { count: number; total: string };
  invoice_count: number;
  total_sales: string;
  /**
   * THE DAY'S SALES AS THEY WERE ANNOUNCED WHEN ITS DRAWER CLOSED - and it is NOT `total_sales`.
   *
   * `total_sales` is the day's COMPLETED sales right now, so it DROPS when an invoice is cancelled
   * after the close (the verifier measured 30.00 -> 0.00). `total_sales_as_announced` is the figure
   * that must not move, and `settlements` is the document that names the change. One letter apart in
   * meaning and seven in spelling: a client that reads only `total_sales` shows a pharmacy's
   * yesterday falling with nothing to explain it, which is the one thing part 3's exit condition
   * forbids.
   */
  total_sales_as_announced: string;
  /** What was posted against the closed day afterwards: the settlement documents, and their sum. */
  settlements: { count: number; total: string };
  refunds_cash: { count: number; total: string };
  refunds_card: { count: number; total: string };
  refunds_store_credit: { count: number; total: string };
  refunds_debt_relief: { count: number; total: string };
  credit_sales: { count: number; total: string };
  store_credit_sales: { count: number; total: string };
  // A TRADE-IN IS TENDERED VALUE, AND THE SERVER COUNTS IT AS SALES (cashier_service.py:823). The
  // client's view was short this bucket, so a day with a trade-in had a gross the client could not
  // reproduce - and a chain that cannot reproduce the gross reports a mismatch on a day that adds
  // up, which teaches its reader to ignore the one warning that matters.
  exchange_sales: { count: number; total: string };
  collections_cash: { count: number; total: string };
  collections_card: { count: number; total: string };
  total_refunds: string;
  net_total_sales: string;
  expenses_cash: { count: number; total: string };
  expenses_card: { count: number; total: string };
  expenses_bank_transfer: { count: number; total: string };
  total_expenses: string;
  drawer_cash_in: { count: number; total: string };
  drawer_cash_out: { count: number; total: string };
}

export function openCashSession(branchId: string, openingFloat: string) {
  return apiFetch<CashSessionInfo>('/api/v1/cashier/sessions/open', {
    method: 'POST',
    body: JSON.stringify({ branch_id: branchId, opening_float: openingFloat }),
  });
}

/** What the till has to be told about ETA e-receipts on this branch (patch 19).
 *
 *  Read-only and non-blocking: patches 17 and 18 took the refusals out of the sale and the print,
 *  and a silence is not the same as a fix. `missing` is the API's own list, produced by the same
 *  function the enrollment refusal uses, so the notice and the refusal cannot disagree. */
export type EreceiptReadiness = {
  enrolled: boolean;
  ready: boolean;
  missing: string[];
};

export function getEreceiptReadiness(branchId: string) {
  return apiFetch<EreceiptReadiness>(`/api/v1/pos/ereceipt-readiness?branch_id=${branchId}`);
}

export function getCurrentCashSession(branchId: string) {
  return apiFetch<{ session: CashSessionInfo | null; summary: CashSessionSummary | null }>(
    `/api/v1/cashier/sessions/current?branch_id=${branchId}`,
  );
}

export function closeCashSession(sessionId: string, countedCash: string, notes?: string) {
  return apiFetch<CashSessionInfo>(`/api/v1/cashier/sessions/${sessionId}/close`, {
    method: 'POST',
    body: JSON.stringify({ counted_cash: countedCash, notes: notes || null }),
  });
}

export interface CashMovementInfo {
  id: string;
  direction: 'in' | 'out';
  amount: string;
  reason_code: string;
  note: string | null;
  created_at: string;
}

/** WAVE 2 / B-16: pay cash into / out of the open drawer (reason required). */
export function recordCashMovement(
  sessionId: string,
  input: { direction: 'in' | 'out'; amount: string; reason_code: string; note?: string },
) {
  return apiFetch<{ movement: CashMovementInfo; summary: CashSessionSummary }>(
    `/api/v1/cashier/sessions/${sessionId}/movements`,
    { method: 'POST', body: JSON.stringify({ ...input, note: input.note || null }) },
  );
}

export interface TillZReport {
  /** Null when the report is the branch's day because no counter was asked for. */
  till: { id: string; code: string; label: string } | null;
  day: string;
  sessions: {
    session_id: string;
    cashier_id: string;
    status: string;
    opened_at: string;
    closed_at: string | null;
    closed_by: string | null;
    closed_by_name: string | null;
    cash_total: string;
    card_total: string;
    expected_cash: string;
    /** Cash that moved after this drawer was counted; the equation closes only with it. */
    post_close_cash: string;
    counted_cash: string | null;
    discrepancy: string | null;
  }[];
  session_count: number;
  cash_total: string;
  card_total: string;
  cash_in_total: string;
  cash_out_total: string;
  /**
   * The part of cash_out_total that settled distributor invoices, named on its own line: a generic
   * outflow does not say where the money went, and the owner's first question about a short drawer
   * is whether the pharmacy paid a supplier out of it.
   */
  supplier_payments: {
    count: number;
    total: string;
    suppliers: { supplier_id: string; name: string | null; count: number; total: string }[];
  };
  /** Money already in the drawer when the shift opened — no sale explains it. */
  opening_float_total: string;
  /** Cash paid out of the drawer as an expense (card expenses are not here). */
  cash_expenses_total: string;
  expected_cash: string;
  post_close_cash: string;
  counted_cash: string;
  /** Sessions on this branch/day that belong to no counter. Never folded in. */
  unattributed_sessions: number;
}

/** F-06: one counter's Z — built from that till's own sessions, not the branch. */
export function getTillZReport(branchId: string, tillId: string, day?: string) {
  const params = new URLSearchParams({ branch_id: branchId, till_id: tillId });
  if (day) params.set('day', day);
  return apiFetch<TillZReport>(`/api/v1/cashier/z-report?${params.toString()}`);
}

/** F-03: the seal printed on a closed session's Z report. */
export interface SessionAuditSeal {
  chain_seq: number;
  row_hash: string;
  sealed_at: string;
}

/**
 * Money that moved through a CLOSED drawer after it was closed.
 *
 * A refund against a sale whose drawer has already been counted used to be left unattributed:
 * cash left the building with no session, no drawer and no Z line, and the session's frozen
 * `expected_cash` stayed as it was. The API now attributes that refund to the sale's session and
 * reports it here.
 *
 * THE FROZEN FIGURES NEVER MOVE, which is why this carries `as_of`. A reprint at 09:12 showing
 * 150.00 moved after the close and a print at 23:04 showing none are both true statements about
 * when they were made. A document that changes silently is a claim; one that dates itself is a
 * record - so the screen prints the figure BESIDE its timestamp and never alone.
 */
export interface PostCloseMovement {
  count: number;
  cash_total: string;
  as_of: string;
  closed_at: string | null;
  closed_by: string | null;
  closed_by_name: string | null;
  applies: boolean;
}

/** F-03 + F-06: one session's Z snapshot, including the audit seal taken at close. */
export function getSessionZ(sessionId: string) {
  return apiFetch<{
    session: CashSessionInfo;
    summary: CashSessionSummary;
    audit_seal: SessionAuditSeal | null;
    /** Absent on an API that does not compute it; present (possibly with count 0) once it does. */
    post_close?: PostCloseMovement | null;
  }>(`/api/v1/cashier/sessions/${sessionId}/report`);
}

export function getZReport(branchId: string, day?: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  if (day) params.set('day', day);
  return apiFetch<DayZReport>(`/api/v1/cashier/z-report?${params.toString()}`);
}

// ---- Receipt printing (P1-M9) ----

export interface ReceiptLine {
  name: string;
  unit_name: string;
  quantity: string;
  unit_price: string;
  line_total: string;
}

export interface InvoiceReceipt {
  invoice_id: string;
  invoice_number: string;
  created_at: string;
  created_at_display: string;
  payment_method: string;
  payment_method_display: string;
  /** WAVE 2: tender lines from the money ledger (shown when the sale was split). */
  payments?: Array<{ method: string; display: string; amount: string }>;
  currency_code: string;
  currency_symbol: string;
  subtotal: string;
  discount: string;
  tax: string;
  total: string;
  tendered_amount: string | null;
  change_amount: string | null;
  branch_name: string;
  pharmacy_name: string;
  address: string | null;
  phone: string | null;
  license_number: string | null;
  tax_registration_no: string | null;
  thank_you_message: string;
  return_policy: string | null;
  paper_size: string;
  show_qr_code: boolean;
  show_pharmacist_signature: boolean;
  qr_content: string | null;
  /** The ETA outbox row's own status for this sale (select_receipt_qr in
   *  services/receipt_service.py): pending / held / accepted / validated /
   *  failed / rejected / invalid / unconfirmed / abandoned, or one of the two
   *  states only a receipt can have, `missing` and `qr_unavailable`. Null when
   *  the branch is not enrolled in ETA, which is an ordinary receipt with
   *  nothing to say.
   *
   *  The response also carries eta_uuid. The id only says a document exists;
   *  the state says whether the authority took it, which is the question.
   *  The vocabulary lives in lib/ereceipt-state.ts. */
  ereceipt_state: string | null;
  thermal_ready: boolean;
  lines: ReceiptLine[];
}

/** Composed receipt (same source as the thermal print) — feeds browser printing. */
export function getInvoiceReceipt(invoiceId: string) {
  return apiFetch<InvoiceReceipt>(`/api/v1/pos/invoices/${invoiceId}/receipt`);
}

export function printInvoice(invoiceId: string, opts: { open_drawer?: boolean } = {}) {
  return apiFetch<{ printed: boolean; drawer: boolean; bytes: number }>(
    `/api/v1/pos/invoices/${invoiceId}/print`,
    { method: 'POST', body: JSON.stringify(opts) },
  );
}

// ---- Purchasing: supplier management (P2-M1) ----
// Full supplier master under the purchases module. Distinct from the minimal
// {id,name} listSuppliers/createSupplier above (/inventory/suppliers), which the
// receiving picker still uses.

export interface SupplierDetail {
  id: string;
  name: string;
  contact_name: string | null;
  phone: string | null;
  email: string | null;
  address: string | null;
  tax_registration_no: string | null;
  payment_terms: string | null;
  is_active: boolean;
  notes: string | null;
}

export interface NewSupplier {
  name: string;
  contact_name?: string | null;
  phone?: string | null;
  email?: string | null;
  address?: string | null;
  tax_registration_no?: string | null;
  payment_terms?: string | null;
  notes?: string | null;
}

/** The same request as apiFetch, but with the envelope's meta kept.
 *
 * The catalogue footer reports how many items carry an Arabic name, and that
 * number has to come from the request that produced the rows - a second call
 * with its own filter is a number that can disagree with the table above it. */
export interface ApiMeta {
  page?: number;
  total?: number;
  per_page?: number;
  arabic?: { with_name: number; without_name: number };
}

export async function apiFetchWithMeta<T>(
  path: string,
  init?: RequestInit,
): Promise<{ data: T; meta: ApiMeta }> {
  const response = await fetch(path, {
    ...init,
    credentials: 'include',
    headers: {
      Accept: 'application/json',
      'Accept-Language': getLocale(),
      ...(init?.headers ?? {}),
    },
  });
  const body = (await response.json()) as {
    success: boolean;
    data: T;
    meta?: ApiMeta;
    error?: { code?: string; message?: string; details?: unknown };
  };
  if (!body.success) {
    // Carry the server's code, like apiFetch does: a screen that shows a bare
    // E-SYS-001 for a 403 tells the user nothing they can act on.
    throw new ApiRequestError(
      body.error?.code ?? 'E-SYS-001',
      body.error?.message ?? '',
      body.error?.details,
      response.status,
      retryAfterSeconds(response.headers.get('Retry-After')),
    );
  }
  return { data: body.data, meta: body.meta ?? {} };
}

export function listPurchaseSuppliers(opts: { search?: string; activeOnly?: boolean } = {}) {
  const params = new URLSearchParams({ limit: '100' });
  if (opts.search) params.set('search', opts.search);
  if (opts.activeOnly) params.set('active_only', 'true');
  return apiFetch<SupplierDetail[]>(`/api/v1/purchases/suppliers?${params.toString()}`);
}

export function createPurchaseSupplier(input: NewSupplier) {
  return apiFetch<SupplierDetail>('/api/v1/purchases/suppliers', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function updatePurchaseSupplier(id: string, values: Record<string, unknown>) {
  return apiFetch<SupplierDetail>(`/api/v1/purchases/suppliers/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(values),
  });
}

/** What we owe a distributor, and whether anything has ever been paid them.
 * `payments_recorded` is not decoration: while it is zero the balance is a
 * running total of everything ever delivered, and the screen must say so
 * rather than present it as today's debt. */
export interface SupplierBalance {
  supplier_id: string;
  balance: string;
  payments_recorded: number;
}

export function getSupplierBalance(id: string) {
  return apiFetch<SupplierBalance>(`/api/v1/purchases/suppliers/${id}/balance`);
}

export interface SupplierPaymentInput {
  amount: string;
  method: 'cash' | 'bank' | 'cheque';
  reference?: string;
  note?: string;
  branch_id: string;
}

export function recordSupplierPayment(id: string, input: SupplierPaymentInput) {
  return apiFetch<{ supplier_id: string; balance: string }>(
    `/api/v1/purchases/suppliers/${id}/payments`,
    { method: 'POST', body: JSON.stringify(input) },
  );
}

// ---- Purchasing: purchase orders (P2-M2) ----

export interface PurchaseItem {
  id: string;
  medication_id: string;
  packaging_id: string;
  /** Product name carried on the line by the order-detail response. */
  medication_name_ar: string | null;
  medication_name: string | null;
  packaging_name_ar: string | null;
  packaging_level: number | null;
  qty_ordered: string;
  qty_received: string;
  unit_cost: string;
  line_total: string;
}

/**
 * What the supplier ledger says is still owed on one order. Derived on the server
 * from the ledger every time the list is read — never typed in, never stored, so
 * a corrected ledger corrects the row.
 *
 * `uninvoiced` is not a kind of unpaid: nothing has been billed on that order yet,
 * so nothing is owed on it. A caller without the financial permission gets null.
 */
export interface PurchaseSettlement {
  state: 'uninvoiced' | 'unpaid' | 'part_paid' | 'paid';
  invoiced: string;
  settled: string;
  outstanding: string;
}

export interface PurchaseOrder {
  id: string;
  branch_id: string;
  supplier_id: string;
  po_number: string;
  status: string;
  order_date: string;
  expected_date: string | null;
  currency_code: string;
  subtotal: string;
  tax_amount: string;
  total: string;
  notes: string | null;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
  settlement?: PurchaseSettlement | null;
  items?: PurchaseItem[];
}

export interface NewPurchaseLine {
  medication_id: string;
  packaging_id: string;
  qty_ordered: string;
  unit_cost: string | null;
}

export interface NewReceiptLine {
  purchase_item_id: string;
  batch_number: string;
  expiry_date: string;
  quantity: string;
}

export function listPurchaseOrders(
  opts: { branch_id?: string; status?: string; supplier_id?: string } = {},
) {
  const params = new URLSearchParams({ limit: '100' });
  if (opts.branch_id) params.set('branch_id', opts.branch_id);
  if (opts.status) params.set('status', opts.status);
  if (opts.supplier_id) params.set('supplier_id', opts.supplier_id);
  return apiFetch<PurchaseOrder[]>(`/api/v1/purchases/orders?${params.toString()}`);
}

export function getPurchaseOrder(id: string) {
  return apiFetch<PurchaseOrder>(`/api/v1/purchases/orders/${id}`);
}

export function createPurchaseOrder(input: {
  branch_id: string;
  supplier_id: string;
  expected_date?: string | null;
  notes?: string | null;
  lines: NewPurchaseLine[];
}) {
  return apiFetch<PurchaseOrder>('/api/v1/purchases/orders', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function purchaseOrderAction(id: string, action: 'submit' | 'approve' | 'cancel') {
  return apiFetch<PurchaseOrder>(`/api/v1/purchases/orders/${id}/${action}`, { method: 'POST' });
}

export function receivePurchaseOrder(id: string, receipts: NewReceiptLine[]) {
  return apiFetch<PurchaseOrder>(`/api/v1/purchases/orders/${id}/receive`, {
    method: 'POST',
    body: JSON.stringify({ receipts }),
  });
}

// ---- Purchasing: the buying plan (recommendation, decision, outcome) ----

/** What a person decided about one recommended line. Null on a line still proposed. */
export interface PlanDecision {
  action: 'accept' | 'change' | 'reject';
  suggested_qty: string;
  accepted_qty: string | null;
  reason: string | null;
  decided_by_name: string | null;
  decided_at: string;
}

/**
 * Recommended against bought, and bought against sold, for one line - in the line's own packaging
 * units. `state` is `open` while the line's review window is still running; `purchased_qty` is null
 * when a bought packaging level has no recorded pack size, because a figure there would be built
 * from a factor of one.
 */
export interface PlanOutcome {
  window_start: string;
  window_end: string;
  state: 'open' | 'closed';
  recommended_qty: string | null;
  purchased_qty: string | null;
  sold_qty: string | null;
}

/**
 * One recommendation, with everything needed to judge it. `decision` is null while the line is
 * still proposed - there is no status field, because a line with no decision IS proposed.
 * `days_of_cover` and `avg_daily_demand` are null when the branch has no sales history: null means
 * unknown, never zero. `unit_cost` and `value` are null for a caller without reports.financial.
 */
export interface PlanLine {
  id: string;
  branch_id: string;
  medication_id: string;
  medication_name_ar: string | null;
  medication_name: string | null;
  packaging_id: string;
  packaging_name_ar: string | null;
  packaging_level: number | null;
  supplier_id: string | null;
  supplier_name: string | null;
  run_id: string;
  as_of: string;
  rule_name: string;
  rule_version: string;
  on_hand_qty: string | null;
  on_order_qty: string | null;
  sold_qty_window: string | null;
  demand_window_days: number;
  avg_daily_demand: string | null;
  days_of_cover: string | null;
  target_days_cover: number | null;
  reorder_point: string | null;
  min_stock_level: string | null;
  lead_time_days: number | null;
  units_per_pack: string | null;
  suggested_qty: string | null;
  unit_cost: string | null;
  value: string | null;
  reason_code: string;
  review_horizon_days: number;
  decision: PlanDecision | null;
  outcome: PlanOutcome;
}

/** Which run of the rule these lines came from, so a line is always traceable to its computation. */
export interface PlanRun {
  run_id: string;
  as_of: string;
  rule_name: string;
  rule_version: string;
}

export interface BuyingPlan {
  run: PlanRun | null;
  lines: PlanLine[];
  count: number;
}

export function getBuyingPlan(branchId: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<BuyingPlan>(`/api/v1/purchases/plan?${params.toString()}`);
}

/**
 * THE LIVE PLAN: what needs ordering today, computed now.
 *
 * `meta.population` is how many tracked products the read covered, so "12 need action" reads as
 * "12 of 840" rather than as a count of the pharmacy - and 0 of 0 (nothing is tracked, so the
 * catalogue is the problem) is a different morning from 0 of 840 (nothing needed). `meta.total` is
 * the exception count, not the length of the page it arrived on.
 */
export interface ReplenishmentRow {
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  shelf_location: string | null;
  sellable_quantity: string;
  expired_quantity: string;
  expiring_quantity: string;
  next_expiry_date: string | null;
  days_to_expiry: number | null;
  on_order_quantity: string;
  awaiting_approval_quantity: string;
  open_order_count: number;
  next_expected_date: string | null;
  reorder_point: string | null;
  min_stock_level: string | null;
  max_stock_level: string | null;
  reorder_threshold: string | null;
  position_quantity: string;
  units_to_reorder_point: string | null;
  sold_units: string;
  returned_units: string;
  demand_units: string;
  demand_days: number;
  demand_window_days: number;
  days_of_cover: string | null;
  days_of_cover_basis: string;
  reasons: string[];
  severity: number;
  /** The pack this is bought in, and where that answer came from: `catalogue` when a
   *  `default_purchase` flag said so, `assumed_largest` when the row is using the largest pack the
   *  catalogue records, `none` when there is no pack to buy in (id and factor null). */
  purchase_packaging_id: string | null;
  purchase_pack_name: string | null;
  pack_factor: string | null;
  purchase_pack_source: 'catalogue' | 'assumed_largest' | 'none';
}

export interface ReplenishmentMeta {
  page: number;
  total: number;
  per_page: number;
  population: number;
  as_of_day: string;
  window_days: number;
  expiry_days: number;
  /** Which rule produced this page and which version of it, so a saved plan can name its source. */
  rule_name: string;
  rule_version: string;
}

export async function getReplenishmentPlan(
  branchId: string,
): Promise<{ rows: ReplenishmentRow[]; meta: ReplenishmentMeta }> {
  const params = new URLSearchParams({ branch_id: branchId });
  const { data, meta } = await apiFetchWithMeta<ReplenishmentRow[]>(
    `/api/v1/purchases/replenishment?${params.toString()}`,
  );
  return { rows: data, meta: meta as unknown as ReplenishmentMeta };
}

/** One line a buyer quantified: the engine's figures, and the number the person decided. */
export interface PlanRecommendationInput {
  medication_id: string;
  packaging_id: string;
  on_hand_qty: string;
  on_order_qty: string;
  sold_qty_window: string;
  demand_window_days: number;
  suggested_qty: string;
  reason_code: string;
  reorder_point?: string | null;
  days_of_cover?: string | null;
  inputs?: Record<string, unknown>;
}

export interface PlanRecorded {
  run_id: string;
  as_of: string;
  rule_name: string;
  rule_version: string;
  lines: number;
}

/**
 * Save the plan a person decided: the engine's figures AND the buyer's number, line by line.
 *
 * Both travel because the decision trail exists to compare them later - "we recommended 40, the
 * buyer ordered 25" is unanswerable if the record keeps only one of the two.
 */
export function recordPlanRun(input: {
  branch_id: string;
  rule_name: string;
  rule_version: string;
  as_of?: string | null;
  lines: PlanRecommendationInput[];
}) {
  return apiFetch<PlanRecorded>('/api/v1/purchases/plan/runs', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

/** Accept, change or reject one line. One decision per line, ever: a second is refused. */
export function decidePlanLine(
  lineId: string,
  input: {
    action: 'accept' | 'change' | 'reject';
    accepted_qty?: string | null;
    reason?: string | null;
  },
) {
  return apiFetch<PlanDecision>(`/api/v1/purchases/plan/lines/${lineId}/decision`, {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

// ---- Returns / credit notes (P2-M7) ----

export type RefundMethod = 'cash' | 'card' | 'store_credit';

export interface ReturnableLine {
  invoice_item_id: string;
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  packaging_name_ar: string;
  unit_price: string;
  tax_rate: number;
  sold_qty: string;
  returned_qty: string;
  returnable_qty: string;
}

export interface ReturnableInvoice {
  invoice_id: string;
  invoice_number: string;
  invoice_type: string;
  status: string;
  currency_code: string;
  /** Fraction of each line price actually paid after a loyalty discount (1 = none). */
  paid_ratio?: number;
  lines: ReturnableLine[];
}

export function lookupInvoiceForReturn(branchId: string, invoiceNumber: string) {
  const params = new URLSearchParams({ branch_id: branchId, invoice_number: invoiceNumber });
  return apiFetch<ReturnableInvoice>(`/api/v1/invoices/lookup?${params.toString()}`);
}

export interface NewReturnLine {
  invoice_item_id: string;
  quantity: string;
  /**
   * The owner's rule (app chat 2026-12-15 18:11): the quantity returns to stock
   * only if the item came back sound. The screen states it per line; there is no
   * default on this type, so a caller that forgets it fails loudly.
   */
  condition: 'sound' | 'damaged';
}

export interface ReturnItemOut {
  id: string;
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  packaging_name_ar: string;
  quantity: string;
  unit_price: string;
  line_total: string;
  tax_amount: string;
  /** sound | damaged; null on a return recorded before the column existed. */
  condition: 'sound' | 'damaged' | null;
  /** restocked | damaged_not_sellable; null alongside condition. */
  stock_disposition:
    | 'restocked'
    | 'damaged_not_sellable'
    | 'held_for_inspection'
    | 'not_restocked_unbatched'
    | null;
  /** The lot the pack went back into. Null means NO BATCH EXISTED (a returned slice from
   *  an oversold line), not that nobody looked - the service says so in its own comment. */
  batch_id?: string | null;
  lot?: string | null;
  expiry?: string | null;
}

/** The replacement sale of an exchange, when what came back was an exchange. */
export interface ReturnExchange {
  id: string;
  new_invoice_id: string;
  /** The printed number: a pharmacist reads numbers, not UUIDs. */
  new_invoice_number: string | null;
  return_total: string;
  new_total: string;
  /** What the customer paid or was refunded on top of the credit. */
  difference: string;
  settlement_method: string | null;
}

export interface ReturnSummary {
  id: string;
  return_number: string;
  original_invoice_id: string;
  original_invoice_number: string;
  currency_code: string;
  subtotal: string;
  tax_amount: string;
  total: string;
  refund_method: RefundMethod;
  reason: string | null;
  customer_id: string | null;
  created_at: string;
  /**
   * Exchange or return only. An exchange keeps the sale and a return gives the money back, and
   * until this field existed the history could not tell them apart: the exchanges row was written
   * and read by nothing.
   */
  kind?: 'exchange' | 'return_only';
  exchange_credit?: string;
  exchange?: ReturnExchange | null;
}

export interface ReturnDetail extends ReturnSummary {
  items: ReturnItemOut[];
}

export function createReturn(input: {
  original_invoice_id: string;
  lines: NewReturnLine[];
  reason?: string | null;
  refund_method: RefundMethod;
  /** A manager's override when the refund leaves in a tender the sale did not take. */
  tender_override_reason?: string | null;
}) {
  return apiFetch<ReturnDetail>('/api/v1/returns', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function listReturns(branchId: string) {
  const params = new URLSearchParams({ branch_id: branchId, limit: '100' });
  return apiFetch<ReturnSummary[]>(`/api/v1/returns?${params.toString()}`);
}

/**
 * The same list, with the envelope's `meta.total` kept.
 *
 * The API has always answered `{ page, total, per_page }` beside the rows; `listReturns`
 * dropped it, so the screen could not tell a branch with three returns from a branch with
 * a hundred and thirty-seven. A truncated history that looks complete is the same defect
 * as an empty list over a failed read: the reader is told something untrue about money.
 */
/** The questions a manager asks of the history, each one a column the row already carries. */
export interface ReturnsFilters {
  date_from?: string;
  date_to?: string;
  /** Matches the credit note number, the invoice number or the customer's name. */
  search?: string;
  refund_method?: RefundMethod;
  kind?: 'exchange' | 'return_only';
}

export function listReturnsPage(
  branchId: string,
  limit = 100,
  skip = 0,
  filters: ReturnsFilters = {},
) {
  const params = new URLSearchParams({
    branch_id: branchId,
    limit: String(limit),
    skip: String(skip),
  });
  for (const [key, value] of Object.entries(filters)) {
    if (value) params.set(key, String(value));
  }
  return apiFetchWithMeta<ReturnSummary[]>(`/api/v1/returns?${params.toString()}`);
}

export function getReturn(id: string) {
  return apiFetch<ReturnDetail>(`/api/v1/returns/${id}`);
}

// ---- Exchanges (WAVE 2 / B19) — "الاستبدال" ----
//
// One movement: the returned lines become a credit note, the replacement is sold,
// and the trade-in is applied to it — only the DIFFERENCE moves money. The trade-in
// itself is never sent from here: it is the credit note the server creates.

export interface NewExchangeLine {
  quantity: string;
  barcode?: string | null;
  medication_id?: string | null;
  packaging_id?: string | null;
  prescription_item_id?: string | null;
}

/** How the difference was settled. `none` = equal value, `exchange` = the
 * trade-in covered the replacement exactly, `mixed` = more than one tender. */
export type ExchangeSettlement = 'cash' | 'card' | 'store_credit' | 'mixed' | 'none' | 'exchange';

export interface ExchangeResult {
  exchange_id: string;
  original_invoice_id: string;
  original_invoice_number: string;
  return_id: string;
  return_number: string;
  return_total: string;
  new_invoice_id: string;
  new_invoice_number: string;
  new_total: string;
  exchange_credit: string;
  difference: string;
  settlement_method: ExchangeSettlement;
  currency_code: string;
  customer_id: string | null;
  cash_session_id: string | null;
}

/**
 * POST /exchanges. A payment line with `amount: null` takes whatever is left of
 * the replacement total on the SERVER (the client's price is only a screen
 * estimate), so the cashier never types the difference by hand.
 */
export function createExchange(input: {
  branch_id: string;
  original_invoice_id: string;
  /**
   * `condition` is what the pharmacist said about the trade-in when it came back,
   * and the API has no default for it: the exchange panel asks (sound / damaged,
   * the same pair the returns screen offers), so a line without one is a screen
   * that stopped asking rather than a caller that could not tell.
   */
  return_lines: Array<{
    invoice_item_id: string;
    quantity: string;
    condition: 'sound' | 'damaged';
  }>;
  new_lines: NewExchangeLine[];
  payments: Array<{
    method: 'cash' | 'card' | 'wallet' | 'bank_transfer' | 'store_credit' | 'credit';
    amount: string | null;
  }>;
  refund_method: RefundMethod;
  reason?: string | null;
}) {
  return apiFetch<ExchangeResult>('/api/v1/exchanges', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

// ---- Parked sales (WAVE 2 / B18) — "تعليق البيع" ----
//
// A parked cart books nothing: no stock, no money, no invoice. The cart is stored
// exactly as the POS built it, so resuming is "give me that cart back".

export type ParkedSaleStatus = 'parked' | 'resumed' | 'cancelled';

/** One stored POS line. The POS keeps its own richer line shape; only
 * `quantity` is authoritative to the server, the rest rides along for resume. */
export interface ParkedSaleCartLine {
  medicationId: string;
  packagingId: string;
  quantity: string;
  name?: string;
  shelfLocation?: string | null;
  levels?: Array<{
    id: string;
    level: number;
    name_ar: string;
    selling_price: string;
    is_default_sale: boolean;
    smallest_unit_factor?: string | null;
  }>;
  unitName?: string;
  unitPrice?: string;
  requiresPrescription?: boolean;
  controlled?: boolean;
  prescriptionItemId?: string | null;
  prescriptionRemainingHint?: string | null;
}

/** Display snapshot of the attached customer, kept inside the cart so the list
 * can name them without a second lookup; `customer_id` stays the real link. */
export interface ParkedSaleCustomer {
  id: string;
  name: string;
  phone: string | null;
}

export interface ParkedSaleCart {
  lines: ParkedSaleCartLine[];
  customer?: ParkedSaleCustomer | null;
}

export interface ParkedSale {
  id: string;
  branch_id: string;
  status: ParkedSaleStatus;
  label: string | null;
  customer_id: string | null;
  cart: ParkedSaleCart;
  line_count: number;
  expected_total: string | null;
  currency_code: string | null;
  parked_at: string;
  resumed_at: string | null;
  cancelled_at: string | null;
  resumed_invoice_id: string | null;
  /** Who claimed the cart at resume time (the cashier whose till holds it). */
  resumed_by: string | null;
  /** The names behind those two ids, resolved by the server: the till cannot read the users table. */
  resumed_by_name?: string | null;
  created_by: string | null;
  created_by_name?: string | null;
  /** What the cart would ring up at TODAY, beside the total it was parked at. */
  current_total?: string | null;
  /** Today's unit price per line, by packaging id, so a resume restores the price it will charge. */
  current_lines?: Array<{ packaging_id: string; unit_price: string }> | null;
}

export function listParkedSales(branchId: string, status: ParkedSaleStatus | 'all' = 'parked') {
  const params = new URLSearchParams({ branch_id: branchId, status, limit: '100' });
  return apiFetch<ParkedSale[]>(`/api/v1/pos/parked?${params.toString()}`);
}

export function parkSale(input: {
  branch_id: string;
  cart: ParkedSaleCart;
  label?: string | null;
  customer_id?: string | null;
  expected_total?: string | null;
  currency_code?: string | null;
}) {
  // F-12: the server refuses a write it cannot recognise as a replay (E-IDM-001), and a
  // park without a key failed with a 400 while the modal closed as if it had worked, so the
  // cart stayed and the panel said there was nothing parked. The key is not passed here:
  // apiFetch mints one for every mutating request and its scope is the route, so a park can
  // never share or clear a sale's key. The body carries no idempotency_key either - the
  // server takes the body field over the header, so a second way to say it would drift.
  return apiFetch<ParkedSale>('/api/v1/pos/parked', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

/** Mark a parked cart resumed. Passing the invoice it became closes the loop
 * (E-PRK-001 once it is no longer parked). */
export function resumeParkedSale(parkedId: string, branchId: string, invoiceId?: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<ParkedSale>(`/api/v1/pos/parked/${parkedId}/resume?${params.toString()}`, {
    method: 'POST',
    body: JSON.stringify({ invoice_id: invoiceId ?? null }),
  });
}

/** Put a cart this cashier resumed but did not sell back in the queue
 * (E-PRK-001 / 403 when it is not theirs). */
export function requeueParkedSale(parkedId: string, branchId: string, reason?: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<ParkedSale>(`/api/v1/pos/parked/${parkedId}/requeue?${params.toString()}`, {
    method: 'POST',
    body: JSON.stringify({ reason: reason?.trim() || null }),
  });
}

export function cancelParkedSale(parkedId: string, branchId: string, reason?: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<ParkedSale>(`/api/v1/pos/parked/${parkedId}/cancel?${params.toString()}`, {
    method: 'POST',
    body: JSON.stringify({ reason: reason?.trim() || null }),
  });
}

// ---- Prescriptions + controlled-substance register (P2-M8) ----

export type PrescriptionStatus =
  | 'pending'
  | 'partially_fulfilled'
  | 'fulfilled'
  | 'expired'
  | 'cancelled';

export interface PrescriptionSummary {
  id: string;
  /** The number printed on the paper (RX-YYYYMMDD-NNNN), unique inside the branch. The identifier
   *  a person quotes to a doctor and the one a cashier types at the till. */
  reference: string;
  customer_id: string | null;
  /** The patient's name, joined on the server; null for a walk-in. */
  customer_name: string | null;
  /** Lines with a quantity still to dispense. Zero means finished, whatever the status reads. */
  remaining_lines: number;
  doctor_name: string;
  prescription_date: string;
  /** The last day this may be dispensed. `status` is derived from it on the server. */
  valid_until: string;
  status: PrescriptionStatus;
  created_at: string;
}

export interface PrescriptionItemOut {
  id: string;
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  packaging_id: string;
  packaging_name_ar: string;
  /** The name of the smallest unit the product splits into (tablet, capsule). `prescribed_qty` is
   *  counted in the packaging; `dispensed` and `remaining` are counted in this. */
  smallest_unit_name: string | null;
  prescribed_qty: string;
  prescribed_qty_smallest: string;
  dispensed_qty_smallest: string;
  remaining_qty_smallest: string;
}

export interface PrescriptionDetail {
  id: string;
  /** The number printed on the paper. The sheet prints this instead of a UUID fragment. */
  reference: string;
  branch_id: string;
  customer_id: string | null;
  doctor_name: string;
  doctor_license_no: string | null;
  prescription_date: string;
  /** The last day this may be dispensed; expiry is derived from it against the pharmacy's day. */
  valid_until: string;
  notes: string | null;
  status: PrescriptionStatus;
  created_at: string;
  items: PrescriptionItemOut[];
}

/** What the till gets back for a reference: the patient to confirm, and the ONE line for the
 *  medication being sold. Not the prescription - see the API's PrescriptionLookupOut. */
export interface PrescriptionLookup {
  reference: string;
  prescription_id: string;
  customer_name: string | null;
  remaining_lines: number;
  item_id: string;
  remaining_qty_smallest: string;
}

export interface NewPrescriptionItemInput {
  medication_id: string;
  packaging_id: string;
  quantity: string;
}

export async function listPrescriptionsPage(
  branchId: string,
  opts: { customerId?: string; status?: PrescriptionStatus } = {},
): Promise<{ rows: PrescriptionSummary[]; total: number }> {
  const params = new URLSearchParams({ branch_id: branchId, limit: '100' });
  if (opts.customerId) params.set('customer_id', opts.customerId);
  if (opts.status) params.set('status', opts.status);
  // `meta.total` is how many match, not how many were drawn. The client used to drop it, so a
  // register of 340 prescriptions drew 100 rows and said nothing about the other 240.
  const { data, meta } = await apiFetchWithMeta<PrescriptionSummary[]>(
    `/api/v1/prescriptions?${params.toString()}`,
  );
  return { rows: data, total: meta.total ?? data.length };
}

export async function listPrescriptions(
  branchId: string,
  opts: { customerId?: string; status?: PrescriptionStatus } = {},
): Promise<PrescriptionSummary[]> {
  return (await listPrescriptionsPage(branchId, opts)).rows;
}

export function getPrescription(id: string) {
  return apiFetch<PrescriptionDetail>(`/api/v1/prescriptions/${id}`);
}

/**
 * RESOLVE A PRESCRIPTION FROM THE NUMBER ON THE PAPER, for the medication being sold.
 *
 * The cashier's only way in: `prescriptions.view` is a pharmacist's grant, and the till used to
 * list prescriptions through it, so a cashier was refused the picker and Pay stayed disabled on a
 * line they could not link. The medication is required by the server, which is what keeps this
 * from being a browse of prescription records.
 */
export function lookupPrescription(branchId: string, reference: string, medicationId: string) {
  const params = new URLSearchParams({
    branch_id: branchId,
    reference,
    medication_id: medicationId,
  });
  return apiFetch<PrescriptionLookup>(`/api/v1/prescriptions/lookup?${params.toString()}`);
}

export function createPrescription(input: {
  branch_id: string;
  customer_id?: string | null;
  doctor_name: string;
  doctor_license_no?: string | null;
  prescription_date: string;
  notes?: string | null;
  items: NewPrescriptionItemInput[];
}) {
  return apiFetch<PrescriptionDetail>('/api/v1/prescriptions', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function updatePrescription(
  id: string,
  patch: {
    doctor_name?: string;
    doctor_license_no?: string | null;
    notes?: string | null;
    status?: PrescriptionStatus;
  },
) {
  return apiFetch<PrescriptionDetail>(`/api/v1/prescriptions/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  });
}

export interface ControlledLogRow {
  id: string;
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  batch_id: string;
  batch_number: string;
  invoice_id: string;
  invoice_number: string;
  prescription_id: string | null;
  quantity_dispensed: string;
  dispensed_by: string;
  dispensed_by_name: string;
  /** The smallest unit the quantity is counted in. A register row that says «10» without it is a
   *  number a reader has to guess the unit of. */
  unit_name: string | null;
  /** From the linked prescription; all three are null when the dispense had none. */
  customer_name: string | null;
  prescription_doctor_name: string | null;
  prescription_date: string | null;
  created_at: string;
}

export async function listControlledSubstanceLogPage(
  branchId: string,
  opts: { medicationId?: string; unlinkedOnly?: boolean; dateFrom?: string; dateTo?: string } = {},
): Promise<{ rows: ControlledLogRow[]; total: number }> {
  const params = new URLSearchParams({ branch_id: branchId, limit: '100' });
  if (opts.medicationId) params.set('medication_id', opts.medicationId);
  // THE COMPLIANCE QUESTION, askable: what went out with no prescription, and in which window.
  if (opts.unlinkedOnly) params.set('unlinked', '1');
  if (opts.dateFrom) params.set('date_from', opts.dateFrom);
  if (opts.dateTo) params.set('date_to', opts.dateTo);
  // `meta.total` is the population the question selected, not the page drawn from it.
  const { data, meta } = await apiFetchWithMeta<ControlledLogRow[]>(
    `/api/v1/controlled-substances/log?${params.toString()}`,
  );
  return { rows: data, total: meta.total ?? data.length };
}

export async function listControlledSubstanceLog(
  branchId: string,
  opts: { medicationId?: string; unlinkedOnly?: boolean; dateFrom?: string; dateTo?: string } = {},
): Promise<ControlledLogRow[]> {
  return (await listControlledSubstanceLogPage(branchId, opts)).rows;
}

// ---- Expenses + categories (P2-M9) ----

export type ExpensePaymentMethod = 'cash' | 'card' | 'bank_transfer';

export interface ExpenseCategory {
  id: string;
  name_ar: string;
  name_en: string | null;
  is_active: boolean;
}

export interface ExpenseRow {
  id: string;
  branch_id: string;
  expense_category_id: string;
  category_name_ar: string;
  category_name_en: string | null;
  amount: string;
  currency_code: string;
  expense_date: string;
  description: string | null;
  payment_method: ExpensePaymentMethod;
  created_at: string;
  // THE LEDGER'S OWN FIELDS. dff919e2 made an expense a ledger row: a correction reverses the
  // original rather than editing it, so a row says whether it is reversed, why, and which row it
  // reverses. The contract exported them and this type did not carry them, so the fixture could not
  // either - which is what the design-gates `test` step caught on 972f1907.
  is_reversed: boolean;
  reversal_reason: string | null;
  reverses_expense_id: string | null;
}

export function listExpenseCategories(opts: { activeOnly?: boolean } = {}) {
  const params = new URLSearchParams();
  if (opts.activeOnly) params.set('active_only', 'true');
  return apiFetch<ExpenseCategory[]>(`/api/v1/finance/expense-categories?${params.toString()}`);
}

export function createExpenseCategory(input: { name_ar: string; name_en?: string | null }) {
  return apiFetch<ExpenseCategory>('/api/v1/finance/expense-categories', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function updateExpenseCategory(
  id: string,
  patch: { name_ar?: string; name_en?: string | null; is_active?: boolean },
) {
  return apiFetch<ExpenseCategory>(`/api/v1/finance/expense-categories/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  });
}

export function listExpenses(
  branchId: string,
  opts: { categoryId?: string; dateFrom?: string; dateTo?: string } = {},
) {
  const params = new URLSearchParams({ branch_id: branchId, limit: '100' });
  if (opts.categoryId) params.set('category_id', opts.categoryId);
  if (opts.dateFrom) params.set('date_from', opts.dateFrom);
  if (opts.dateTo) params.set('date_to', opts.dateTo);
  return apiFetch<ExpenseRow[]>(`/api/v1/finance/expenses?${params.toString()}`);
}

// ---- The period screen (plan ٥.٣) ----
// A month is a document: it holds a total, and somebody signs it. The reading exists so the
// close button shows a figure rather than asking for a click in the dark; `expected_total` is
// that figure sent back, so a month that moved between reading and pressing is refused.

export interface PeriodMonth {
  period_id: string | null;
  period_start: string;
  period_end: string;
  status: 'open' | 'closed';
  closed_at: string | null;
  closed_by: string | null;
  expenses_total: string;
  expenses_count: number;
  open_drawers: number;
}

export interface PeriodList {
  today: string;
  /** Months that hold money and were never signed. The screen leads with these. */
  unclosed: PeriodMonth[];
  periods: PeriodMonth[];
}

export interface PeriodReading {
  period_start: string;
  period_end: string;
  status: 'open' | 'closed';
  expenses_total: string;
  expenses_count: number;
  open_drawers: { session_id: string; business_day: string }[];
}

export function listPeriods(branchId: string, months = 12) {
  const params = new URLSearchParams({ branch_id: branchId, months: String(months) });
  return apiFetch<PeriodList>(`/api/v1/finance/periods?${params.toString()}`);
}

export function readPeriod(branchId: string, year: number, month: number) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<PeriodReading>(
    `/api/v1/finance/periods/${year}/${month}/reading?${params.toString()}`,
  );
}

export function closePeriod(input: {
  branch_id: string;
  year: number;
  month: number;
  expected_total: string;
}) {
  return apiFetch<PeriodMonth>('/api/v1/finance/periods/close', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function reopenPeriod(periodId: string, reason: string) {
  return apiFetch<PeriodMonth>(`/api/v1/finance/periods/${periodId}/reopen`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

export function getExpense(id: string) {
  return apiFetch<ExpenseRow>(`/api/v1/finance/expenses/${id}`);
}

export function createExpense(input: {
  branch_id: string;
  expense_category_id: string;
  amount: string;
  expense_date: string;
  description?: string | null;
  payment_method: ExpensePaymentMethod;
}) {
  return apiFetch<ExpenseRow>('/api/v1/finance/expenses', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function updateExpense(
  id: string,
  patch: {
    expense_category_id?: string;
    amount?: string;
    expense_date?: string;
    description?: string | null;
    payment_method?: ExpensePaymentMethod;
  },
) {
  return apiFetch<ExpenseRow>(`/api/v1/finance/expenses/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  });
}

export function deleteExpense(id: string) {
  // A DELETE reverses the expense: the row stays in the ledger and the reversal takes it
  // out of every total. The response says so instead of claiming the row is gone.
  return apiFetch<{ reversed: boolean; reversal_id: string }>(`/api/v1/finance/expenses/${id}`, {
    method: 'DELETE',
  });
}

// ---- Compliance: ETA e-receipts + EDA track & trace (P2-M10 / P2-M11) ----

export interface EReceiptRow {
  id: string;
  invoice_id: string;
  invoice_number: string | null;
  /** A rejected receipt is corrected by fixing it, not reissuing; a credit note is the other kind. */
  document_type: 'receipt' | 'credit_note';
  status: string;
  eta_uuid: string | null;
  qr_data: string | null;
  submission_attempts: number;
  /** The English rendering of `last_error_code`, kept for diagnostics and for rows written before
   *  2026-12-27, which have no code. The screen renders its own sentence from the code. */
  last_error: string | null;
  /** Why the row needs a human, as a code from services/compliance/ereceipt_reasons.py. Null on a
   *  row written before that column existed, which carries prose in `last_error`. */
  last_error_code: string | null;
  /** The facts the code's sentence interpolates: `detail` for our own technical text,
   *  `authority_message`/`reasons` for the authority's own words, which the screen quotes. */
  last_error_params: Record<string, unknown> | null;
  submitted_at: string | null;
  validated_at: string | null;
  /** Set when a credential fault is backing the row off (up to an hour): the queue will
   *  not try again before this instant, so "failed" alone would understate the wait. */
  next_attempt_at: string | null;
  /** `{"reasons": [...]}` when the authority marked the receipt Invalid, null otherwise. */
  invalid_reasons: { reasons?: string[] } | null;
  created_at: string;
}

export interface DrainResult {
  processed: number;
  accepted: number;
  failed: number;
  skipped_fail_closed: number;
}

export interface TtEventRow {
  id: string;
  event_type: string;
  gtin: string;
  serial_number: string;
  invoice_id: string | null;
  status: string;
  report_attempts: number;
  last_error: string | null;
  reported_at: string | null;
  created_at: string;
}

/** The queue, newest first, with the envelope's total kept.
 *
 * The total is what makes the "not accepted" filter honest: the API caps the
 * page, so counting the rows on screen would report zero for a branch whose
 * unaccepted receipts are older than the page it just loaded.
 *
 * `status` takes a stored queue status, or `not_accepted` for everything the
 * authority has not accepted yet (services/compliance/ereceipt_service.py
 * answers that as `status != validated`, not as a list of bad states). */
export function listEreceipts(
  branchId: string,
  opts: { status?: string; documentType?: 'receipt' | 'credit_note' } = {},
) {
  const params = new URLSearchParams({ branch_id: branchId, limit: '100' });
  if (opts.status) params.set('status', opts.status);
  if (opts.documentType) params.set('document_type', opts.documentType);
  return apiFetchWithMeta<EReceiptRow[]>(`/api/v1/compliance/ereceipts?${params.toString()}`);
}

export function drainEreceipts(branchId: string) {
  return apiFetch<DrainResult>('/api/v1/compliance/ereceipts/drain', {
    method: 'POST',
    body: JSON.stringify({ branch_id: branchId }),
  });
}

export function listTtEvents(branchId: string, opts: { status?: string } = {}) {
  const params = new URLSearchParams({ branch_id: branchId, limit: '100' });
  if (opts.status) params.set('status', opts.status);
  return apiFetch<TtEventRow[]>(`/api/v1/compliance/tt-events?${params.toString()}`);
}

export interface DispenseLogRow {
  id: string;
  invoice_id: string;
  invoice_number: string | null;
  medication_id: string;
  batch_id: string | null;
  quantity_dispensed: number;
  quantity_scanned: number;
  requires_serial: boolean;
  status: string;
  reason: string | null;
  quantity_returned: number;
  reversal_status: string;
  reversal_reason: string | null;
  dispensed_at: string;
}

/** The dispense log: what went out, and how much of it carried a scanned pack.
 *
 * `status` narrows to one verdict. The "needs a human" view asks for the three
 * pending verdicts rather than everything, so a pharmacy is not asked to read a
 * day of clean rows to find the two that are not. */
export function listDispenseLog(
  branchId: string,
  opts: { status?: string; date?: string; needsHuman?: boolean } = {},
) {
  const params = new URLSearchParams({ branch_id: branchId, limit: '100' });
  if (opts.status) params.set('status', opts.status);
  if (opts.date) params.set('date', opts.date);
  if (opts.needsHuman) params.set('needs_human', 'true');
  return apiFetch<DispenseLogRow[]>(`/api/v1/compliance/dispense-log?${params.toString()}`);
}

export function drainTtEvents(branchId: string) {
  return apiFetch<{
    processed: number;
    reported: number;
    failed: number;
    skipped_fail_closed: number;
  }>('/api/v1/compliance/tt-events/drain', {
    method: 'POST',
    body: JSON.stringify({ branch_id: branchId }),
  });
}

// ---- Reports: sales (P3-M1) ----

export type ReportGranularity = 'day' | 'week' | 'month' | 'year';
export type SalesTaxRateStatus = 'configured' | 'exempt' | 'unread' | 'not_applicable';

export interface SalesSummary {
  gross_sales: string;
  subtotal: string;
  discount_total: string;
  tax_total: string;
  // Older appliances omit this field. Absence is not evidence that a zero is exempt.
  tax_rate_status?: SalesTaxRateStatus;
  refunds_total: string;
  /**
   * The parts of `refunds_total` that did not leave the drawer, named separately: `debt_relief` is
   * a return of a sale on account (the debt is cancelled), `exchange_applied` is a note applied to a
   * replacement sale (the money stays and the goods move). They were summed into one field whose
   * label was true of only one of them.
   */
  refunds_debt_relief?: string;
  refunds_exchange_applied?: string;
  net_sales: string;
  invoice_count: number;
  refund_count: number;
  avg_invoice: string;
}

export interface PaymentBreakdownRow {
  method: string;
  count: number;
  total: string;
}

export interface SalesTrendPoint {
  bucket: string;
  count: number;
  total: string;
}

export interface TopItemRow {
  medication_id: string;
  name_ar: string | null;
  name: string;
  revenue: string;
  qty_smallest: string;
}

export interface SalesReport {
  date_from: string;
  date_to: string;
  granularity: ReportGranularity;
  summary: SalesSummary;
  by_payment_method: PaymentBreakdownRow[];
  by_refund_method: PaymentBreakdownRow[];
  trend: SalesTrendPoint[];
  top_items: TopItemRow[];
}

export function getSalesReport(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
  granularity?: ReportGranularity;
  topLimit?: number;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
    granularity: opts.granularity ?? 'day',
  });
  if (opts.topLimit) params.set('top_limit', String(opts.topLimit));
  return apiFetch<SalesReport>(`/api/v1/reports/sales?${params.toString()}`);
}

export function salesReportExportUrl(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
  granularity?: ReportGranularity;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
    granularity: opts.granularity ?? 'day',
  });
  return `/api/v1/reports/sales/export?${params.toString()}`;
}

// ---- Reports: inventory (P3-M2) ----

export type StockLevelStatus = 'ok' | 'low_stock' | 'out_of_stock';

export interface StockLevelRow {
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  cached_quantity: string;
  min_stock_level: string | null;
  reorder_point: string | null;
  shelf_location: string | null;
  low_stock: boolean;
  status: StockLevelStatus;
}

export interface StockLevelReport {
  branch_id: string;
  items: StockLevelRow[];
  pagination: { skip: number; limit: number; total: number };
  summary: { total_skus: number; low_stock_count: number; out_of_stock_count: number };
}

export function getStockLevelReport(opts: {
  branchId: string;
  lowStockOnly?: boolean;
  skip?: number;
  limit?: number;
}) {
  const params = new URLSearchParams({ branch_id: opts.branchId });
  if (opts.lowStockOnly) params.set('low_stock_only', 'true');
  if (opts.skip) params.set('skip', String(opts.skip));
  if (opts.limit) params.set('limit', String(opts.limit));
  return apiFetch<StockLevelReport>(`/api/v1/reports/inventory/stock-level?${params.toString()}`);
}

/** The stored count per medication, negatives included. `/pos/stock` clamps at zero
 *  because a counter cannot sell from an empty shelf; this is what the record says,
 *  and the POS shows it only when it is negative (20261218000100). */
export function getPosLedger(branchId: string, medicationIds: string[]) {
  const params = new URLSearchParams({ branch_id: branchId });
  for (const id of medicationIds) params.append('medication_ids', id);
  // THE LEDGER IS A LIST OF ROWS, not a map: the POS indexes it by medication_id at the render.
  return apiFetch<PosStockLedgerRow[]>(`/api/v1/pos/stock-ledger?${params.toString()}`);
}

export function stockLevelExportUrl(opts: { branchId: string; lowStockOnly?: boolean }) {
  const params = new URLSearchParams({ branch_id: opts.branchId });
  if (opts.lowStockOnly) params.set('low_stock_only', 'true');
  return `/api/v1/reports/inventory/stock-level/export?${params.toString()}`;
}

/** One oversold sale line: what left the shelf, what the shelf could not cover, what has come
 *  back, and what is still outstanding. There is no count-before column by decision - the stock
 *  row goes to zero and never negative, so the shortfall is the number that asks for a count
 *  and the correction is physical. The money fields are absent for a caller without the
 *  financial permission, which is why they are optional rather than zero. */
export interface OversellLine {
  variance_id: string;
  acknowledged_at: string;
  invoice_id: string;
  invoice_number: string;
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  quantity_sold: string;
  quantity_allocated: string;
  shortfall: string;
  shortfall_returned: string;
  outstanding: string;
  unit_cost_source: 'branch_last_batch' | 'other_branch_last_batch' | 'none';
  acknowledged_by: string | null;
  unit_cost?: string | null;
  shortfall_value?: string | null;
  outstanding_value?: string | null;
}

export interface OversellLines {
  branch_id: string;
  date_from: string;
  date_to: string;
  q: string | null;
  skip: number;
  limit: number;
  line_count: number;
  shortfall_quantity: string;
  returned_quantity: string;
  outstanding_quantity: string;
  value?: string | null;
  outstanding_value?: string | null;
  /** Units the money total cannot price, counted over the SAME set the total covers - not over the
   *  page. A page-scoped count under a set-wide total is a qualification about a different
   *  population, which is how page two came to print a total with no caveat at all. */
  uncosted_units?: string | null;
  items: OversellLine[];
}

/** The oversold lines for a period. The totals come back from the same filter as the rows, so
 *  the summary above the table always describes the table under it. */
export function getOversellVariances(opts: {
  branchId: string;
  dateFrom?: string;
  dateTo?: string;
  q?: string;
  skip?: number;
  limit?: number;
}) {
  const params = new URLSearchParams({ branch_id: opts.branchId });
  if (opts.dateFrom) params.set('date_from', opts.dateFrom);
  if (opts.dateTo) params.set('date_to', opts.dateTo);
  if (opts.q) params.set('q', opts.q);
  if (opts.skip) params.set('skip', String(opts.skip));
  if (opts.limit) params.set('limit', String(opts.limit));
  return apiFetch<OversellLines>(`/api/v1/reports/inventory/oversell/lines?${params.toString()}`);
}

export interface ValuationRow {
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  quantity: string;
  value: string;
}

export interface InventoryValuationReport {
  branch_id: string;
  items: ValuationRow[];
  pagination: { skip: number; limit: number; total: number };
  totals: { sellable_value: string; locked_value: string };
}

export function getInventoryValuationReport(opts: {
  branchId: string;
  skip?: number;
  limit?: number;
}) {
  const params = new URLSearchParams({ branch_id: opts.branchId });
  if (opts.skip) params.set('skip', String(opts.skip));
  if (opts.limit) params.set('limit', String(opts.limit));
  return apiFetch<InventoryValuationReport>(
    `/api/v1/reports/inventory/valuation?${params.toString()}`,
  );
}

export type MovementType =
  | 'purchase_in'
  | 'sale_out'
  // A cancelled sale is its own bucket: the invoice was voided, so the stock came back, and
  // reporting it as a sale would count revenue that was never taken.
  | 'sale_cancelled'
  | 'return_in'
  | 'return_out'
  | 'adjustment'
  | 'quarantine'
  | 'expiry_writeoff'
  | 'transfer_in'
  | 'transfer_out'
  // Stock that arrived as a beginning rather than a purchase: the catalogue import and the legacy
  // cutover. Its own bucket, because the purchase figure is the number an owner checks his buying
  // against and an opening balance is not buying.
  | 'opening_in';

export interface MovementTypeRow {
  count: number;
  net_quantity: string;
}

export interface MoverRow {
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  qty_sold: string;
}

export interface SlowMoverRow extends MoverRow {
  cached_quantity: string;
}

export interface MovementReport {
  date_from: string;
  date_to: string;
  total_movements: number;
  by_type: Record<MovementType, MovementTypeRow>;
  fast_movers: MoverRow[];
  slow_movers: SlowMoverRow[];
}

export function getMovementReport(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
  moverLimit?: number;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
  });
  if (opts.moverLimit) params.set('mover_limit', String(opts.moverLimit));
  return apiFetch<MovementReport>(`/api/v1/reports/inventory/movement?${params.toString()}`);
}

// ---- Reports: expiry & waste (P3-M3) ----
// Reuses ExpiryBucketKey/AlertSeverity/ExpiryAlertBatch/ExpiryBucket from the
// P2-M4 block above verbatim — expiry_waste_report's `buckets` field IS
// expiry_alerts()'s own `buckets` output, unmodified, so the shapes are
// identical by construction, not just coincidentally similar.

export interface WasteSweptSummary {
  count: number;
  quantity: string;
  value: string;
}

export interface ExpiryTrendWeek {
  week: number;
  count: number;
  quantity: string;
  value: string;
}

export interface ExpiryWasteReport {
  date_from: string;
  date_to: string;
  as_of: string;
  buckets: Record<ExpiryBucketKey, ExpiryBucket>;
  expired_value: string;
  locked_value: string;
  waste_swept: WasteSweptSummary;
  trend: ExpiryTrendWeek[];
}

export function getExpiryWasteReport(opts: { branchId: string; dateFrom: string; dateTo: string }) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
  });
  return apiFetch<ExpiryWasteReport>(`/api/v1/reports/inventory/expiry-waste?${params.toString()}`);
}

// ---- Reports: profit & loss (P3-M4) ----
// COGS comes from the unit cost frozen on each sale line, invoice_items.unit_cost
// (decision D3); revenue is invoices.subtotal (net of VAT) minus credit notes;
// margin_percent is null whenever revenue is 0 (empty range / fully refunded).

export interface ProfitLossSummary {
  gross_sales_subtotal: string;
  refunds_subtotal: string;
  net_revenue: string;
  cogs_sold: string;
  cogs_returned: string;
  net_cogs: string;
  gross_profit: string;
  gross_margin_percent: number | null;
  expenses_total: string;
  /** What left the shelf without selling (5.12), at the batch's cost. Always present. */
  stock_loss: string;
  /** No zero line: absent when no session in the range had a drawer difference. */
  cash_differences?: string;
  /** How many sessions were counted with a difference; always present. */
  cash_difference_sessions: number;
  operating_profit: string;
  invoice_count: number;
  refund_count: number;
}

export interface ProfitCategoryRow {
  category_id: string | null;
  name_ar: string | null;
  name_en: string | null;
  revenue: string;
  cogs: string;
  profit: string;
  margin_percent: number | null;
}

export interface ProfitItemRow {
  medication_id: string;
  name: string | null;
  name_ar: string | null;
  qty_smallest: string;
  revenue: string;
  cogs: string;
  profit: string;
  margin_percent: number | null;
}

export interface ExpenseCategoryRow {
  expense_category_id: string;
  name_ar: string;
  name_en: string | null;
  total: string;
}

export interface ProfitTrendPoint {
  bucket: string;
  revenue: string;
  cogs: string;
  gross_profit: string;
  expenses: string;
}

export interface ProfitLossReport {
  date_from: string;
  date_to: string;
  granularity: ReportGranularity;
  summary: ProfitLossSummary;
  by_expense_category: ExpenseCategoryRow[];
  by_category: ProfitCategoryRow[];
  top_items: ProfitItemRow[];
  trend: ProfitTrendPoint[];
}

export function getProfitLossReport(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
  granularity?: ReportGranularity;
  topLimit?: number;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
    granularity: opts.granularity ?? 'day',
  });
  if (opts.topLimit) params.set('top_limit', String(opts.topLimit));
  return apiFetch<ProfitLossReport>(`/api/v1/reports/profit-loss?${params.toString()}`);
}

export function profitLossExportUrl(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
  granularity?: ReportGranularity;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
    granularity: opts.granularity ?? 'day',
  });
  return `/api/v1/reports/profit-loss/export?${params.toString()}`;
}

// ---- Reports: suppliers & customers (P3-M5) ----
// Supplier delivery rates (fill / full-supply / lead time) cover ONLY orders
// whose delivery has begun or finished — undelivered orders never drag them
// down, so the percent fields are null when no order was delivered yet.
// Customer RFM is reported raw: recency_days / last_purchase are null for a
// customer whose only in-range event is a refund (bought before the range).

export interface SupplierPerformanceRow {
  supplier_id: string;
  name: string;
  po_count: number;
  ordered_value: string;
  received_value: string;
  fill_rate_percent: number | null;
  full_supply_rate_percent: number | null;
  avg_lead_time_days: string | null;
}

export interface SupplierPerformanceReport {
  date_from: string;
  date_to: string;
  summary: {
    supplier_count: number;
    po_count: number;
    total_ordered_value: string;
    total_received_value: string;
    fill_rate_percent: number | null;
    full_supply_rate_percent: number | null;
    avg_lead_time_days: string | null;
    received_po_count: number;
  };
  suppliers: SupplierPerformanceRow[];
}

export function getSupplierPerformanceReport(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
  });
  return apiFetch<SupplierPerformanceReport>(
    `/api/v1/reports/suppliers/performance?${params.toString()}`,
  );
}

export function supplierPerformanceExportUrl(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
  });
  return `/api/v1/reports/suppliers/performance/export?${params.toString()}`;
}

export interface CustomerAnalyticsRow {
  customer_id: string;
  name: string | null;
  phone: string | null;
  invoice_count: number;
  refund_count: number;
  gross_spend: string;
  refunds_total: string;
  net_spend: string;
  last_purchase: string | null;
  recency_days: number | null;
  loyalty_points: number;
}

export interface CustomerAnalyticsReport {
  date_from: string;
  date_to: string;
  summary: {
    customer_count: number;
    invoice_count: number;
    refund_count: number;
    gross_spend: string;
    refunds_total: string;
    net_spend: string;
    avg_spend_per_customer: string | null;
  };
  customers: CustomerAnalyticsRow[];
}

export function getCustomerAnalyticsReport(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
  topLimit?: number;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
  });
  if (opts.topLimit) params.set('top_limit', String(opts.topLimit));
  return apiFetch<CustomerAnalyticsReport>(
    `/api/v1/reports/customers/analytics?${params.toString()}`,
  );
}

export function customerAnalyticsExportUrl(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
  });
  return `/api/v1/reports/customers/analytics/export?${params.toString()}`;
}

// ---- Alerts (P3-M6) ----
// alerts = STATE (what is wrong); notifications (P3-M7) = delivery. message_key
// + params are rendered client-side: t(`alerts.msg.<rule_key>`) with {token}
// interpolation over params (the API never ships localized strings).

// AlertSeverity is reused verbatim from the P2-M4 block above (same
// warning|danger|critical vocabulary — caught by tsc, not by me: defining it
// again was a duplicate identifier).
export type AlertStatus = 'active' | 'acknowledged' | 'resolved';

export interface AlertRow {
  id: string;
  rule_key: string;
  severity: AlertSeverity;
  entity_type: string | null;
  entity_id: string | null;
  message_key: string;
  params: Record<string, string | null>;
  status: AlertStatus;
  first_seen: string;
  last_seen: string;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
}

export interface AlertsList {
  branch_id: string;
  alerts: AlertRow[];
  pagination: { skip: number; limit: number; total: number };
}

export function listAlerts(opts: {
  branchId: string;
  status?: 'active' | 'acknowledged' | 'resolved' | 'all';
  skip?: number;
  limit?: number;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    status: opts.status ?? 'active',
  });
  if (opts.skip) params.set('skip', String(opts.skip));
  if (opts.limit) params.set('limit', String(opts.limit));
  return apiFetch<AlertsList>(`/api/v1/alerts?${params.toString()}`);
}

export interface AlertsSummary {
  /** null = the response is a rollup across ALL branches (dashboard banner). */
  branch_id: string | null;
  warning: number;
  danger: number;
  critical: number;
  total: number;
}

export function getAlertsSummary(opts: { branchId?: string }) {
  const params = new URLSearchParams();
  if (opts.branchId) params.set('branch_id', opts.branchId);
  const qs = params.toString();
  return apiFetch<AlertsSummary>(`/api/v1/alerts/summary${qs ? `?${qs}` : ''}`);
}

export function evaluateAlerts(opts: { branchId?: string }) {
  const params = new URLSearchParams();
  if (opts.branchId) params.set('branch_id', opts.branchId);
  const qs = params.toString();
  return apiFetch<{ branches?: number; created?: number; refreshed?: number }>(
    `/api/v1/alerts/evaluate${qs ? `?${qs}` : ''}`,
    { method: 'POST' },
  );
}

export function acknowledgeAlert(alertId: string) {
  return apiFetch<{ id: string; status: string }>(`/api/v1/alerts/${alertId}/acknowledge`, {
    method: 'POST',
  });
}

export function resolveAlert(alertId: string) {
  return apiFetch<{ id: string; status: string }>(`/api/v1/alerts/${alertId}/resolve`, {
    method: 'POST',
  });
}

// ---- Notifications (P3-M7) ----
// DELIVERY side of the alerting story (alerts = STATE). title_key/body_key +
// params render client-side via t() + {token} interpolation. channel email
// rows queue behind a provider gateway (sent_at NULL = pending provider).
// user_id NULL = branch broadcast (no user-branch membership in the schema).

export type NotificationChannel = 'in_app' | 'desktop' | 'email';
export type NotificationPriority = 'low' | 'medium' | 'high' | 'critical';

export interface NotificationRow {
  id: string;
  channel: NotificationChannel;
  priority: NotificationPriority;
  title_key: string;
  body_key: string;
  params: Record<string, string | null>;
  read_at: string | null;
  sent_at: string | null;
  related_alert_id: string | null;
  created_at: string;
}

export interface NotificationsList {
  branch_id: string;
  notifications: NotificationRow[];
  pagination: { skip: number; limit: number; total: number };
}

export function listNotifications(opts: {
  branchId: string;
  unreadOnly?: boolean;
  channel?: NotificationChannel;
  skip?: number;
  limit?: number;
}) {
  const params = new URLSearchParams({ branch_id: opts.branchId });
  if (opts.unreadOnly) params.set('unread_only', 'true');
  if (opts.channel) params.set('channel', opts.channel);
  if (opts.skip) params.set('skip', String(opts.skip));
  if (opts.limit) params.set('limit', String(opts.limit));
  return apiFetch<NotificationsList>(`/api/v1/notifications?${params.toString()}`);
}

export function getUnreadCount(opts: { branchId?: string } = {}) {
  // branchId omitted → the endpoint rolls up unread across ALL branches.
  const params = new URLSearchParams();
  if (opts.branchId) params.set('branch_id', opts.branchId);
  const qs = params.toString();
  return apiFetch<{ branch_id: string | null; unread: number }>(
    `/api/v1/notifications/unread-count${qs ? `?${qs}` : ''}`,
  );
}

export function markNotificationRead(opts: { branchId: string; notificationId: string }) {
  const params = new URLSearchParams({ branch_id: opts.branchId });
  return apiFetch<{ id: string; already_read: boolean }>(
    `/api/v1/notifications/${opts.notificationId}/read?${params.toString()}`,
    { method: 'POST' },
  );
}

export function markAllNotificationsRead(opts: { branchId: string }) {
  const params = new URLSearchParams({ branch_id: opts.branchId });
  return apiFetch<{ branch_id: string; marked: number }>(
    `/api/v1/notifications/read-all?${params.toString()}`,
    { method: 'POST' },
  );
}

// ==================== Stocktake (الجرد) ====================

export interface StocktakeSession {
  id: string;
  branch_id: string;
  session_type: 'daily_quick' | 'weekly_cycle' | 'custom';
  scope: Record<string, unknown>;
  status: 'draft' | 'counting' | 'review' | 'approved' | 'cancelled';
  blind: boolean;
  started_by: string | null;
  started_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  lines_expected: number;
  lines_counted: number;
  notes: string | null;
  lines_needing_recount?: number;
  applied?: number;
  needs_recount?: number;
  zero_diff_skipped?: number;
  controlled_rows?: number;
}

export interface StocktakeLine {
  id: string;
  session_id: string;
  batch_id: string;
  medication_id: string;
  trade_name: string | null;
  trade_name_ar: string | null;
  batch_number: string | null;
  expiry_date: string | null;
  shelf_location: string | null;
  controlled_substance: boolean;
  system_qty_at_count: string | null;
  system_qty_current: string | null;
  counted_qty: string | null;
  diff: string | null;
  reason_code: string | null;
  note: string | null;
  counted_by: string | null;
  counted_at: string | null;
  flag: string | null;
}

export function createStocktakeSession(input: {
  branchId: string;
  sessionType: 'daily_quick' | 'weekly_cycle' | 'custom';
  blind?: boolean;
  zones?: string[];
  moversLimit?: number;
  valueLimit?: number;
  notes?: string;
}) {
  return apiFetch<StocktakeSession>('/api/v1/stocktake/sessions', {
    method: 'POST',
    body: JSON.stringify({
      branch_id: input.branchId,
      session_type: input.sessionType,
      ...(input.blind !== undefined ? { blind: input.blind } : {}),
      ...(input.zones?.length ? { zones: input.zones } : {}),
      ...(input.moversLimit ? { movers_limit: input.moversLimit } : {}),
      ...(input.valueLimit ? { value_limit: input.valueLimit } : {}),
      ...(input.notes ? { notes: input.notes } : {}),
    }),
  });
}

export function listStocktakeSessions(branchId: string, opts: { status?: string } = {}) {
  const params = new URLSearchParams({ branch_id: branchId });
  if (opts.status) params.set('status', opts.status);
  return apiFetch<{ items: StocktakeSession[]; total: number }>(
    `/api/v1/stocktake/sessions?${params.toString()}`,
  );
}

export function getStocktakeSession(branchId: string, sessionId: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<StocktakeSession>(`/api/v1/stocktake/sessions/${sessionId}?${params.toString()}`);
}

export function listStocktakeLines(
  branchId: string,
  sessionId: string,
  opts: { skip?: number; limit?: number } = {},
) {
  const params = new URLSearchParams({ branch_id: branchId });
  if (opts.skip) params.set('skip', String(opts.skip));
  if (opts.limit) params.set('limit', String(opts.limit));
  return apiFetch<{ items: StocktakeLine[]; total: number }>(
    `/api/v1/stocktake/sessions/${sessionId}/lines?${params.toString()}`,
  );
}

export function recordStocktakeCount(
  lineId: string,
  countedQty: string,
  opts: { reasonCode?: string; note?: string } = {},
) {
  return apiFetch<StocktakeLine>(`/api/v1/stocktake/lines/${lineId}/count`, {
    method: 'POST',
    body: JSON.stringify({
      counted_qty: countedQty,
      ...(opts.reasonCode ? { reason_code: opts.reasonCode } : {}),
      ...(opts.note ? { note: opts.note } : {}),
    }),
  });
}

export function submitStocktakeSession(branchId: string, sessionId: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<StocktakeSession>(
    `/api/v1/stocktake/sessions/${sessionId}/submit?${params.toString()}`,
    {
      method: 'POST',
    },
  );
}

export function approveStocktakeSession(branchId: string, sessionId: string, reason: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<StocktakeSession>(
    `/api/v1/stocktake/sessions/${sessionId}/approve?${params.toString()}`,
    { method: 'POST', body: JSON.stringify({ reason }) },
  );
}

export function cancelStocktakeSession(branchId: string, sessionId: string, reason: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<StocktakeSession>(
    `/api/v1/stocktake/sessions/${sessionId}/cancel?${params.toString()}`,
    { method: 'POST', body: JSON.stringify({ reason }) },
  );
}

export function stocktakeExportCsvUrl(branchId: string, sessionId: string): string {
  const params = new URLSearchParams({ branch_id: branchId });
  return `/api/v1/stocktake/sessions/${sessionId}/export.csv?${params.toString()}`;
}

// ==================== Shortages (النواقص) ====================

export interface ShortageItem {
  id: string;
  branch_id: string;
  kind: 'pharmacy' | 'market';
  source: 'auto_out_of_stock' | 'auto_low_stock' | 'manual' | 'customer_request';
  medication_id: string | null;
  /** The catalogue item's name once the row is linked. `name_text` is what the customer said; this
   *  is what it became. Null while unlinked. */
  medication_name?: string | null;
  name_text: string;
  qty_needed: string;
  status: 'open' | 'ordered' | 'received' | 'unavailable' | 'cancelled';
  supplier_id: string | null;
  purchase_order_id: string | null;
  customer_name: string | null;
  customer_phone: string | null;
  ask_count: number;
  last_asked_at: string | null;
  ordered_at: string | null;
  received_at: string | null;
  last_checked_at: string | null;
  suppress_auto_resync: boolean;
  notes: string | null;
  /** When the request was recorded, and who took it. Null on rows the API has not attributed. */
  created_at?: string | null;
  created_by_name?: string | null;
}

export function listShortages(
  branchId: string,
  opts: { kind?: string; status?: string; search?: string; skip?: number; limit?: number } = {},
) {
  const params = new URLSearchParams({ branch_id: branchId });
  if (opts.kind) params.set('kind', opts.kind);
  if (opts.status) params.set('status', opts.status);
  if (opts.search) params.set('search', opts.search);
  if (opts.skip) params.set('skip', String(opts.skip));
  if (opts.limit) params.set('limit', String(opts.limit));
  return apiFetch<{ items: ShortageItem[]; total: number }>(
    `/api/v1/shortages?${params.toString()}`,
  );
}

export function createShortage(input: {
  branchId: string;
  kind: 'pharmacy' | 'market';
  source: 'manual' | 'customer_request';
  medicationId?: string;
  nameText?: string;
  qtyNeeded?: string;
  customerName?: string;
  customerPhone?: string;
  notes?: string;
}) {
  return apiFetch<ShortageItem>('/api/v1/shortages', {
    method: 'POST',
    body: JSON.stringify({
      branch_id: input.branchId,
      kind: input.kind,
      source: input.source,
      ...(input.medicationId ? { medication_id: input.medicationId } : {}),
      ...(input.nameText ? { name_text: input.nameText } : {}),
      ...(input.qtyNeeded ? { qty_needed: input.qtyNeeded } : {}),
      ...(input.customerName ? { customer_name: input.customerName } : {}),
      ...(input.customerPhone ? { customer_phone: input.customerPhone } : {}),
      ...(input.notes ? { notes: input.notes } : {}),
    }),
  });
}

export function patchShortage(
  branchId: string,
  shortageId: string,
  patch: {
    status?: ShortageItem['status'];
    supplierId?: string;
    qtyNeeded?: string;
    notes?: string;
    /** Link a shortage written from a free-text name to a catalogue item. The API refuses a link whose
     *  name does not match what the customer said unless the caller overrides it, and refuses to
     *  re-point a row that is already linked. */
    medicationId?: string;
    overrideNameMismatch?: boolean;
  },
) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<ShortageItem>(`/api/v1/shortages/${shortageId}?${params.toString()}`, {
    method: 'PATCH',
    body: JSON.stringify({
      ...(patch.status ? { status: patch.status } : {}),
      ...(patch.medicationId ? { medication_id: patch.medicationId } : {}),
      ...(patch.overrideNameMismatch ? { override_name_mismatch: true } : {}),
      ...(patch.supplierId ? { supplier_id: patch.supplierId } : {}),
      ...(patch.qtyNeeded ? { qty_needed: patch.qtyNeeded } : {}),
      ...(patch.notes ? { notes: patch.notes } : {}),
    }),
  });
}

/** The catalogue's answer to "we do not stock this": put the name the customer said into the
 *  catalogue and link the row to it, in one act. `created` says whether an item was made or an
 *  existing one with the same name was linked, because the pharmacist needs to know which happened. */
export function createItemForShortage(branchId: string, shortageId: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<{
    row: ShortageItem;
    created: boolean;
    linked_existing: boolean;
    medication_id: string;
    medication_name: string;
    /** Set when this request was folded into a shortage the branch already had for the same
     *  medicine: the id of the absorbed row. `row` is the survivor. */
    merged_shortage_id?: string | null;
  }>(`/api/v1/shortages/${shortageId}/create-item?${params.toString()}`, { method: 'POST' });
}

export function shortageAskAgain(branchId: string, shortageId: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<ShortageItem>(`/api/v1/shortages/${shortageId}/ask-again?${params.toString()}`, {
    method: 'POST',
  });
}

export function bulkShortages(
  branchId: string,
  ids: string[],
  action: string,
  supplierId?: string,
) {
  return apiFetch<{ updated: number }>('/api/v1/shortages/bulk', {
    method: 'POST',
    body: JSON.stringify({
      ids,
      action,
      ...(supplierId ? { supplier_id: supplierId } : {}),
    }),
  });
}

export function createShortagePo(
  branchId: string,
  ids: string[],
  supplierId: string,
  notes?: string,
) {
  return apiFetch<{ po_id: string; po_number: string; items: number }>(
    '/api/v1/shortages/create-po',
    {
      method: 'POST',
      body: JSON.stringify({
        branch_id: branchId,
        ids,
        supplier_id: supplierId,
        ...(notes ? { notes } : {}),
      }),
    },
  );
}

export function syncShortages(branchId: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<{ rows_affected: number }>(`/api/v1/shortages/sync?${params.toString()}`, {
    method: 'POST',
  });
}

export interface SubstituteItem {
  medication_id: string;
  name: string;
  scientific_name: string | null;
  on_hand: string;
  /** WAVE 1 (R-02): pack-printed strength / form (null = unknown in the catalog). */
  strength?: string | null;
  dosage_form?: string | null;
  /** same_strength_and_form | needs_review — both are candidates, never auto-added. */
  match?: 'same_strength_and_form' | 'needs_review';
  reason_key?: string;
}

export function getShortageSubstitutes(branchId: string, shortageId: string) {
  const params = new URLSearchParams({ branch_id: branchId });
  return apiFetch<{ warning_key: string; items: SubstituteItem[] }>(
    `/api/v1/shortages/${shortageId}/substitutes?${params.toString()}`,
  );
}

export function shortagesExportCsvUrl(branchId: string, kind?: string): string {
  const params = new URLSearchParams({ branch_id: branchId });
  if (kind) params.set('kind', kind);
  return `/api/v1/shortages/export.csv?${params.toString()}`;
}

// ---- Catalog import/export (super_admin only — CLAUDE.md file-format matrix) ----

export interface CatalogRejectedRow {
  row: number;
  trade_name: string | null;
  /** the first reason — kept so older callers keep working */
  reason: string;
  /** every reason the row carries: one row can fail several independent checks */
  reasons?: string[];
  code?: string;
}

/** Sales whose e-receipt was owed and is not there, and what the count cannot see. */
export interface MissingEreceiptsReport {
  owed_no_row: number;
  not_landed: number;
  total: number;
  branch_id: string | null;
  since: string | null;
  /** The period the counts cover, and where it came from: an explicit `since`, the branch's first
   *  queue row, or nothing at all. A count with no period attached is a number nobody can act on. */
  window_from: string | null;
  window_source: 'explicit' | 'first_queue_row' | 'none';
  /** The two populations the number does not cover, in the server's own words. */
  excluded: { unenrolled_branch: string; issued_outside_the_product: string };
  /** Sales issued before the branch enrolled - a record, not a defect count. Null once enrolled:
   *  there the gap is `owed_no_row`, and two numbers for one population drift apart. */
  unenrolled_backlog: {
    count: number;
    since: string | null;
    invoices: {
      invoice_number: string;
      created_at: string;
      total: string;
      currency_code: string;
    }[];
    list_truncated: boolean;
  } | null;
}

export function getMissingEreceipts(branchId?: string): Promise<MissingEreceiptsReport> {
  // Branch-scoped when a branch is known: every other number on the compliance screen is for the
  // selected branch, and a manager reading branch A must not be shown branch B's arrears.
  //
  // The type is the REPORT, not an envelope around it: apiFetch returns `body.data`. It used to be
  // declared as `{ data: ... }` while the caller read `missingQuery.data?.data`, so the badge was
  // wired to an undefined value and could never render - the count this screen exists to show was
  // invisible, and the wrong generic is what hid it.
  const query = branchId ? `?branch_id=${branchId}` : '';
  return apiFetch<MissingEreceiptsReport>(`/api/v1/compliance/ereceipts/missing${query}`);
}

export interface CatalogImportReport {
  branch_id: string;
  /**
   * WHICH ANSWER THIS IS, set by the server on every path.
   *
   * Branch on this, not on `dry_run`/`aborted`: the server names the answer, and a caller
   * that infers it from two booleans is one field away from reading a preview as a commit.
   * The two booleans stay for callers that already read them.
   */
  outcome: 'preview' | 'applied' | 'aborted';
  dry_run: boolean;
  /** execute: everything rolled back because some rows failed */
  aborted?: boolean;
  total: number;
  /** dry_run preview counts */
  to_create?: number;
  to_update?: number;
  /** execute counts */
  created?: number;
  updated?: number;
  batches: number;
  /** rows whose batch number+expiry already existed on the branch: not re-received */
  batches_skipped?: number;
  quantity_total: string;
  /** New medications created prescription-only because the file was silent. */
  requires_prescription_defaulted?: number;
  /** Rows asking to change a flag on an EXISTING medication (never applied). */
  flag_mismatch_count?: number;
  flag_mismatches?: { row: number; trade_name: string }[];
  valid?: { row: number; action: string; trade_name: string; quantity: string | null }[];
  rows?: { row: number; trade_name: string }[];
  rejected: CatalogRejectedRow[];
}

/** Without a branch: the pure catalog template; with one: batch quantity rows. */
export function catalogExportUrl(branchId?: string): string {
  return branchId
    ? `/api/v1/catalog/export?${new URLSearchParams({ branch_id: branchId }).toString()}`
    : '/api/v1/catalog/export';
}

export function catalogImportTemplateUrl(): string {
  return '/api/v1/catalog/import-template';
}

export function importCatalog(file: File, branchId: string, dryRun: boolean) {
  const form = new FormData();
  form.set('branch_id', branchId);
  form.set('dry_run', String(dryRun));
  form.set('file', file);
  return apiFetch<CatalogImportReport>('/api/v1/catalog/import', {
    method: 'POST',
    body: form,
  });
}

// ---- Mobile devices: pairing + administration (plan §5.2) ----

export interface PairingQr {
  base_url: string;
  /** the pairing code, inside the QR so the phone needs nothing typed */
  pair_code: string;
  root_pem: string;
  spki_sha256: string;
}

export interface PairingStart {
  pair_code: string;
  expires_at: string;
  qr: PairingQr | null;
  /** false when the LAN gateway/root is not provisioned yet (M0ب) */
  qr_ready: boolean;
}

export interface PendingPairing {
  pairing_id: string;
  key_thumbprint: string;
  platform: string | null;
  model: string | null;
  created_at: string;
  expires_at: string;
  /** the six digits the manager compares with the phone screen */
  verification_code: string;
}

export interface MobileDevice {
  device_id: string;
  key_thumbprint: string;
  state: 'pending' | 'approved' | 'revoked' | 'pending_reapproval';
  label: string | null;
  platform: string | null;
  model: string | null;
  approved_at: string | null;
  approved_by: string | null;
  last_seen_at: string | null;
  revoked_at: string | null;
}

export function startPairing() {
  return apiFetch<PairingStart>('/api/v1/devices/pairing/start', { method: 'POST' });
}

export function listPendingPairings() {
  return apiFetch<{ items: PendingPairing[] }>('/api/v1/devices/pairing/pending');
}

export function approvePairing(pairingId: string) {
  return apiFetch<{ device_id: string; state: string }>(
    `/api/v1/devices/pairing/${pairingId}/approve`,
    { method: 'POST' },
  );
}

export function rejectPairing(pairingId: string) {
  return apiFetch<{ device_id: string | null; state: string }>(
    `/api/v1/devices/pairing/${pairingId}/reject`,
    { method: 'POST' },
  );
}

export function listMobileDevices() {
  return apiFetch<{ items: MobileDevice[] }>('/api/v1/devices');
}

export function revokeMobileDevice(deviceId: string) {
  return apiFetch<{ revoked: number }>(`/api/v1/devices/${deviceId}/revoke`, { method: 'POST' });
}

export function revokeAllMobileDevices() {
  return apiFetch<{ revoked: number }>('/api/v1/devices/revoke-all', { method: 'POST' });
}

export interface ReapprovalCode {
  device_id: string;
  code: string;
  expires_at: string;
}

/** After a restore the device is parked; the manager reads these six digits out. */
export function startDeviceReapproval(deviceId: string) {
  return apiFetch<ReapprovalCode>(`/api/v1/devices/${deviceId}/reapprove/start`, {
    method: 'POST',
  });
}
export type HealthStatus = 'ok' | 'warning' | 'critical' | 'unknown';

export interface HealthDisk {
  path: string;
  status: HealthStatus;
  total_bytes?: number;
  free_bytes?: number;
  free_percent?: number;
}

export interface HealthDetails {
  overall: HealthStatus;
  app_version: string;
  generated_at: string;
  sections: {
    database: {
      status: HealthStatus;
      latency_ms: number | null;
      schema_version?: string | null;
      schema_matches_app?: boolean;
    };
    backup: {
      status: HealthStatus;
      directory: string;
      newest_verified_file: string | null;
      newest_age_hours: number | null;
      secondary_configured: boolean;
      last_job: {
        status: string | null;
        completed_at: string | null;
        backup_file: string | null;
        error: string | null;
      } | null;
    };
    disk: {
      status: HealthStatus;
      min_free_bytes: number;
      min_free_percent: number;
      volumes: HealthDisk[];
    };
    compliance: {
      status: HealthStatus;
      ereceipt?: {
        pending: number;
        failed: number;
        /** True only when the local simulator is what would run; never means "configured". */
        simulated: boolean;
        /** "simulator" | "credentials_configured" | "unconfigured". */
        mode: string;
        can_submit: boolean;
        reason: string | null;
      };
      tt?: { pending: number; failed: number; simulated: boolean };
    };
    alerts: { status: HealthStatus; active_by_severity?: Record<string, number> };
    printer: { status: HealthStatus; configured: boolean; verified: boolean };
  };
}

export function getHealthDetails(branchId: string) {
  return apiFetch<HealthDetails>(
    `/api/v1/system/health-details?branch_id=${encodeURIComponent(branchId)}`,
  );
}

// ---- Receivables: credit sales, collections, credit limits (WAVE 2 / D-03) ----

export interface Debtor {
  customer_id: string;
  name: string;
  phone: string | null;
  credit_limit: string | null;
  balance: string;
}

export interface DebtorsResult {
  total: number;
  total_outstanding: string;
  debtors: Debtor[];
}

export function listDebtors(branchId: string) {
  return apiFetch<DebtorsResult>(
    `/api/v1/receivables/debtors?branch_id=${encodeURIComponent(branchId)}&limit=100`,
  );
}

export interface LedgerEntry {
  id: string;
  entry_type: 'credit_sale' | 'collection' | 'return_relief';
  amount: string;
  invoice_id: string | null;
  return_id: string | null;
  method: string | null;
  note: string | null;
  created_at: string;
}

export interface CustomerStatement {
  customer_id: string;
  name: string;
  credit_limit: string | null;
  balance: string;
  /** The part of the debt that rests on an opening balance nobody approved yet. */
  unapproved_opening: string;
  /** Credit available with the unapproved part counted, and without it. */
  available: string | null;
  available_on_posted_only: string | null;
  total: number;
  entries: LedgerEntry[];
}

export function getCustomerLedger(customerId: string) {
  return apiFetch<CustomerStatement>(`/api/v1/customers/${customerId}/ledger?limit=100`);
}

export interface StoreCreditStatement {
  customer_id: string;
  balance: string;
  entries: Array<{
    id: string;
    entry_type: 'issue' | 'spend';
    amount: string;
    invoice_id: string | null;
    return_id: string | null;
    created_at: string;
  }>;
}

/** Store credit (WAVE 2 / D-04): issued by returns refunded as store credit. */
export function getStoreCredit(customerId: string) {
  return apiFetch<StoreCreditStatement>(`/api/v1/customers/${customerId}/store-credit?limit=100`);
}

export function collectDebt(
  customerId: string,
  input: { branch_id: string; amount: string; method: 'cash' | 'card'; note?: string },
) {
  return apiFetch<{ entry_id: string; balance: string }>(
    `/api/v1/customers/${customerId}/collections`,
    { method: 'POST', body: JSON.stringify(input) },
  );
}

export function setCreditLimit(customerId: string, creditLimit: string | null) {
  return apiFetch<{ credit_limit: string | null; balance: string }>(
    `/api/v1/customers/${customerId}/credit-limit`,
    { method: 'PUT', body: JSON.stringify({ credit_limit: creditLimit }) },
  );
}

// ---- Operational health (Wave 1 §5) -------------------------------------
// One payload for the owner's health screen: database, backup (both
// destinations), disk, pending external operations, ETA/EDA service state,
// printer, version and the newest operational errors.

export interface HealthIssue {
  code: string;
  detail?: string | null;
  /** The numbers a verdict's sentence needs, so the sentence is composed on this side. */
  context?: Record<string, number> | null;
  at?: string | null;
  severity?: string;
}

export interface BackupDestination {
  path: string;
  exists: boolean;
  writable: boolean;
  backup_count: number;
  newest_file: string | null;
  newest_age_hours: number | null;
  newest_checksum_ok: boolean | null;
  newest_size_bytes: number | null;
  free_bytes: number | null;
  total_bytes: number | null;
  free_percent: number | null;
}

export interface BackupHealth {
  state: 'ok' | 'attention';
  issues: HealthIssue[];
  last_job: {
    status?: string;
    completed_at?: string;
    backup_file?: string | null;
    secondary_file?: string | null;
    secondary_verified?: boolean | null;
    error?: string | null;
  } | null;
  primary: BackupDestination;
  secondary: BackupDestination | null;
  policy: Record<string, unknown>;
  max_age_hours: number;
  min_free_bytes: number;
}

export interface DiskSpace {
  path: string;
  exists: boolean;
  free_bytes: number | null;
  total_bytes: number | null;
  free_percent: number | null;
  error?: string | null;
}

export interface ExternalOperationQueue {
  pending: number;
  failed: number;
  accepted?: number;
  reported?: number;
  last_error?: string | null;
  /** Rows that have stopped and need a human: abandoned, unconfirmed, rejected, invalid. Counted
   *  separately from `failed` on the server, so a screen showing only `failed` under-reports. */
  needs_attention?: number;
  /** Pending while the oldest has outlived the drain cadence: the scheduled drain is not running.
   *  A queue that is merely full looks identical without this. */
  stalled?: boolean;
  oldest_pending_at?: string | null;
  pending_age_seconds?: number | null;
}

export interface ServiceStateEntry {
  mode: string;
  state: string;
  fail_closed_active: boolean;
  detail: string;
}

export interface OperationalHealth {
  generated_at: string;
  app: {
    version: string;
    environment: string;
    is_production: boolean;
    started_at: string;
    uptime_seconds: number;
  };
  database: {
    status: string;
    reason: string | null;
    detail?: string | null;
    schema_version: string | null;
    expected_schema: string | null;
    latency_ms: number | null;
  };
  backup: BackupHealth;
  disk: {
    data: DiskSpace;
    backups: DiskSpace;
    secondary: DiskSpace | null;
    min_free_bytes: number;
  };
  external_operations: {
    ereceipt: ExternalOperationQueue;
    tt_events: ExternalOperationQueue;
    total_pending: number;
    total_failed?: number;
    available: boolean;
  };
  services: {
    eta: ServiceStateEntry;
    eda: ServiceStateEntry;
  };
  printer: {
    configured: boolean;
    host: string | null;
    port: number | null;
    reachable: boolean | null;
    detail: string | null;
  };
  recent_errors: Array<{
    at: string | null;
    action: string;
    entity_type: string | null;
    message: string | null;
  }>;
  verdicts: HealthIssue[];
  overall: 'ok' | 'critical';
}

export function getOperationalHealth() {
  return apiFetch<OperationalHealth>('/api/v1/system/operational-health');
}

export interface ComplianceServiceState {
  eta: ServiceStateEntry;
  eda: ServiceStateEntry;
  queues?: {
    ereceipt: ExternalOperationQueue;
    tt_events: ExternalOperationQueue;
    total_pending: number;
    total_failed?: number;
    available: boolean;
  };
}

export function getComplianceServices() {
  return apiFetch<ComplianceServiceState>('/api/v1/compliance/services');
}

// ---- First-run setup: the counter, its printer, the catalog, the verdict ----
//
// One screen for a pharmacy owner with no developer: activate, name the
// counter, prove Arabic prints, import the catalog, and read a verdict that is
// green only when the device verified it. Every type here mirrors a field the
// API actually returns — no optimistic defaults, so the screen cannot show a
// state the device has not confirmed.

export type ReadinessStatus = 'verified' | 'pending' | 'failed' | 'warning';

/**
 * THE ONE ACTION THAT FIXES A CHECK, AS A UNION OF THE API'S OWN CONSTANTS.
 *
 * It was `string | null`, so `satisfies SetupReadiness` could not reject an action the server has no
 * way to send - which is how a fixture came to carry `action: 'printer.test'`: there is no such action
 * in the API (`printer.test_printed` is an AUDIT event name), and the harness drew a button the product
 * cannot produce, through a typecheck, for as long as it existed. A string field that names a closed
 * set is the difference between a guard and a habit.
 *
 * The members are `services/first_run_readiness.py`'s ACTION_* constants, one for one. A new action on
 * the server is a line here, and a check that offers one the server does not have is now a compile
 * error rather than a frame nobody shot.
 */
export type ReadinessAction =
  | 'activate_license'
  | 'repair_database'
  | 'create_owner'
  | 'create_branch'
  | 'create_till'
  | 'set_printer'
  | 'test_print'
  | 'import_catalog'
  | 'export_backup_key'
  | 'contact_supplier';

export interface ReadinessCheck {
  key: string;
  status: ReadinessStatus;
  blocking: boolean;
  /** The one action that fixes this check, or null when nothing is left to do. */
  action: ReadinessAction | null;
  facts: Record<string, unknown>;
}

export interface SetupReadiness {
  overall: 'ready' | 'ready_with_warnings' | 'not_ready';
  ready: boolean;
  setup_complete: boolean;
  schema_version: string;
  checks: ReadinessCheck[];
  open_blocking: string[];
  warnings: string[];
  next_action: ReadinessAction | null;
}

export function getSetupReadiness() {
  return apiFetch<SetupReadiness>('/api/v1/setup/readiness');
}

export function finishSetup() {
  return apiFetch<{ status: string; already_complete?: boolean }>('/api/v1/setup/finish', {
    method: 'POST',
  });
}

export interface Till {
  id: string;
  branch_id: string;
  code: string;
  label: string;
  client_address: string;
  is_active: boolean;
  created_at: string | null;
}

export function listTills() {
  return apiFetch<{ client_address: string | null; items: Till[] }>('/api/v1/tills');
}

export function getCurrentTill() {
  return apiFetch<{ till: Till | null; client_address: string | null }>('/api/v1/tills/current');
}

export function createTill(input: { label?: string; branch_id?: string }) {
  return apiFetch<Till & { created: boolean }>('/api/v1/tills', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

/** The gateway state the till screen shows — computed by the API per request. */
export interface TillGatewayStatus {
  gateway: {
    enabled: boolean;
    listen: string | null;
    web_upstream: string | null;
    lan_access: 'on' | 'off';
    lan_access_updated_at: string | null;
  };
  helper: {
    path: string;
    installed: boolean;
    executable: boolean;
    timeout_seconds: number;
  };
  config: {
    path: string;
    exists: boolean;
    written_at: string | null;
    /** allowlist = admits some, serve_nobody = no matcher at all, missing = never
     * written, unreadable = there but we cannot read it (unknown, not healthy). */
    mode: 'allowlist' | 'serve_nobody' | 'missing' | 'unreadable';
    admits: string[] | null;
  };
  registry: {
    admits: string[];
    invalid: { code: string; address: string }[];
  };
  /** Where the gateway secret lives: ok = not on disk, too_open = a literal in a
   * file other accounts can read, unknown = this device cannot tell (not a pass). */
  secret: {
    state: 'ok' | 'too_open' | 'unknown';
    detail: string;
    path: string | null;
  };
  divergence: {
    state: 'in_sync' | 'diverged' | 'unknown' | 'gateway_off' | 'lan_access_off';
    reason?: string;
    admitted_not_in_registry: string[];
    in_registry_not_admitted: string[];
  };
  last_apply: {
    action: string;
    at: string;
    actor: string | null;
    addresses: string[];
    reloaded: boolean | null;
    lan_access: boolean | null;
  } | null;
  /** What the helper last observed about the process it owns (facts, no judgment). */
  process: {
    known: boolean;
    problem: string | null;
    phase: 'running' | 'stopped' | 'failed' | null;
    pid: number | null;
    started_at: string | null;
    config_sha256: string | null;
    observed_at: string | null;
    last_validation: { at: string; ok: boolean; detail: string | null } | null;
    last_apply: { at: string; outcome: string; detail: string | null } | null;
  };
  /** The one word the screen leads with, derived by the API on this request. */
  state: { name: 'RUNNING' | 'DEGRADED' | 'STOPPED' | 'UNKNOWN'; reason: string | null };
  /** Why a change that moves the allowlist would be refused right now. */
  change_blocked: string | null;
  tills: TillStatusRow[];
  counts: { total: number; active: number };
  /** The printer a counter with no row of its own falls back to. */
  device_default: { printer_host: string | null; printer_port: number };
}

export interface TillStatusRow extends Till {
  printer: {
    label: string | null;
    host: string;
    port: number;
    /** The address the printer row itself carries. When it differs from the
     *  till's, the setting followed the counter through a renumbering. */
    client_address: string;
  } | null;
  /** The newest audited activity from this address inside the window, or null. */
  last_activity: { at: string; action: string } | null;
}

export function getTillStatus() {
  return apiFetch<TillGatewayStatus>('/api/v1/tills/status');
}

export function updateTill(
  id: string,
  input: { label?: string; is_active?: boolean; client_address?: string },
) {
  return apiFetch<Till>(`/api/v1/tills/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(input),
  });
}

// ---- Per-till printer (docs/multi-till-lan-design-ar.md §7.4) -------------
// The setting belongs to the counter. `client_address` in the list is the
// address the row carries, `till_id` is the counter it is linked to.

export interface TillPrinterItem {
  client_address: string;
  till_id: string | null;
  label: string | null;
  printer_host: string;
  printer_port: number;
  updated_at: string | null;
}

export interface TillPrinterList {
  client_address: string;
  device_default: { printer_host: string | null; printer_port: number };
  items: TillPrinterItem[];
}

export interface TillPrinterTestResult {
  sent: boolean;
  client_address: string;
  host: string;
  port: number;
  bytes: number;
  seconds: number;
  /** How Arabic reached the paper: raster (we drew it), or a firmware codepage. */
  arabic_mode: string;
  /** Characters with no glyph print as boxes, so the paper is not right. */
  unsupported_chars: number;
}

export function listTillPrinters() {
  return apiFetch<TillPrinterList>('/api/v1/till-printers');
}

export function setTillPrinter(
  address: string,
  input: { printer_host: string; printer_port?: number; label?: string | null },
) {
  return apiFetch<TillPrinterItem>(`/api/v1/till-printers/${encodeURIComponent(address)}`, {
    method: 'PUT',
    body: JSON.stringify(input),
  });
}

export function clearTillPrinter(address: string) {
  return apiFetch<{ cleared: boolean }>(`/api/v1/till-printers/${encodeURIComponent(address)}`, {
    method: 'DELETE',
  });
}

/** Print a real receipt on that till's printer. Not a ping: it ejects paper. */
export function testTillPrinter(address: string) {
  return apiFetch<TillPrinterTestResult>(
    `/api/v1/till-printers/${encodeURIComponent(address)}/test`,
    { method: 'POST' },
  );
}

export function setLanAccess(enabled: boolean) {
  return apiFetch<{ enabled: boolean; addresses: string[]; reloaded: boolean }>(
    '/api/v1/tills/lan-access',
    { method: 'POST', body: JSON.stringify({ enabled }) },
  );
}

export interface PrinterTarget {
  configured: boolean;
  host: string | null;
  port: number;
  source: 'this_till' | 'device_default' | null;
  client_address: string | null;
}

export interface PrinterTestState {
  verified: boolean;
  verdict: 'verified' | 'unverified';
  reason: 'never_tested' | 'not_confirmed' | 'owner_said_no' | 'send_failed' | null;
  sent_at: string | null;
  target: string | null;
  bytes: number;
  arabic_mode: string | null;
  unsupported_chars: number;
  confirmed: boolean | null;
  confirmed_at: string | null;
  last_error: string | null;
}

export interface PrinterState {
  target: PrinterTarget;
  test: PrinterTestState;
}

export function getPrinterState() {
  return apiFetch<PrinterState>('/api/v1/printer');
}

export interface DiscoveredPrinter {
  host: string;
  name: string | null;
  ports: number[];
  raw_port: number | null;
  /** ready = this app can print to it; needs_driver = found, but not printable here */
  state: 'ready' | 'needs_driver';
  is_configured: boolean;
}

export interface PrinterDiscovery {
  printers: DiscoveredPrinter[];
  subnets: string[];
  scanned: number;
  duration_ms: number;
  truncated: boolean;
  /** no_local_network = this till has no LAN address to look on */
  reason: string | null;
  notes: string[];
}

/**
 * Ask the till to look for printers on its own network.
 *
 * Takes a few seconds: it opens a connection to every address on the machine's
 * own network, on the three ports a receipt printer answers on, then reads the
 * printer's own page for a name. It writes nothing to any printer and changes
 * nothing, so it is safe to run again from the screen.
 */
export function discoverPrinters() {
  return apiFetch<PrinterDiscovery>('/api/v1/printer/discover');
}

export function configurePrinter(input: { printer_host: string; printer_port?: number }) {
  return apiFetch<{ printer_host: string; printer_port: number; label: string | null }>(
    '/api/v1/printer/configure',
    { method: 'POST', body: JSON.stringify(input) },
  );
}

export function testPrinter() {
  return apiFetch<{
    sent: boolean;
    bytes: number;
    arabic_mode: string;
    unsupported_chars: number;
    test: PrinterTestState;
  }>('/api/v1/printer/test', { method: 'POST' });
}

export function confirmPrinterTest(printedOk: boolean) {
  return apiFetch<{ test: PrinterTestState }>('/api/v1/printer/test/confirm', {
    method: 'POST',
    body: JSON.stringify({ printed_ok: printedOk }),
  });
}

// ---- Roles & permissions (F-13a; settings.users) ----

export interface PermissionCode {
  code: string;
}

export interface ManagedRole {
  id: string;
  code: string;
  name_ar: string;
  is_system: boolean;
  permissions: string[];
  user_count: number;
  /** Up to five names of the people holding this role, so "still in use" can point
   *  at somebody instead of only counting. */
  holders: string[];
}

export interface CreateRoleInput {
  code: string;
  name_ar: string;
  permissions: string[];
  // The API refuses a role code the screens cannot resolve unless this is true. The form only sends
  // it after the person has read the consequence and ticked the box that says they mean it.
}

export function listPermissions() {
  return apiFetch<PermissionCode[]>('/api/v1/permissions');
}

export function listRoles() {
  return apiFetch<ManagedRole[]>('/api/v1/roles');
}

export function createRole(input: CreateRoleInput) {
  return apiFetch<ManagedRole>('/api/v1/roles', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export function setRolePermissions(id: string, permissions: string[]) {
  return apiFetch<ManagedRole & { added: string[]; removed: string[] }>(
    `/api/v1/roles/${id}/permissions`,
    { method: 'PUT', body: JSON.stringify({ permissions }) },
  );
}

export function deleteRole(id: string) {
  return apiFetch<{ id: string; code: string; deleted: boolean }>(`/api/v1/roles/${id}`, {
    method: 'DELETE',
  });
}

export function renameRole(id: string, nameAr: string) {
  return apiFetch<ManagedRole>(`/api/v1/roles/${id}`, {
    method: 'PATCH',
    body: JSON.stringify({ name_ar: nameAr }),
  });
}

// ------------------------- the POS draft (the cart a till was building) --------

/**
 * The POS draft: the cart a till was building, kept on the server.
 *
 * The device copy (lib/cart-persistence.ts) answers a reload; this answers a
 * different machine, a wiped profile, a closed tab and a browser restart. Where
 * the two disagree the server wins, and a restore that finds a price moved or a
 * line out of stock says so per line instead of ringing yesterday's number.
 */
export interface PosDraft {
  id: string;
  branch_id: string;
  till_id: string;
  cashier_id: string | null;
  /** The name to show on the restore banner ("draft from Mostafa, 14:20"). */
  cashier_name: string;
  /** True when the cashier at this till is not the one who built the cart. */
  from_earlier_shift?: boolean;
  cart: { lines?: ParkedSaleCartLine[] };
  line_count: number;
  currency_code: string | null;
  /** UTC ISO. The screen formats it in the pharmacy's zone. */
  last_modified_at: string;
  expires_at: string;
}

/**
 * One line of the restore's re-price, from the server.
 *
 * `old_price` is what the cashier was shown when the line was picked (stored
 * with the cart); `new_price` is what the till would charge now. `out_of_stock`
 * is "the branch cannot hand over this quantity", never "zero on the shelf" -
 * a line asking for two strips when four tablets are left is short, not empty.
 */
export interface PosDraftLineDiff {
  index: number;
  medication_id: string;
  packaging_id: string;
  name: string;
  old_price: string | null;
  new_price: string | null;
  price_changed: boolean;
  available_units: string | null;
  requested_qty: string;
  out_of_stock: boolean;
  unavailable: boolean;
  reason: string | null;
}

export interface PosDraftRestore {
  draft: PosDraft | null;
  lines: ParkedSaleCartLine[];
  diff: PosDraftLineDiff[];
  /** The draft was there and its 12-hour TTL had passed. Says so; never silent. */
  expired: boolean;
  till_id: string;
}

/** This till's draft, re-priced. Read on POS mount and after a branch change. */
export function getPosDraft() {
  return apiFetch<PosDraftRestore>('/api/v1/pos/draft');
}

/** Write this till's draft. One row per till, moved forward on every save. */
export function savePosDraft(input: {
  branch_id: string;
  cart: { lines: ParkedSaleCartLine[] };
  currency_code?: string | null;
}) {
  return apiFetch<{ draft: PosDraft }>('/api/v1/pos/draft', {
    method: 'PUT',
    body: JSON.stringify(input),
  });
}

/** Throw this till's draft away. One of the three ways a draft may die. */
export function discardPosDraft(reason?: string | null) {
  return apiFetch<{ discarded: boolean; till_id: string }>('/api/v1/pos/draft', {
    method: 'DELETE',
    body: JSON.stringify({ reason: reason?.trim() || null }),
  });
}

// ---- Opening balances (20261218000200: draft until approved, then locked) ----

export type OpeningStateName =
  | 'none'
  | 'draft'
  | 'approved'
  | 'locked'
  | 'predates_approval'
  | 'reversed';

/**
 * The five sides plan 5.14 names (migration 20261230000900 widened the constraint):
 * the two that name a party and post to its ledger, and the three the branch states
 * about itself - cash, stock and capital - which post nothing.
 */
export type OpeningSideName = 'customer' | 'supplier' | 'cash' | 'stock' | 'capital';

export interface OpeningSideState {
  side: OpeningSideName;
  state: OpeningStateName;
  id: string | null;
  version: number | null;
  currency_code: string | null;
  total_amount: string | null;
  note: string | null;
  posted_total: string;
  posted_rows: number;
  approved_by: string | null;
  /** Who signed it, in words: the screen renders this and never the id above. */
  approved_by_name: string | null;
  approved_at: string | null;
  self_approved: boolean;
  locked: boolean;
  switch_date: string | null;
  reversal_reason: string | null;
  reversed_at: string | null;
  /** What the tree computes for this side (stock at batch cost). Null where it has no figure. */
  operational_total: string | null;
  /** The recorded figure minus the computed one. Null when there is nothing to compare against. */
  difference: string | null;
}

export interface OpeningStateResponse {
  branch_id: string;
  sides: OpeningSideState[];
}

export function getOpeningState(branchId: string) {
  return apiFetch<OpeningStateResponse>(
    `/api/v1/inventory/opening?branch_id=${encodeURIComponent(branchId)}`,
  );
}

export function saveOpeningDraft(input: {
  branch_id: string;
  side: OpeningSideName;
  switch_date: string;
  currency_code: string;
  note?: string | null;
  /** Null on the operational sides: cash, stock and capital name no party (5.14). */
  lines: { party_id: string | null; amount: string }[];
}) {
  return apiFetch<OpeningSideState>('/api/v1/inventory/opening/draft', {
    method: 'POST',
    body: JSON.stringify({ ...input, note: input.note?.trim() || null }),
  });
}

export function approveOpening(balanceId: string) {
  return apiFetch<OpeningSideState>(`/api/v1/inventory/opening/${balanceId}/approve`, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

/** Correct an approved balance as a document: both rows stay in the ledger. */
export function reverseOpening(balanceId: string, reason: string) {
  return apiFetch<OpeningSideState>(`/api/v1/inventory/opening/${balanceId}/reverse`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

// ---- Purchase returns (20261218000300): stock back, payable down) ----

export type PurchaseReturnStatus = 'draft' | 'posted' | 'cancelled';

export interface PurchaseReturnLineInfo {
  id: string;
  medication_id: string;
  batch_id: string;
  quantity: string;
  unit_cost: string;
  amount: string;
}

export interface PurchaseReturnInfo {
  id: string;
  branch_id: string;
  supplier_id: string;
  purchase_order_id: string | null;
  status: PurchaseReturnStatus;
  return_date: string;
  reason: string | null;
  currency_code: string;
  total_amount: string;
  posted_at: string | null;
  cancel_reason: string | null;
  lines: PurchaseReturnLineInfo[];
}

export interface PurchaseReturnSummary {
  id: string;
  supplier_id: string;
  status: PurchaseReturnStatus;
  return_date: string;
  total_amount: string;
  currency_code: string;
}

export function listPurchaseReturns(
  branchId: string,
  opts: { supplierId?: string; status?: PurchaseReturnStatus } = {},
) {
  const params = new URLSearchParams({ branch_id: branchId });
  if (opts.supplierId) params.set('supplier_id', opts.supplierId);
  if (opts.status) params.set('status', opts.status);
  return apiFetch<{ count: number; returns: PurchaseReturnSummary[] }>(
    `/api/v1/purchases/returns?${params.toString()}`,
  );
}

export function getPurchaseReturn(returnId: string) {
  return apiFetch<PurchaseReturnInfo>(`/api/v1/purchases/returns/${returnId}`);
}

export function createPurchaseReturn(input: {
  branch_id: string;
  supplier_id: string;
  return_date: string;
  reason?: string | null;
  purchase_order_id?: string | null;
  lines: { batch_id: string; quantity: string; reason?: string | null }[];
}) {
  return apiFetch<PurchaseReturnInfo>('/api/v1/purchases/returns', {
    method: 'POST',
    body: JSON.stringify({ ...input, reason: input.reason?.trim() || null }),
  });
}

export function postPurchaseReturn(returnId: string) {
  return apiFetch<PurchaseReturnInfo>(`/api/v1/purchases/returns/${returnId}/post`, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

export function cancelPurchaseReturn(returnId: string, reason: string) {
  return apiFetch<PurchaseReturnInfo>(`/api/v1/purchases/returns/${returnId}/cancel`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

/** Tamper recovery (20261218000400): is the device flagged, and is the clock holding it. */
export interface LicenseTamperState {
  tampered: boolean;
  waiting_until: string | null;
  cleared_at: string | null;
  reason: string | null;
  /** Why the flag stands, in the same words a refused clear uses - so the screen can say it on load. */
  cause?: string | null;
  stores?: string[];
  first_bad_seq?: number | null;
  failure?: string | null;
  claimed_head_seq?: number | null;
  db_head_seq?: number | null;
  can_accept?: boolean | null;
}

export function getLicenseTamper() {
  return apiFetch<LicenseTamperState>('/api/v1/license/tamper');
}

/**
 * Clear the tamper flag. Deliberate by design: it needs the caller's own password and
 * a written reason, and the server refuses while the clock is behind the high-water
 * mark - the refusal carries `waiting_until` so the screen can say what it waits for.
 */
export function clearLicenseTamper(input: { password: string; reason: string }) {
  return apiFetch<{
    cleared: boolean;
    cleared_at: string;
    cleared_by: string;
    reason: string;
    status: string;
  }>('/api/v1/license/tamper/clear', {
    method: 'POST',
    body: JSON.stringify({ password: input.password, reason: input.reason.trim() }),
  });
}

/**
 * WHAT A REFUSAL CARRIES, and why the screen reads it instead of working it out.
 *
 * Clearing can now be refused because a cause still stands, and the refusal names the cause with
 * the numbers the server measured. The screen shows those numbers and asks for them back; if it
 * recomputed them, what a person confirms and what the server checks could differ, and the act
 * would be accepting something other than what was on the screen.
 *
 * The numbers are read as unknown here because the contract is the server's: a field that is
 * absent must render as absent, not as zero.
 */
/**
 * THE KIND OF FAILURE, not its address. The API answers an unexpected error with a failure class -
 * connection, credential, permission, migration, unclassified - so a pharmacy whose first install
 * fails can read what sort of failure it is instead of sending an incident id and waiting.
 *
 * The class is all this reads. A host, port or connection string is never rendered: a DSN can carry
 * a password, and a screen is not a log.
 */
export type FailureClass =
  | 'connection'
  | 'credential'
  | 'permission'
  | 'migration'
  | 'unclassified';

export interface FailureFacts {
  failureClass: FailureClass;
  incidentId: string | null;
}

const FAILURE_CLASSES: FailureClass[] = [
  'connection',
  'credential',
  'permission',
  'migration',
  'unclassified',
];

/** Read `details.failure_class` and `details.incident_id`; absent or unknown reads as null. */
export function readFailure(details: unknown): FailureFacts | null {
  const d = (details && typeof details === 'object' ? details : {}) as Record<string, unknown>;
  const raw = typeof d.failure_class === 'string' ? d.failure_class : '';
  if (!FAILURE_CLASSES.includes(raw as FailureClass)) return null;
  const incident =
    typeof d.incident_id === 'string' && d.incident_id.trim() !== '' ? d.incident_id : null;
  return { failureClass: raw as FailureClass, incidentId: incident };
}

/**
 * A LICENCE SIGNED BY A KEY THIS BUILD DOES NOT KNOW, read as facts.
 *
 * The activation screen has to say the file is fine and name the release that reads it, in the user's own
 * language. That sentence cannot be built from the English message the API sends, so the envelope carries
 * the two values it needs and this reads them. Absent or malformed reads as null: a screen that cannot
 * name the key still has the generic sentence, which is wrong but not invented.
 */
export interface UnknownKidFacts {
  kid: string;
  readableFromVersion: string | null;
}

export function readUnknownKid(details: unknown): UnknownKidFacts | null {
  const d = (details && typeof details === 'object' ? details : {}) as Record<string, unknown>;
  if (d.reason !== 'unknown_kid') return null;
  const kid = typeof d.kid === 'string' ? d.kid.trim() : '';
  const readable =
    typeof d.readable_from_version === 'string' && d.readable_from_version.trim() !== ''
      ? d.readable_from_version.trim()
      : null;
  return { kid, readableFromVersion: readable };
}

export type TamperCause =
  | 'chain_damaged'
  | 'store_ahead'
  | 'store_corrupt'
  | 'clock_behind'
  // Found by check:cause-arms, not by a person: the API raises these two and the screen had no arm,
  // so a device that cannot reach its clock key, or whose history cannot be read, fell through to the
  // unknown sentence - which says nothing about the one thing that is true, that nothing was cleared.
  | 'key_unavailable'
  | 'chain_unreadable'
  // THE MIRROR THAT DOES NOT CARRY THIS DEVICE'S SIGNATURE. Found by check:cause-arms after the two
  // above: the API raises it (licensing/recovery.py:594) when the high-water mirror's signature is
  // not this device's, and the screen had no arm - so the one case that is not a restore at all, and
  // needs a recovery licence, fell through to the sentence that says nothing.
  | 'mirror_forged'
  // A MIRROR THAT IS GONE AND HAS NO REMAINING COPY TO VOUCH FOR IT (2026-12-26). Not a damaged
  // record: the chain verified and nothing was forged. What is lost is the device's own copy of
  // when it last ran, so the sentence says that and the act is a manager's clear, not an acceptance.
  | 'store_missing'
  | 'unknown';

export interface TamperRefusal {
  cause: TamperCause;
  /** True only when the server offers an acceptance step for this cause. */
  can_accept: boolean;
  /** Chain case: the entry number the refusal showed, typed back to accept. */
  first_bad_seq: number | null;
  /** Chain case: what verification said at that entry, shown verbatim. */
  failure: string | null;
  /** Store case: the stores that are ahead of the restored chain. */
  stores: string[];
  /** Store case: the head the store claims, typed back to accept. */
  claimed_head_seq: number | null;
  /** Store case: the head the restored chain has. */
  db_head_seq: number | null;
  /** Clock case: the instant the clearance waits for. */
  waiting_until: string | null;
}

const asNumber = (v: unknown): number | null => {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))) return Number(v);
  return null;
};

const asString = (v: unknown): string | null =>
  typeof v === 'string' && v.trim() !== '' ? v : null;

/**
 * THE SERVER'S CAUSE NAMES, IN THE SCREEN'S WORDS.
 *
 * They did not match, and the mismatch was not cosmetic: the API raises `chain` and
 * `store_ahead_of_chain` (licensing/recovery.py), the screen knew `chain_damaged` and `store_ahead`,
 * and `asCause` turned both of the server's into 'unknown'. A damaged chain therefore rendered the
 * STORE acceptance panel, with an empty "—" where the store's claimed head belongs, and offered the
 * wrong acceptance. Two of the four causes drew the wrong act, which on this screen means a person
 * typing a number into a form that will refuse it.
 *
 * Both spellings are accepted: the API's is what arrives, the screen's is what the panels switch on.
 */
const CAUSE_ALIASES: Record<string, TamperCause> = {
  chain: 'chain_damaged',
  chain_damaged: 'chain_damaged',
  store_ahead_of_chain: 'store_ahead',
  store_ahead: 'store_ahead',
  store_corrupt: 'store_corrupt',
  clock_behind: 'clock_behind',
  key_unavailable: 'key_unavailable',
  chain_unreadable: 'chain_unreadable',
  mirror_forged: 'mirror_forged',
  store_wiped: 'store_missing',
  store_missing: 'store_missing',
};

const asCause = (v: unknown): TamperCause => {
  const raw = typeof v === 'string' ? v : '';
  return CAUSE_ALIASES[raw] ?? 'unknown';
};

/** Read a refusal's details into the shape the screen renders. Unknown fields stay absent. */
export function readTamperRefusal(details: unknown): TamperRefusal {
  const d = (details && typeof details === 'object' ? details : {}) as Record<string, unknown>;
  const storesRaw = d.stores;
  return {
    cause: asCause(d.cause),
    can_accept: d.can_accept === true,
    first_bad_seq: asNumber(d.first_bad_seq),
    failure: asString(d.failure),
    stores: Array.isArray(storesRaw)
      ? storesRaw.filter((x): x is string => typeof x === 'string')
      : [],
    claimed_head_seq: asNumber(d.claimed_head_seq),
    db_head_seq: asNumber(d.db_head_seq),
    waiting_until: asString(d.waiting_until),
  };
}

/**
 * ACCEPTING DAMAGED OR RESTORED HISTORY is a second, separate act - not a way past a refusal.
 * Each carries its own confirmation of what is being accepted, typed back, with the caller's
 * password and a written reason, and each writes its own audit row.
 */
export function acceptDamagedHistory(input: {
  password: string;
  reason: string;
  confirmFirstBadSeq: number;
}) {
  return apiFetch<{
    accepted: boolean;
    verified_from_seq: number | null;
    accepted_at: string | null;
    status: string;
  }>('/api/v1/license/tamper/accept-damaged-history', {
    method: 'POST',
    body: JSON.stringify({
      password: input.password,
      reason: input.reason.trim(),
      confirm_first_bad_seq: input.confirmFirstBadSeq,
    }),
  });
}

export function acceptRestoredHistory(input: {
  password: string;
  reason: string;
  confirmStoreHeadSeq: number;
}) {
  return apiFetch<{
    accepted: boolean;
    accepted_at: string | null;
    status: string;
  }>('/api/v1/license/tamper/accept-restored-history', {
    method: 'POST',
    body: JSON.stringify({
      password: input.password,
      reason: input.reason.trim(),
      confirm_store_head_seq: input.confirmStoreHeadSeq,
    }),
  });
}

// ---- Carried across the fold: symbols this branch had and the settings line did not.

export interface InvoiceSummary {
  id: string;
  invoice_number: string;
  created_at: string;
  total: string;
  currency_code: string;
  status: string;
  customer_name: string | null;
}

export interface LicenseClearance {
  at: string;
  by_username: string | null;
  by_user_id: string | null;
  reason: string | null;
  previous_status: string | null;
}

export interface PosStockLedgerRow {
  medication_id: string;
  on_hand: string;
}

export interface ShelfImportReject {
  row: number;
  key: string | null;
  shelf: string | null;
  code: string;
  reason: string;
}

export interface ShelfImportResult {
  branch_id: string;
  dry_run: boolean;
  total: number;
  applied: number;
  rows: ShelfImportRow[];
  valid_count: number;
  valid: ShelfImportRow[];
  rejected: ShelfImportReject[];
}

export interface ShelfImportRow {
  row: number;
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  shelf: string;
}

export function getLicenseClearances() {
  return apiFetch<{ hwid: string | null; count: number; clearances: LicenseClearance[] }>(
    '/api/v1/license/tamper/history',
  );
}

export function importShelfLocations(file: File, branchId: string, dryRun: boolean) {
  const form = new FormData();
  form.set('branch_id', branchId);
  form.set('dry_run', String(dryRun));
  form.set('file', file);
  return apiFetch<ShelfImportResult>('/api/v1/inventory/shelf-import', {
    method: 'POST',
    body: form,
  });
}

export function listInvoices(branchId: string, opts: { number?: string; limit?: number } = {}) {
  const params = new URLSearchParams({ branch_id: branchId });
  if (opts.number) params.set('number', opts.number);
  if (opts.limit) params.set('limit', String(opts.limit));
  return apiFetch<InvoiceSummary[]>(`/api/v1/pos/invoices?${params.toString()}`);
}

export function reissueEreceipt(rowId: string, body: { password: string; reason: string }) {
  return apiFetch<EReceiptRow & { replaces_uuid: string; old_row_kept: boolean }>(
    `/api/v1/compliance/ereceipts/${rowId}/reissue`,
    { method: 'POST', body: JSON.stringify(body) },
  );
}

/** The other repair: a receipt the authority REFUSED at submission is corrected and sent again.
 *
 * It is not a re-issue. The authority holds nothing that refers to a refused document, so the
 * corrected one takes the refused one's place in the device chain (`requeued_in_place`) instead of
 * being appended after it, and the document names no earlier uuid.
 */
export function repairEreceipt(rowId: string, body: { password: string; reason: string }) {
  return apiFetch<EReceiptRow & { supersedes_uuid: string; requeued_in_place: boolean }>(
    `/api/v1/compliance/ereceipts/${rowId}/repair`,
    { method: 'POST', body: JSON.stringify(body) },
  );
}

export function releaseBatchHold(batchId: string, quantity: string, reason: string) {
  return apiFetch<Batch>(`/api/v1/inventory/batches/${batchId}/release-hold`, {
    method: 'POST',
    body: JSON.stringify({ quantity, reason }),
  });
}

/** The person's own preferences: theme, text size, language. Not the pharmacy's settings.
 *
 * `stored: false` means nobody has chosen yet, which is a different answer from "you chose
 * system": it is what lets the screen seed the row from this device's existing values on first
 * load instead of either overwriting a real choice or never migrating the device's.
 */
export interface MyPreferences {
  theme: 'light' | 'dark' | 'system';
  font_size: 'normal' | 'large' | 'larger';
  locale: 'ar' | 'en';
  /** One of the ten measured sets in lib/accent-sets.ts. Optional on the wire, always present here. */
  accent: string;
  stored: boolean;
}

export async function getMyPreferences(): Promise<MyPreferences> {
  return apiFetch<MyPreferences>('/api/v1/me/preferences');
}

export async function putMyPreferences(
  prefs: Pick<MyPreferences, 'theme' | 'font_size' | 'locale'> & { accent?: string },
): Promise<MyPreferences> {
  return apiFetch<MyPreferences>('/api/v1/me/preferences', {
    method: 'PUT',
    body: JSON.stringify(prefs),
  });
}

// ---- The audit trail: the records section's own screen ---------------------
// Every row is one audited operation, read back with the person, the subject, the
// money and the reason the writer recorded.

export interface AuditRow {
  id: string;
  /** Position in the hash chain. Null only for a row written before the chain. */
  chain_seq: number | null;
  created_at: string | null;
  action: string;
  family: string;
  actor_username: string | null;
  actor_full_name: string | null;
  branch_id: string | null;
  branch_name: string | null;
  entity_type: string | null;
  entity_id: string | null;
  /** The thing acted on in a person's words, when the writer recorded one. Null
   *  means the row carries only the entity id. */
  entity_reference: string | null;
  /** Money, and only when a currency could be named. */
  amount: string | null;
  currency_code: string | null;
  metadata: Record<string, unknown>;
  ip_address: string | null;
}

export interface AuditFamilyCount {
  family: string;
  count: number;
}

export interface AuditSummary {
  /** Rows matching every filter on screen. */
  entries: number;
  /** Rows in the date and branch window, before the other filters. The denominator. */
  window_entries: number;
  actors: number;
  first_at: string | null;
  last_at: string | null;
  head_seq: number | null;
  families: AuditFamilyCount[];
}

export interface AuditPage {
  rows: AuditRow[];
  window: { date_from: string; date_to: string };
  total: number;
  next_cursor: number | null;
  summary: AuditSummary;
}

export interface AuditActor {
  username: string;
  full_name: string | null;
  count: number;
}

export interface AuditIntegrity {
  chain: { chain_seq: number; id: string; problem: string }[];
  anchors: { anchor_id: string; chain_seq: number; problem: string }[];
  anchor_log: string[];
  gap: {
    sealed_seq: number | null;
    head_seq: number;
    rows_unsealed: number;
    seal_age_minutes: number | null;
  };
  intact: boolean;
}

export function listAuditLog(opts: {
  dateFrom: string;
  dateTo: string;
  branchId?: string;
  actor?: string;
  family?: string;
  q?: string;
  seq?: number;
  sort?: string;
  cursor?: number;
  limit?: number;
}) {
  const params = new URLSearchParams({ date_from: opts.dateFrom, date_to: opts.dateTo });
  if (opts.branchId) params.set('branch_id', opts.branchId);
  if (opts.actor) params.set('actor', opts.actor);
  if (opts.family) params.set('family', opts.family);
  if (opts.q) params.set('q', opts.q);
  if (opts.seq) params.set('seq', String(opts.seq));
  if (opts.sort) params.set('sort', opts.sort);
  if (opts.cursor) params.set('cursor', String(opts.cursor));
  if (opts.limit) params.set('limit', String(opts.limit));
  return apiFetch<AuditPage>(`/api/v1/audit/log?${params.toString()}`);
}

/**
 * Record that the trail was exported. The file is built on the screen; the EVENT is written
 * by the chain service, because a copy of the ledger that leaves no trace is the one gap a
 * compliance reader finds first. The call returns the entry's position so the file can name
 * the entry that records it.
 */
export function recordAuditExport(body: {
  date_from: string;
  date_to: string;
  branch_id?: string;
  actor?: string;
  family?: string;
  q?: string;
  seq?: number;
  sort?: string;
  rows: number;
  format?: string;
}) {
  return apiFetch<{ entry_id: string; chain_seq: number | null; recorded: boolean }>(
    '/api/v1/audit/log/export',
    {
      method: 'POST',
      body: JSON.stringify(body),
    },
  );
}

/**
 * Where the export's own entry sits in the chain. The position does not exist until the writing
 * transaction commits, so it is a second read and never a value the writer could have returned.
 * A failure here costs the file its locator, not the export.
 */
export function auditEntryPosition(entryId: string) {
  return apiFetch<{ chain_seq: number | null }>(`/api/v1/audit/entry/${entryId}`);
}

export function listAuditActors(opts: { dateFrom: string; dateTo: string; branchId?: string }) {
  const params = new URLSearchParams({ date_from: opts.dateFrom, date_to: opts.dateTo });
  if (opts.branchId) params.set('branch_id', opts.branchId);
  return apiFetch<AuditActor[]>(`/api/v1/audit/actors?${params.toString()}`);
}

export function checkAuditIntegrity() {
  return apiFetch<AuditIntegrity>('/api/v1/audit/integrity');
}

// ------------------------------ analytics (phase 6) ------------------------------

/** A figure and the drill that opens it: the endpoint, and the filters that list its rows. */
export interface AnalyticsDrill {
  kind: string;
  endpoint: string;
  params: Record<string, string>;
}

export interface AnalyticsFigure {
  value: string | number;
  drill: AnalyticsDrill;
}

export interface AnalyticsMethodBucket {
  method: string;
  count: number;
  total: string;
}

export interface AnalyticsExecutive {
  branch_id: string;
  date_from: string;
  date_to: string;
  basis: string;
  figures: Record<string, AnalyticsFigure>;
  tender_mix: AnalyticsMethodBucket[];
  collections_by_method: AnalyticsMethodBucket[];
  employees: Array<{
    employee_id: string | null;
    name: string | null;
    invoice_count: number;
    gross_sales: string;
    drill: AnalyticsDrill;
  }>;
  customers: { buying_customers: number; average_ticket: string };
  inventory: { skus: number; out_of_stock: number; low_stock: number };
}

export interface AnalyticsEmployeeRow {
  employee_id: string | null;
  name: string | null;
  invoice_count: number;
  gross_sales: string;
  average_sale: string;
  discount_total: string;
  return_count: number;
  returns_total: string;
  collection_count: number;
  collections_total: string;
  cancelled_count: number;
  cancelled_total: string;
  drill: AnalyticsDrill;
}

export interface AnalyticsEmployees {
  date_from: string;
  date_to: string;
  totals: {
    gross_sales: string;
    returns_total: string;
    collections_total: string;
    invoice_count: number;
  };
  employees: AnalyticsEmployeeRow[];
}

export interface AnalyticsReturns {
  date_from: string;
  date_to: string;
  figures: Record<string, AnalyticsFigure>;
  summary: {
    return_count: number;
    return_value: string;
    exchange_credit: string;
    exchange_count: number;
    exchange_return_value: string;
    exchange_new_value: string;
  };
  by_refund_method: AnalyticsMethodBucket[];
  /** Who performed the return (`created_by`). Money the customer got back is `refund_paid`:
   *  `total` is the credit, part of which an exchange may have absorbed instead of cash. */
  by_executor: AnalyticsReturnsEmployee[];
  /** Who authorized a SEPARATE approval (`approved_by`). Returns the performer's own
   *  `sales.return` covered carry no approver and are counted in `self_authorized`. */
  by_approver: AnalyticsReturnsEmployee[];
  self_authorized: { count: number; total: string; refund_paid: string };
  top_products_by_value: AnalyticsReturnsProduct[];
  top_products_by_count: AnalyticsReturnsProduct[];
  by_reason: Array<{ reason: string; count: number; total: string }>;
  by_condition: Array<{ condition: string; count: number; qty_smallest: string }>;
  /** Named, not silent: voided credit notes are soft-deleted rows the figures leave out. */
  excluded: { voided_count: number; voided_value: string };
}

export interface AnalyticsReturnsEmployee {
  employee_id: string | null;
  name: string | null;
  count: number;
  total: string;
  refund_paid: string;
  drill: AnalyticsDrill;
}

export interface AnalyticsReturnsProduct {
  medication_id: string;
  name: string;
  name_ar: string | null;
  /** Return lines carrying this product - the ranking that matters for "stop stocking it". */
  count: number;
  qty_smallest: string;
  value: string;
  /** The dominant STATED reason on the returns that carried it, with its own count, and the
   *  lines whose return recorded no reason. Never one reason presented as if it were all. */
  reason: string | null;
  reason_count: number;
  reason_unstated: number;
}

export interface AnalyticsDebts {
  as_of: string;
  date_from: string;
  date_to: string;
  allocation: string;
  totals: {
    outstanding: string;
    overdue: string;
    buckets: Record<string, string>;
    debtor_count: number;
    open_count: number;
    partial_count: number;
    settled_count: number;
    collections_total: string;
  };
  collections_by_method: AnalyticsMethodBucket[];
  customers: Array<{
    customer_id: string;
    name: string | null;
    phone: string | null;
    credit_total: string;
    settled_total: string;
    outstanding: string;
    status: 'open' | 'partial' | 'settled';
    oldest_open_day: string | null;
    age_days: number | null;
    buckets: Record<string, string>;
  }>;
}

export interface AnalyticsInvoiceOperation {
  id: string;
  invoice_number: string;
  business_day: string;
  created_at: string;
  total: string;
  discount_amount: string;
  status: string;
  payment_method: string;
  customer_id: string | null;
  customer_name: string | null;
  employee_id: string | null;
  employee_name: string | null;
  cash_session_id: string | null;
  return_count: number;
  returned_total: string;
}

export interface AnalyticsInvoiceOperations {
  date_from: string;
  date_to: string;
  filters: Record<string, string | null>;
  totals: {
    invoice_count: number;
    gross_sales: string;
    discount_total: string;
    cancelled_count: number;
    refunds_total: string;
    net_sales: string;
  };
  pagination: { skip: number; limit: number; total: number };
  operations: AnalyticsInvoiceOperation[];
}

export interface AnalyticsReturnOperation {
  id: string;
  return_number: string;
  business_day: string;
  invoice_id: string;
  invoice_number: string;
  total: string;
  refund_method: string;
  reason: string | null;
  employee_id: string | null;
  employee_name: string | null;
  customer_id: string | null;
  customer_name: string | null;
  exchange_invoice_id: string | null;
  exchange_invoice_number: string | null;
}

export interface AnalyticsReturnOperations {
  totals: { return_count: number; return_value: string };
  pagination: { skip: number; limit: number; total: number };
  operations: AnalyticsReturnOperation[];
}

export interface AnalyticsLedgerOperation {
  id: string;
  business_day: string;
  entry_type: string;
  amount: string;
  method: string | null;
  customer_id: string;
  customer_name: string | null;
  invoice_id: string | null;
  invoice_number: string | null;
  return_id: string | null;
  employee_id: string | null;
  employee_name: string | null;
  note: string | null;
}

export interface AnalyticsLedgerOperations {
  totals: { entry_count: number; amount_total: string; collected_total: string };
  pagination: { skip: number; limit: number; total: number };
  operations: AnalyticsLedgerOperation[];
}

export interface AnalyticsInvoiceDetail {
  id: string;
  invoice_number: string;
  business_day: string;
  created_at: string;
  status: string;
  subtotal: string;
  discount_amount: string;
  tax_amount: string;
  total: string;
  payment_method: string;
  customer: { id: string; name: string | null; phone: string | null } | null;
  employee: { id: string | null; name: string | null };
  cash_session_id: string | null;
  lines: Array<{
    id: string;
    medication_id: string;
    name: string;
    name_ar: string | null;
    qty_smallest: string;
    unit_price: string;
    line_total: string;
    tax_amount: string;
    unit_cost: string;
    line_no: number | null;
  }>;
  tenders: Array<{
    method: string;
    amount: string;
    reference: string | null;
    cash_session_id: string | null;
  }>;
  returns: Array<{
    id: string;
    return_number: string;
    business_day: string;
    total: string;
    refund_method: string;
    reason: string | null;
    employee_id: string | null;
    employee_name: string | null;
    exchange_invoice_id: string | null;
    exchange_invoice_number: string | null;
  }>;
}

export type AnalyticsReportKey = 'executive' | 'employees' | 'returns';

export function getAnalyticsExecutive(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
  });
  return apiFetch<AnalyticsExecutive>(`/api/v1/reports/analytics/executive?${params.toString()}`);
}

export function getAnalyticsEmployees(opts: {
  branchId: string;
  dateFrom: string;
  dateTo: string;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
  });
  return apiFetch<AnalyticsEmployees>(`/api/v1/reports/analytics/employees?${params.toString()}`);
}

export function getAnalyticsReturns(opts: { branchId: string; dateFrom: string; dateTo: string }) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
  });
  return apiFetch<AnalyticsReturns>(`/api/v1/reports/analytics/returns?${params.toString()}`);
}

export function getAnalyticsDebts(opts: {
  branchId: string;
  asOf: string;
  dateFrom: string;
  dateTo: string;
}) {
  const params = new URLSearchParams({
    branch_id: opts.branchId,
    as_of: opts.asOf,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
  });
  return apiFetch<AnalyticsDebts>(`/api/v1/reports/analytics/debts?${params.toString()}`);
}

/**
 * The operations behind a figure, one function per kind.
 *
 * `drill.params` is put on the wire as it came from the API, so a drill opens exactly the set the
 * figure counted - the screen never rebuilds the filter.
 *
 * THREE FUNCTIONS, NOT ONE UNION, ON PURPOSE. A single function returning
 * `A | B | C` cannot be narrowed at the call site without a cast, and a cast is how an invoice
 * figure's totals get read as a credit note's. Each endpoint answers one shape, so each shape gets
 * its own reader, and the caller narrows on `drill.kind` - the discriminant the API already sends.
 */
export function getInvoiceOperations(drill: AnalyticsDrill) {
  const params = new URLSearchParams(drill.params);
  return apiFetch<AnalyticsInvoiceOperations>(`${drill.endpoint}?${params.toString()}`);
}

export function getReturnOperations(drill: AnalyticsDrill) {
  const params = new URLSearchParams(drill.params);
  return apiFetch<AnalyticsReturnOperations>(`${drill.endpoint}?${params.toString()}`);
}

export function getLedgerOperations(drill: AnalyticsDrill) {
  const params = new URLSearchParams(drill.params);
  return apiFetch<AnalyticsLedgerOperations>(`${drill.endpoint}?${params.toString()}`);
}

export function getAnalyticsInvoiceDetail(invoiceId: string) {
  return apiFetch<AnalyticsInvoiceDetail>(`/api/v1/reports/analytics/invoices/${invoiceId}`);
}

export function analyticsExportUrl(opts: {
  report: AnalyticsReportKey;
  branchId: string;
  dateFrom: string;
  dateTo: string;
  format?: 'csv' | 'xlsx';
}) {
  const params = new URLSearchParams({
    report: opts.report,
    branch_id: opts.branchId,
    date_from: opts.dateFrom,
    date_to: opts.dateTo,
    format: opts.format ?? 'csv',
  });
  return `/api/v1/reports/analytics/${opts.report}/export?${params.toString()}`;
}

// ------------------------------- subject rights (PDPL) -------------------------------
//
// NINE ROUTES EXISTED AND NO SCREEN CONSUMED ONE OF THEM (plan 4.1). These are the calls the two
// screens are built on, kept in one place so the screens hold no URL of their own.
//
// The ERASURE SCREEN IS BUILT AROUND `getErasurePreview`, not around a confirm dialog: 4.3's whole
// value is that the person sees what survives - the invoices that stay, the allergy warning that
// stays without a name - BEFORE the button is pressed. A preview that is read after the fact is a
// receipt for something already done.

export interface PrivacyRetentionRow {
  code: string;
  data_class: string;
  description?: string;
  retention_days: number | null;
  basis: string | null;
  legal_question: string | null;
  enforced?: boolean;
  enforced_by?: string | null;
  due_now?: number;
  last_run_at?: string | null;
  last_purged?: number | null;
  ends_at?: string | null;
  /** On the erasure preview/event: how many rows of this class still point at the person. */
  rows?: number;
  retention_until?: string | null;
}

export interface ErasurePreview {
  subject_token: string;
  already_erased: boolean;
  anonymised_at: string | null;
  will_scrub: { field: string; present: boolean }[];
  will_keep: PrivacyRetentionRow[];
  accounts_closed: number;
  clinical_flags: {
    kept_as_warning: number;
    detail_cleared: number;
    marker: Record<string, string>;
  };
  legal_basis: string | null;
  legal_question: string | null;
  retention_until: string | null;
  as_of: string;
}

export interface ErasureResult {
  subject_id: string;
  subject_token: string;
  request_id: string;
  event_id: string;
  performed_at: string | null;
  identifiers_scrubbed: Record<string, unknown>;
  retained: PrivacyRetentionRow[];
  legal_basis: string | null;
  legal_question: string | null;
  retention_until: string | null;
}

export interface ErasureHistory {
  requests: {
    id: string;
    received_at: string;
    channel: string;
    reference: string | null;
    note: string | null;
    status: string;
    completed_at: string | null;
  }[];
  events: {
    id: string;
    request_id: string;
    subject_token: string;
    performed_at: string;
    performed_by: string | null;
    identifiers_scrubbed: Record<string, unknown>;
    retained: PrivacyRetentionRow[];
    legal_basis: string | null;
    legal_question: string | null;
    retention_until: string | null;
  }[];
}

export interface SubjectConsentRow {
  id: string;
  purpose: 'processing' | 'marketing';
  notice_code: string;
  notice_version: number;
  granted_at: string;
  granted_via: string;
  recorded_by: string | null;
  evidence_ref: string | null;
  withdrawn_at: string | null;
  withdrawal_reason: string | null;
  live: boolean;
}

export interface PrivacyNotice {
  code: string;
  version: number;
  summary: string;
  body_ar: string;
  body_en: string;
  effective_from: string;
}

export function getErasurePreview(subjectId: string) {
  return apiFetch<ErasurePreview>(`/api/v1/subjects/${subjectId}/erasure/preview`);
}

export function eraseSubject(
  subjectId: string,
  body: {
    channel: 'in_person' | 'phone' | 'written' | 'email' | 'app';
    reference?: string | null;
    note?: string | null;
  },
) {
  return apiFetch<ErasureResult>(`/api/v1/subjects/${subjectId}/erasure`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function getErasureHistory(subjectId: string) {
  return apiFetch<ErasureHistory>(`/api/v1/subjects/${subjectId}/erasure`);
}

/**
 * The access export leaves as a FILE, not as the JSON envelope: a pharmacist hands it to a person.
 * `format=csv` is what the screen offers to print; `json` is what an automated request gets.
 */
export function subjectAccessExportUrl(subjectId: string, format: 'json' | 'csv' = 'csv') {
  return `/api/v1/subjects/${subjectId}/access-export?format=${format}`;
}

export function listSubjectConsents(subjectId: string) {
  return apiFetch<SubjectConsentRow[]>(`/api/v1/subjects/${subjectId}/consents`);
}

export function recordSubjectConsent(
  subjectId: string,
  body: {
    purpose: 'processing' | 'marketing';
    notice_code: string;
    notice_version: number;
    granted_via: 'counter' | 'phone' | 'written' | 'app';
    evidence_ref?: string | null;
  },
) {
  return apiFetch<Record<string, unknown>>(`/api/v1/subjects/${subjectId}/consents`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function withdrawSubjectConsent(
  subjectId: string,
  purpose: 'processing' | 'marketing',
  reason: string,
) {
  return apiFetch<Record<string, unknown>>(
    `/api/v1/subjects/${subjectId}/consents/${purpose}/withdraw`,
    { method: 'POST', body: JSON.stringify({ reason }) },
  );
}

export function listPrivacyNotices() {
  return apiFetch<PrivacyNotice[]>('/api/v1/privacy/notices');
}

export function getRetentionStatus() {
  return apiFetch<{ rules: PrivacyRetentionRow[]; as_of: string }>('/api/v1/privacy/retention');
}

export function runRetentionSweep() {
  return apiFetch<Record<string, unknown>>('/api/v1/privacy/retention/run', { method: 'POST' });
}
