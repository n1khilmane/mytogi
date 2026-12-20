/**
 * Custom build script for the Chrome extension.
 * Runs two separate Vite builds:
 *   1. Content script — IIFE format, fully self-contained
 *   2. Popup + Service Worker — ESM with vendor chunk splitting
 */

import { build } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve, dirname } from 'path';
import { fileURLToPath } from 'url';
import { copyFileSync, rmSync, mkdirSync, readFileSync, writeFileSync } from 'fs';
import { execFileSync } from 'child_process';

const __dirname = dirname(fileURLToPath(import.meta.url));

// Clean dist
try { rmSync(resolve(__dirname, 'dist'), { recursive: true }); } catch {}
mkdirSync(resolve(__dirname, 'dist'), { recursive: true });

const alias = { '@': resolve(__dirname, 'src') };

// Store build = defaults. Dev: TOGI_DEV=1 shows the popup's Backend URL field and
// adds localhost to host_permissions; TOGI_API_URL=<origin> overrides the API host.
const TOGI_DEV = process.env.TOGI_DEV === '1';
const TOGI_API_URL = process.env.TOGI_API_URL || 'https://app.togi.example';
const define = {
  'process.env.NODE_ENV': JSON.stringify('production'),
  __TOGI_API_URL__: JSON.stringify(TOGI_API_URL),
  __TOGI_DEV__: JSON.stringify(TOGI_DEV),
};

// ─────────────────────────────────────────────────────────────
// Build 1: Content Script (self-contained IIFE — no imports)
// ─────────────────────────────────────────────────────────────
console.log('\n[1/4] Building content script...');
await build({
  plugins: [react()],
  define,
  build: {
    outDir: 'dist',
    emptyOutDir: false,
    lib: {
      entry: resolve(__dirname, 'src/content/index.tsx'),
      name: 'TogiContent',
      formats: ['iife'],
      fileName: () => 'content/index.js',
    },
    rollupOptions: {
      output: { inlineDynamicImports: true },
    },
    minify: true,
    sourcemap: false,
  },
  resolve: { alias },
  logLevel: 'info',
});

// ─────────────────────────────────────────────────────────────
// Build 2: Popup
// ─────────────────────────────────────────────────────────────
console.log('\n[2/4] Building popup...');
await build({
  plugins: [react()],
  define,
  build: {
    outDir: 'dist',
    emptyOutDir: false,
    rollupOptions: {
      input: {
        'popup/Popup': resolve(__dirname, 'src/popup/Popup.tsx'),
      },
      output: {
        entryFileNames: '[name].js',
        chunkFileNames: '[name]-[hash].js',
        assetFileNames: (a) =>
          a.name?.endsWith('.css') ? 'popup/[name][extname]' : '[name][extname]',
        manualChunks(id) {
          if (id.includes('node_modules')) return 'popup/vendor';
        },
      },
    },
    minify: true,
    sourcemap: false,
  },
  resolve: { alias },
  logLevel: 'info',
});

// ─────────────────────────────────────────────────────────────
// Build 3: Service Worker (self-contained — bundles InboxSDK's
// background pageWorld injector that service-worker.ts imports)
// ─────────────────────────────────────────────────────────────
console.log('\n[3/4] Building service worker...');
await build({
  define,
  build: {
    outDir: 'dist',
    emptyOutDir: false,
    lib: {
      entry: resolve(__dirname, 'src/background/service-worker.ts'),
      formats: ['es'],
      fileName: () => 'background/service-worker.js',
    },
    rollupOptions: {
      output: { inlineDynamicImports: true },
    },
    minify: true,
    sourcemap: false,
  },
  resolve: { alias },
  logLevel: 'info',
});

// ─────────────────────────────────────────────────────────────
// Build 4: InboxSDK pageWorld — injected into Gmail's MAIN world by
// the service worker, so it must be a classic self-contained script
// (IIFE + inlined imports), emitted at the dist root as pageWorld.js
// ─────────────────────────────────────────────────────────────
console.log('\n[4/4] Building InboxSDK pageWorld...');
await build({
  define,
  build: {
    outDir: 'dist',
    emptyOutDir: false,
    lib: {
      entry: resolve(__dirname, 'node_modules/@inboxsdk/core/pageWorld.js'),
      name: 'InboxSDKPageWorld',
      formats: ['iife'],
      fileName: () => 'pageWorld.js',
    },
    rollupOptions: {
      output: { inlineDynamicImports: true },
    },
    minify: true,
    sourcemap: false,
  },
  resolve: { alias },
  logLevel: 'info',
});

// ─────────────────────────────────────────────────────────────
// Copy static files
// ─────────────────────────────────────────────────────────────
console.log('\nCopying static files...');

// manifest.json ships as-is for store builds. The API host (and localhost in dev)
// is ensured in host_permissions so service-worker fetches stay CORS-exempt.
const manifest = JSON.parse(readFileSync(resolve(__dirname, 'manifest.json'), 'utf8'));
manifest.host_permissions = [...new Set([
  ...manifest.host_permissions,
  new URL(TOGI_API_URL).origin + '/*',
  ...(TOGI_DEV ? ['http://localhost:3001/*'] : []),
])];
writeFileSync(resolve(__dirname, 'dist/manifest.json'), JSON.stringify(manifest, null, 2));

mkdirSync(resolve(__dirname, 'dist/popup'), { recursive: true });
copyFileSync(
  resolve(__dirname, 'src/popup/popup.html'),
  resolve(__dirname, 'dist/popup/popup.html')
);

for (const size of ['16', '48', '128']) {
  try {
    copyFileSync(
      resolve(__dirname, `public/icon-${size}.png`),
      resolve(__dirname, `dist/icon-${size}.png`)
    );
  } catch {
    // No icon yet — OK
  }
}

// Reproducible shipping artifact: dist.zip is the Chrome Web Store upload.
// Not Compress-Archive: on PowerShell 5.1 it writes backslash entry names
// (background\service-worker.js), which Chrome rejects. .NET ZipFile with the
// UseBackslash switch off writes a proper zip; linux/mac use zip.
console.log('\nPacking dist.zip...');
try {
  const distDir = resolve(__dirname, 'dist');
  const zipPath = resolve(__dirname, 'dist.zip');
  try { rmSync(zipPath); } catch {}
  if (process.platform === 'win32') {
    execFileSync('powershell', ['-NoProfile', '-Command',
      "[AppContext]::SetSwitch('Switch.System.IO.Compression.ZipFile.UseBackslash', $false); " +
      'Add-Type -A System.IO.Compression.FileSystem; ' +
      `[IO.Compression.ZipFile]::CreateFromDirectory('${distDir}', '${zipPath}')`,
    ], { stdio: 'inherit' });
  } else {
    execFileSync('zip', ['-qr', zipPath, '.'], { cwd: distDir, stdio: 'inherit' });
  }
  console.log('  dist.zip written');
} catch (err) {
  console.warn('  dist.zip packing failed (non-fatal):', err.message);
}

console.log('\n✓ Build complete → dist/');
console.log('  Load chrome-extension/dist/ in chrome://extensions\n');
