// Build is handled by build.mjs (two-pass: content IIFE + popup ESM)
// This file is kept for IDE type support only.
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve } from 'path';

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { '@': resolve(__dirname, 'src') },
  },
});
