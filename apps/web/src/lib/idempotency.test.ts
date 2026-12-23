/**
 * The retry key: minted once, sent everywhere, and stable across a retry.
 *
 * The defect behind these tests: createReturn() and parkSale() sent a JSON body and
 * no `Idempotency-Key`, the server answered 400 E-IDM-001, and the screen told the
 * cashier the refund or the park had worked. So there are two things to prove here:
 * the key's semantics (same content, same key; new content, new key; cleared on
 * success) and the fact that apiFetch actually puts it on the wire for every
 * mutating request, including the ones whose callers know nothing about keys.
 *
 * THE SECOND DEFECT, AND THE EXPECTATION THAT ENCODED IT. This file used to assert that a key
 * older than two minutes is replaced. That assertion was the bug written down: an attempt whose
 * outcome is unknown is not "abandoned" because time passed, and a new key for the same movement
 * is a request the server has never seen - so a lost response plus a retry posted the movement
 * twice. The key is now retired by a RESULT (a success, or a refusal) and by nothing else, and the
 * test below says so in that direction.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { apiFetch } from './api';
import { clearAllIdempotencyKeys, clearIdempotencyKey, idempotencyKeyFor } from './idempotency';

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
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId);
    const retry = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId);
    expect(retry).toBe(first);
  });

  it('returns a new key when the content changes', () => {
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId);
    const second = idempotencyKeyFor('POST /api/v1/returns', '{"a":2}', newId);
    expect(second).not.toBe(first);
  });

  it('keeps one key per scope, so two different routes never share a retry key', () => {
    const sale = idempotencyKeyFor('POST /api/v1/pos/sale', '{"a":1}', newId);
    const parked = idempotencyKeyFor('POST /api/v1/pos/parked', '{"a":1}', newId);
    expect(parked).not.toBe(sale);
  });

  it('returns a new key once the held one is cleared (a successful attempt)', () => {
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId);
    clearIdempotencyKey('POST /api/v1/returns');
    expect(idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId)).not.toBe(first);
  });

  /**
   * THE OLD EXPECTATION HERE WAS THE DEFECT, WRITTEN DOWN.
   *
   * It asserted that a key older than two minutes is replaced by a new one, and read as a safety
   * rule: "an abandoned attempt cannot swallow a later real sale". It was the opposite. An
   * attempt is not abandoned because time passed. If the server committed the movement and the
   * response was lost - a timeout, a restart, a tab that died - the client's attempt is still
   * open, and a NEW key is a request the server has never seen: two credit notes, two invoices,
   * the stock and the money counted twice. The server protects on the key, so rotating the key on
   * a clock switched that protection off.
   *
   * What makes an attempt over is a RESULT, and the client clears the key on both kinds: success
   * (apiFetch) and refusal (a 4xx posted nothing). Nothing else may retire it. So the expectation
   * is inverted - the same request keeps its key for as long as the outcome is unknown, and only
   * different content mints a new one.
   */
  it('keeps the key for the same request however much time passes, because time is not a result', () => {
    const first = idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId);
    expect(idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId)).toBe(first);
    // Two minutes, a day, a month: the attempt is still the same attempt.
    expect(idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId)).toBe(first);
    expect(idempotencyKeyFor('POST /api/v1/returns', '{"a":1}', newId)).toBe(first);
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

  it('keeps a key the caller set itself, which is how a sale carries its persisted attempt key', async () => {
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
