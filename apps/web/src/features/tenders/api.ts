import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/api/client';
import type { CreateTenderInput, Tender } from './types';

export const tenderKeys = {
  all: ['tenders'] as const,
  list: () => [...tenderKeys.all, 'list'] as const,
  detail: (id: string) => [...tenderKeys.all, 'detail', id] as const,
};

export const listTenders = () => apiFetch<Tender[]>('/api/tenders?limit=100');
export const getTender = (id: string) => apiFetch<Tender>(`/api/tenders/${encodeURIComponent(id)}`);
export const createTender = (input: CreateTenderInput) =>
  apiFetch<Tender>('/api/tenders', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  });

export function useTenders() {
  return useQuery({ queryKey: tenderKeys.list(), queryFn: listTenders });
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
  });
}
