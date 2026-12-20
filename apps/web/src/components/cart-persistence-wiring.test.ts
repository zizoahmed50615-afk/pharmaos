/**
 * Wiring: the shell actually mounts the restore (plan item 4, round 4).
 *
 * A component nothing mounts restores nothing. The earlier tab rounds found
 * exactly that failure - a well-tested library with no caller - so the mount is
 * asserted here by name.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const layout = readFileSync(
  fileURLToPath(new URL('../app/(app)/layout.tsx', import.meta.url)),
  'utf8',
);

describe('cart persistence wiring', () => {
  it('restore.shell-mounts-the-bootstrap: the restore runs wherever the app runs', () => {
    expect(layout).toContain("from '@/components/cart-persistence-bootstrap'");
    expect(layout).toContain('<CartPersistenceBootstrap />');
  });

  it('restore.bootstrap-hydrates-then-subscribes: restoring is not the only thing it does', () => {
    const bootstrap = readFileSync(
      fileURLToPath(new URL('./cart-persistence-bootstrap.tsx', import.meta.url)),
      'utf8',
    );
    expect(bootstrap).toContain('hydrateCarts(storage)');
    expect(bootstrap).toContain('attachCartPersistence(storage)');
  });
});
