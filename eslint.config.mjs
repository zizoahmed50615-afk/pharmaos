// Flat ESLint config (ESLint 9). Applies to JS/TS across the monorepo.
// apps/api is Python and is linted by Ruff/Black (see apps/api/pyproject.toml).
import { readFileSync } from 'node:fs';

import js from '@eslint/js';
import reactHooks from 'eslint-plugin-react-hooks';
import tseslint from 'typescript-eslint';

import { fileURLToPath } from 'node:url';

import designValues from './tools/eslint-rules/design-values.mjs';
import noStatefulRegexTest from './tools/eslint-rules/no-stateful-regex-test.mjs';

// Today's count of raw design values per file, so the rule reports only what is
// new. Generated from the rule's own output, not typed by hand; the same idiom as
// harness/icon-order.ratchet.json and it may only fall.
const rawValueBudget = JSON.parse(
  readFileSync(new URL('./tools/design-rules/raw-value-budget.json', import.meta.url), 'utf8'),
);

export default tseslint.config(
  {
    ignores: [
      '**/node_modules/**',
      '**/dist/**',
      '**/.next/**',
      '**/.turbo/**',
      '**/coverage/**',
      'apps/api/**',
      'supabase/**',
    ],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    // HOOKS: the plugin was never installed, so `react-hooks/exhaustive-deps` never ran. The lint
    // failure it produced was a disable directive naming a rule that did not exist - removing the
    // directive closed the error without the rule ever executing, which is a green that was the
    // absence of measurement. Registered for the product code only; the harness and the tooling are
    // not React.
    files: ['apps/web/src/**/*.{ts,tsx}', 'packages/ui/src/**/*.{ts,tsx}'],
    plugins: { 'react-hooks': reactHooks },
    rules: reactHooks.configs.recommended.rules,
  },
  {
    // Node CLI scripts (not browser code) — console/process are legitimate.
    // The render/probe harness belongs here too: it is Node tooling that drives
    // Chrome over CDP, so process, fetch, WebSocket and the timer functions are
    // part of its environment rather than undefined names.
    files: ['apps/web/scripts/**/*.{mjs,js}', 'apps/web/harness/**/*.{mjs,js}'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'module',
      globals: {
        console: 'readonly',
        process: 'readonly',
        fetch: 'readonly',
        WebSocket: 'readonly',
        setTimeout: 'readonly',
        clearTimeout: 'readonly',
        Buffer: 'readonly',
        // THE HARNESS IS HALF NODE AND HALF BROWSER. Its .mjs files drive Chrome over CDP, and the
        // fixture and probe files it injects run INSIDE the page, where document, window and the
        // event constructors are the environment rather than undefined names. Declaring them here
        // is a statement about where that code runs; a `/* global */` comment in each file would be
        // the same statement made twenty-four times, and a rule switched off would be no statement
        // at all. The .js extension is in the pattern for the same reason: three of these files are
        // .js and the config only knew about .mjs, so they were never in an environment at all.
        document: 'readonly',
        window: 'readonly',
        navigator: 'readonly',
        location: 'readonly',
        Event: 'readonly',
        KeyboardEvent: 'readonly',
        MouseEvent: 'readonly',
        HTMLElement: 'readonly',
        getComputedStyle: 'readonly',
        innerWidth: 'readonly',
        innerHeight: 'readonly',
        requestAnimationFrame: 'readonly',
        cancelAnimationFrame: 'readonly',
        performance: 'readonly',
        URL: 'readonly',
        URLSearchParams: 'readonly',
      },
    },
  },
  {
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'module',
    },
    rules: {
      // A repeated key in an object literal is silently the LAST one, so a patch that
      // inserts a second `className:` looks applied in review and changes nothing at
      // runtime. That happened in packages/ui/src/field.tsx and three measurements
      // were taken against a class the page never had. The base rule is off under
      // typescript-eslint's recommended set, so it is turned on here, for every file
      // the config covers.
      'no-dupe-keys': 'error',
      // CLAUDE.md forbidden action #11: no console.log in production code.
      'no-console': ['warn', { allow: ['warn', 'error'] }],
      '@typescript-eslint/no-unused-vars': [
        'error',
        { argsIgnorePattern: '^_', varsIgnorePattern: '^_' },
      ],
    },
  },
  {
    // THE CONSOLE IS THE PRODUCT IN THESE FILES, so the rule and the environment have to agree
    // about them. The environment block above declares console for exactly these paths - a gate's
    // verdict is what it prints, and a harness that measures a page reports through console - and
    // this rule then warned on 102 uses of it. On 2026-12-18 a lint row read "109 problems (7
    // errors, 102 warnings)" where 102 of the 109 were the config disagreeing with itself, which is
    // how a real red hides: the number looked large and meant nothing. The declaration is the true
    // statement, so the rule stands down here. This block sits AFTER the rules block on purpose:
    // flat config applies later objects last, and a rule turned off before the object that enables
    // it would be silently overridden - the same shape of mistake as the disagreement itself.
    files: [
      'apps/web/harness/**/*.{mjs,js,ts,tsx}',
      'apps/web/scripts/**/*.{mjs,js}',
      // tools/** is linted from 2026-12-18 and it is the same kind of program: a gate that prints
      // its verdict. The eight per-file directives that used to say so are now plain comments.
      'tools/**/*.mjs',
    ],
    rules: {
      'no-console': 'off',
    },
  },
  {
    // NODE TOOLING, DECLARED AS NODE TOOLING - and now actually linted.
    //
    // Until 2026-12-18 the lint row covered apps/web and packages/ui/src and nothing else, so
    // tools/**, packages/db and packages/shared were never linted by anything: 23 tooling files
    // including the design-rules gates and the plugin below that decides what a raw value is. The
    // first time they were linted, 335 of the 339 errors were `no-undef` - not 335 defects, but this
    // file never having said where that code runs. A noise floor that high is the reason nobody
    // looks, which is how four real findings sat in the scripts that produce our evidence.
    //
    // These paths are Node programs: they read files, spawn children and print their verdict. The
    // globals below are that statement, the same statement the harness block above makes for the
    // files it covers.
    files: [
      'tools/**/*.{mjs,js}',
      'packages/db/**/*.{ts,mjs,js}',
      'packages/shared/**/*.{ts,mjs,js}',
    ],
    languageOptions: {
      globals: {
        console: 'readonly',
        process: 'readonly',
        Buffer: 'readonly',
        URL: 'readonly',
        URLSearchParams: 'readonly',
        setTimeout: 'readonly',
        clearTimeout: 'readonly',
        fetch: 'readonly',
        // tools/dev/cdp-shot.mjs drives Chrome over the same protocol the harness does.
        WebSocket: 'readonly',
        TextDecoder: 'readonly',
        TextEncoder: 'readonly',
        __dirname: 'readonly',
        __filename: 'readonly',
        require: 'readonly',
        module: 'readonly',
        exports: 'readonly',
      },
    },
  },
  {
    // Raw design values, at lint speed.
    //
    // The design-system gate (apps/web/scripts/check-design-system.mjs) counts the
    // backlog and fails only above a ceiling, which is the right shape for a debt
    // number and the wrong shape for a rule: a raw value added to a file already
    // under the ceiling passes the gate silently. Lint runs per file on every save
    // and inside check:all, so this is where "you may not write this" belongs.
    //
    // Scope is components and screens. Tooling, harnesses and scripts are Node
    // programs whose strings are not class names.
    files: ['packages/ui/src/**/*.{ts,tsx}', 'apps/web/src/**/*.{ts,tsx}'],
    ignores: ['**/*.test.ts', '**/*.test.tsx'],
    plugins: { 'pharmaos-design-values': designValues, 'pharmaos': { rules: { 'no-stateful-regex-test': noStatefulRegexTest } } },
    rules: {
      // A global regex keeps lastIndex between test()/exec() calls. Harmless in a keying wrapper and
      // catastrophic in a validator, where every second value is skipped and the one value a test tries
      // passes. The reset idiom (X.lastIndex = 0 after the call) is allowed; four gates use it.
      'pharmaos/no-stateful-regex-test': 'error',
      // `root` is the repository, not the directory eslint was started in. The budget's keys are
      // repo-relative, so a rule that resolves a file against cwd misses every key and reports the
      // whole backlog as if it were new - which is what it did: 20 errors on a tree the gate
      // measured at 23 against a budget of 22. One scan, one key space, or the two answers differ.
      'pharmaos-design-values/no-raw-design-values': [
        'error',
        { allow: rawValueBudget, root: fileURLToPath(new URL('.', import.meta.url)) },
      ],
      // No budget: a class name assembled at runtime is invisible to every static
      // check, so there is nothing to pay down and nothing to tolerate. Zero in the
      // tree on the day it landed.
      'pharmaos-design-values/no-runtime-class-token': 'error',
      'pharmaos-design-values/no-label-control-split': 'error',
      'pharmaos-design-values/no-banned-font-weight': 'error',
    },
  },
  {
    // A READ BEFORE ITS DECLARATION IS A TEMPORAL DEAD ZONE ERROR THE COMPILER CANNOT SEE.
    // `const currencyCode = branches.find((b) => b.id === branchId)` placed above the hook
    // that declares branchId type-checks, because the read sits inside a callback - and it
    // throws on mount, painting the whole page blank. Found on the compliance page on
    // 19 Dec by the capture harness, not by a gate, which is why the gate now exists.
    //
    // Scoped to the app's own source first. The rule is older than this repo's discipline and
    // turning it on monorepo-wide would surface pre-existing hits that belong in their own
    // round rather than inside a patch about one screen. `functions: false` because function
    // declarations hoist by design; `variables: true` because a const read before its line
    // does not.
    files: ['apps/web/src/**/*.{ts,tsx}'],
    rules: {
      '@typescript-eslint/no-use-before-define': [
        'error',
        { functions: false, classes: false, variables: true, allowNamedExports: false },
      ],
    },
  },
);
