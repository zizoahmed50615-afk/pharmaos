import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

// The settings-scope harness signs in as six roles. Its passwords are supplied by the operator
// through the environment; a literal password in the file is a credential in the repository.
const source = readFileSync(
  fileURLToPath(new URL('../harness/check-settings-scope.mjs', import.meta.url)),
  'utf8',
);

const ROLE_ENV = [
  'PHARMAOS_HARNESS_OWNER_PASSWORD',
  'PHARMAOS_HARNESS_BRANCH_MANAGER_PASSWORD',
  'PHARMAOS_HARNESS_PHARMACIST_PASSWORD',
  'PHARMAOS_HARNESS_CASHIER_PASSWORD',
  'PHARMAOS_HARNESS_VIEWER_PASSWORD',
  'PHARMAOS_HARNESS_DATA_ENTRY_PASSWORD',
];

describe('settings-scope harness credentials', () => {
  it('reads every role password from its environment variable', () => {
    for (const name of ROLE_ENV) expect(source).toContain(name);
  });

  it('has no literal password for a role account', () => {
    expect(source).not.toMatch(/Scope-(?:Manager|Pharmacist|Cashier|Viewer|DataEntry)-2026/);
    expect(source).not.toMatch(/password\s*:\s*['"][^'"]+['"]/);
  });

  it('gives the harness password reads no fallback value', () => {
    expect(source).not.toMatch(/PHARMAOS_HARNESS_[A-Z_]+[^\n]*\?\?/);
  });
});
