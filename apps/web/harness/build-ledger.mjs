import { mkdirSync, writeFileSync } from 'node:fs';
const VITE =
  '/tmp/ui/node_modules/.pnpm/vite@8.3.5_@types+node@24.19.1_jiti@2.7.0_terser@5.51.4_yaml@2.6.1/node_modules/vite/dist/node/index.js';
const { build } = await import(VITE);
const OUT = '/tmp/harness/dist-ledger';
mkdirSync(OUT, { recursive: true });
await build({
  root: '/tmp/ui/apps/web',
  configFile: false,
  logLevel: 'warn',
  oxc: { jsx: { runtime: 'automatic' } },
  resolve: {
    alias: {
      'next/link': '/tmp/ui/apps/web/harness/shims/next-link.tsx',
      'next/image': '/tmp/ui/apps/web/harness/shims/next-image.tsx',
      'next/navigation': '/tmp/ui/apps/web/harness/shims/next-navigation.ts',
      '@': '/tmp/ui/apps/web/src',
    },
  },
  build: {
    outDir: OUT,
    emptyOutDir: true,
    minify: false,
    rollupOptions: {
      input: '/tmp/ui/apps/web/harness/entry-ledger.tsx',
      output: { format: 'iife', inlineDynamicImports: true },
    },
  },
});
const { readdirSync } = await import('node:fs');
const files = readdirSync(`${OUT}/assets`);
const js = files.find((f) => f.endsWith('.js'));
const css = files.find((f) => f.endsWith('.css'));
if (!js) throw new Error('no bundle');
writeFileSync(
  `${OUT}/page.html`,
  `<!doctype html><html dir="rtl" lang="ar"><head><meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">
${css ? `<link rel="stylesheet" href="./assets/${css}">` : ''}
<style>html,body{margin:0;background:var(--page-bg,#fff);font-family:system-ui,'Cairo',sans-serif}</style>
</head><body><div id="root"></div><script src="./assets/${js}"></script></body></html>`,
);
console.log('built', js, css);
