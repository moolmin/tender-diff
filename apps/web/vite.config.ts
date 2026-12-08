/// <reference types="vitest/config" />
import { fileURLToPath } from 'node:url';
import { tanstackRouter } from '@tanstack/router-plugin/vite';
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig, loadEnv } from 'vite';
import { parseAppMode } from './src/lib/app-mode-value';

const srcDir = fileURLToPath(new URL('./src', import.meta.url));
const repoDir = fileURLToPath(new URL('../..', import.meta.url));

export default defineConfig(({ mode }) => {
  const appMode = parseAppMode(
    process.env.VITE_APP_MODE ?? (loadEnv(mode, repoDir, 'VITE_').VITE_APP_MODE || undefined),
  );
  return {
    plugins: [
      tanstackRouter({ target: 'react', autoCodeSplitting: true }),
      react(),
      tailwindcss(),
      {
        name: 'omit-demo-pdfs-from-live-build',
        generateBundle(_, bundle) {
          if (appMode === 'demo') return;
          for (const [file, item] of Object.entries(bundle))
            if (
              item.type === 'asset' &&
              item.originalFileNames.some((name) => name.startsWith('src/demo/documents/'))
            )
              delete bundle[file];
        },
      },
    ],
    resolve: {
      alias: { '@': srcDir },
    },
    envDir: repoDir,
    server: {
      host: 'localhost',
      port: 5173,
      proxy: {
        '/api': 'http://127.0.0.1:8000',
      },
    },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.ts'],
      // Tests default to live mode regardless of a developer's .env; demo tests stub it explicitly.
      env: { VITE_APP_MODE: 'live' },
    },
  };
});
