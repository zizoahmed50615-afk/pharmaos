/**
 * The retry key: minted once, sent everywhere, and stable across a retry.
 *
 * The defect behind these tests: createReturn() and parkSale() sent a JSON body and
 * no `Idempotency-Key`, the server answered 400 E-IDM-001, and the screen told the
 * cashier the refund or the park had worked. So there are two things to prove here:
 * the key's semantics (same content, same key; new content, new key; cleared on
 * success) and the fact that apiFetch actually puts it on the wire for every
 * mutating request, including the ones whose callers know nothing about keys.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { apiFetch } from './api';
import {
  clearAllIdempotencyKeys,
  clearIdempotencyKey,
  IDEMPOTENCY_KEY_TTL_MS,
  idempotencyKeyFor,
} from './idempotency';

const newId = () => crypto.randomUUID();

beforeEach(() => {
  clearAllIdempotencyKeys();
});

afterEach(() => {
  vi.unstubAllGlobals();
  clearAllIdempotencyKeys();
});

describe('idempotencyKeyFor', () => {
  it('returns the same key for the same content, so a retry replays instead of repeating', () => {
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', 1_000, newId);
    const retry = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', 5_000, newId);
    expect(retry).toBe(first);
  });

  it('returns a new key when the content changes', () => {
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', 1_000, newId);
    const second = idempotencyKeyFor('POST /api/v1/returns', '{"a":2}', 2_000, newId);
    expect(second).not.toBe(first);
  });

  it('keeps one key per scope, so two different routes never share a retry key', () => {
    const sale = idempotencyKeyFor('POST /api/v1/pos/sale', '{"a":1}', 1_000, newId);
    const parked = idempotencyKeyFor('POST /api/v1/pos/parked', '{"a":1}', 1_000, newId);
    expect(parked).not.toBe(sale);
  });

  it('returns a new key once the held one is cleared (a successful attempt)', () => {
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', 1_000, newId);
    clearIdempotencyKey('POST /api/v1/returns');
    expect(idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', 2_000, newId)).not.toBe(first);
  });

  it('returns a new key after the TTL, so an abandoned attempt cannot swallow a real one', () => {
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', 1_000, newId);
    expect(
      idempotencyKeyFor(
        'POST /api/v1/returns',
        '{"a":1}',
        1_000 + IDEMPOTENCY_KEY_TTL_MS - 1,
        newId,
      ),
    ).toBe(first);
    expect(
      idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', 1_000 + IDEMPOTENCY_KEY_TTL_MS, newId),
    ).not.toBe(first);
  });
});

/** Record every fetch call and answer with a successful envelope. */
function stubFetch(ok = true) {
  const calls: Array<{ url: string; init: RequestInit }> = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      const body = ok
        ? { success: true, data: { ok: true } }
        : { success: false, error: { code: 'E-IDM-001', message: 'nope' } };
      return new Response(JSON.stringify(body), {
        status: ok ? 200 : 400,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
  return calls;
}

const headerOf = (call: { init: RequestInit }) =>
  new Headers(call.init.headers).get('Idempotency-Key');

describe('apiFetch', () => {
  it('puts an Idempotency-Key on every mutating request without the caller asking', async () => {
    const calls = stubFetch();
    await apiFetch('/api/v1/returns', { method: 'POST', body: JSON.stringify({ a: 1 }) });
    expect(headerOf(calls[0]!)).toMatch(/^[0-9a-f-]{36}$/);
  });

  it('does not put one on a read', async () => {
    const calls = stubFetch();
    await apiFetch('/api/v1/pos/stock?branch_id=b1');
    expect(headerOf(calls[0]!)).toBeNull();
  });

  it('sends the same key twice for two identical calls that both failed, so a retry replays', async () => {
    const calls = stubFetch(false);
    await expect(
      apiFetch('/api/v1/returns', { method: 'POST', body: '{"a":1}' }),
    ).rejects.toThrow();
    await expect(
      apiFetch('/api/v1/returns', { method: 'POST', body: '{"a":1}' }),
    ).rejects.toThrow();
    expect(calls).toHaveLength(2);
    expect(headerOf(calls[1]!)).toBe(headerOf(calls[0]!));
  });

  it('sends a new key for the next identical call after one succeeded', async () => {
    const calls = stubFetch();
    await apiFetch('/api/v1/returns', { method: 'POST', body: '{"a":1}' });
    await apiFetch('/api/v1/returns', { method: 'POST', body: '{"a":1}' });
    expect(headerOf(calls[1]!)).not.toBe(headerOf(calls[0]!));
  });

  it('keeps a key the caller set itself', async () => {
    const calls = stubFetch();
    await apiFetch('/api/v1/returns', {
      method: 'POST',
      body: '{"a":1}',
      headers: { 'Idempotency-Key': 'caller-chosen-key-1' },
    });
    expect(headerOf(calls[0]!)).toBe('caller-chosen-key-1');
  });

  it('sends none for a multipart upload rather than a key that changes every attempt', async () => {
    const calls = stubFetch();
    const form = new FormData();
    form.append('file', 'x');
    await apiFetch('/api/v1/catalog/import', { method: 'POST', body: form });
    expect(headerOf(calls[0]!)).toBeNull();
  });
});
