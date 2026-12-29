// The tills fixture has to agree with itself.
//
// The screen leads with a state word and a count ("active of total") above a list of counters.
// A count that disagrees with the rows under it is one screen telling two stories, and the only
// instrument that catches it is an assertion: both numbers look right on their own.
import { describe, expect, it } from 'vitest';

import { fixtures } from '../../harness/fixtures';

type Row = {
  id: string;
  is_active: boolean;
  client_address: string;
  printer: { client_address: string } | null;
};

type Status = {
  data: {
    tills: Row[];
    counts: { total: number; active: number };
    registry: { admits: string[] };
    config: { admits: string[] | null; mode: string };
    divergence: { state: string };
  };
};

const status = (fixtures['/api/v1/tills/status'] as unknown as Status).data;

describe('tills status fixture', () => {
  it('has counters to list', () => {
    expect(status.tills.length).toBeGreaterThan(1);
  });

  it('the count equals the list under it', () => {
    expect(status.counts.total).toBe(status.tills.length);
    expect(status.counts.active).toBe(status.tills.filter((t) => t.is_active).length);
  });

  it('the allowlist agrees with the registry, so the fixture is not already diverged', () => {
    expect(status.divergence.state).toBe('in_sync');
    expect(new Set(status.config.admits ?? [])).toEqual(new Set(status.registry.admits));
  });

  it('one printer follows a renumbered counter, which is the case the row comment describes', () => {
    // Kept deliberately: the screen renders a specific state for "the printer row carries a
    // different address from its till", and a fixture where every row agrees never shows it.
    const diverged = status.tills.filter(
      (t) => t.printer && t.printer.client_address !== t.client_address,
    );
    expect(diverged.length).toBe(1);
  });
});
