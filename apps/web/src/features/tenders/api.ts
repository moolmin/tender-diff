import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/api/client';
import type { CreateTenderInput, Tender, TenderListItem } from './types';
import { ApiError } from '@/lib/api/client';

export const tenderKeys = {
  all: ['tenders'] as const,
  list: () => [...tenderKeys.all, 'list'] as const,
  detail: (id: string) => [...tenderKeys.all, 'detail', id] as const,
};

export const listTenders = (offset = 0) =>
  apiFetch<TenderListItem[]>(`/api/tenders?limit=100&offset=${offset}`);
export const getTender = (id: string) => apiFetch<Tender>(`/api/tenders/${encodeURIComponent(id)}`);
export const createTender = (input: CreateTenderInput) =>
  apiFetch<Tender>('/api/tenders', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  });

export function useTenders() {
  return useInfiniteQuery({
    queryKey: tenderKeys.list(),
    queryFn: ({ pageParam }) => listTenders(pageParam),
    initialPageParam: 0,
    getNextPageParam: (page, pages) => (page.length === 100 ? pages.length * 100 : undefined),
  });
}

export function useTender(id: string) {
  return useQuery({ queryKey: tenderKeys.detail(id), queryFn: () => getTender(id) });
}

export function useCreateTender() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createTender,
    onSuccess: (tender) => {
      queryClient.setQueryData(tenderKeys.detail(tender.id), tender);
      return queryClient.invalidateQueries({ queryKey: tenderKeys.list() });
    },
    onError: (error) => {
      if (
        error instanceof ApiError &&
        (['network_error', 'invalid_response'].includes(error.code) ||
          (error.status >= 500 && error.code === 'http_error'))
      )
        return queryClient.refetchQueries({ queryKey: tenderKeys.list() });
    },
  });
}
