import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createRouter, RouterProvider } from '@tanstack/react-router';
import { QueryClientProvider } from '@tanstack/react-query';
import 'pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css';
import '@fontsource-variable/geist-mono';
import { routeTree } from './routeTree.gen';
import { createQueryClient } from './lib/api/query-client';
import { appMode } from './lib/app-mode';
import './styles/index.css';

void appMode; // Validate configuration before rendering.
if (import.meta.env.VITE_APP_MODE === 'demo') await import('./demo/replay');

const router = createRouter({ routeTree, basepath: import.meta.env.BASE_URL.replace(/\/$/, '') });
const queryClient = createQueryClient();

declare module '@tanstack/react-router' {
  interface Register {
    router: typeof router;
  }
}

const root = document.getElementById('root');

if (!root) {
  throw new Error('Missing application root.');
}

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
