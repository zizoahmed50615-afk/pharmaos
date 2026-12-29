import { fileURLToPath } from 'node:url';

import { defineConfig } from 'vitest/config';

// Unit tests plus headless component rendering (no DOM): UI behaviour is
// covered by packages/ui. The .tsx tests render real screens with
// `react-dom/server` and a mocked API, so they need the `@/` alias and the
// automatic JSX runtime that Next compiles the app with.
export default defineConfig({
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  // apps/web's tsconfig sets `jsx: preserve` (Next owns the app transform), so
  // the test transform is told which runtime to use explicitly.
  oxc: { jsx: { runtime: 'automatic' } },
  test: {
    environment: 'node',
    // The globals jsdom does not ship (ResizeObserver, matchMedia), defined once - see test/setup.ts for why the
    // stub is a no-op rather than a fake that fires.
    setupFiles: ['./test/setup.ts'],
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
  },
});
