import { svelte } from '@sveltejs/vite-plugin-svelte';
import { defineConfig } from 'vitest/config';

// Dev: the backend runs on :8000 (uv run uvicorn candlelight.api.app:app --reload).
export default defineConfig({
  plugins: [svelte()],
  server: {
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true } },
  },
  test: { include: ['src/**/*.test.ts'] },
});
