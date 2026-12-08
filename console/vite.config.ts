import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

/** The API the development server forwards to; `make dev` starts it on this address. */
const api = process.env.PORTORIUM_API_URL ?? 'http://127.0.0.1:18080';

export default defineConfig({
  // The API serves the build under /console/, from its own origin (ADR 0010).
  base: '/console/',
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5174,
    strictPort: true,
    proxy: {
      '/v1': { target: api },
      '/.well-known': { target: api },
    },
  },
  build: {
    outDir: 'dist',
    target: 'es2022',
    // Never inline assets as data: URIs; the content security policy allows fonts from 'self' only.
    assetsInlineLimit: 0,
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    css: false,
    restoreMocks: true,
  },
});
