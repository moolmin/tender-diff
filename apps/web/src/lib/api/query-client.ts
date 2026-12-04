import { QueryClient } from '@tanstack/react-query';
import { ApiError } from './client';

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: (failureCount, error) =>
          failureCount < 1 &&
          error instanceof ApiError &&
          (error.code === 'network_error' ||
            (error.status === 503 && error.code === 'persistence_unavailable')),
        refetchOnWindowFocus: false,
      },
      mutations: { retry: false },
    },
  });
}
