import { useQuery } from '@tanstack/react-query';
import { ApiError, apiFetch, apiFetchWithStatus, tenderPath } from '@/lib/api/client';
import type {
  BaselineConflict,
  BaselineRequest,
  ConflictRecord,
  Coverage,
  ReviewDecision,
  ReviewIssue,
  State,
} from './types';
import { getHistory, isState } from '@/features/state/api';

export const reviewKeys = {
  decisions: (t: string, e: string) =>
    ['tenders', t, 'verification-executions', e, 'decisions'] as const,
  effectiveDecision: (t: string, e: string) =>
    ['tenders', t, 'verification-executions', e, 'effective-decision'] as const,
  state: (t: string) => ['tenders', t, 'state'] as const,
  history: (t: string) => ['tenders', t, 'history'] as const,
  conflicts: (t: string) => ['tenders', t, 'conflicts'] as const,
  issues: (t: string) => ['tenders', t, 'issues'] as const,
  coverage: (t: string) => ['tenders', t, 'coverage'] as const,
};
export async function getEffectiveDecision(t: string, e: string) {
  const value: unknown = await apiFetch(
    `${tenderPath(t)}/verification-executions/${encodeURIComponent(e)}/effective-decision`,
  );
  if (
    !value ||
    typeof value !== 'object' ||
    !('status' in value) ||
    !['none', 'effective', 'ambiguous'].includes(String(value.status)) ||
    !('decision' in value)
  )
    throw new ApiError(200, 'invalid_response', 'Effective decision response is invalid.');
  return value as {
    verification_execution_id: string;
    status: 'none' | 'effective' | 'ambiguous';
    decision: ReviewDecision | null;
  };
}
export const getReviewDecisions = (t: string, e: string) =>
  apiFetch<ReviewDecision[]>(
    `${tenderPath(t)}/verification-executions/${encodeURIComponent(e)}/decisions`,
  );
export const recordDecision = async (
  t: string,
  e: string,
  body: {
    decision: string;
    rationale: string;
    decided_at: string;
    metadata_approval?: {
      category: { action: 'unknown' } | { action: 'approved'; value: string };
    };
  },
) => {
  const result = await apiFetchWithStatus<ReviewDecision>(
    `${tenderPath(t)}/verification-executions/${encodeURIComponent(e)}/decisions`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
  );
  if (!result.data || typeof result.data.id !== 'string')
    throw new ApiError(result.status, 'invalid_response', 'The response body could not be read.');
  return result.data;
};
export const getState = async (t: string) => {
  const state: unknown = await apiFetch(`${tenderPath(t)}/state`);
  if (!isState(state))
    throw new ApiError(200, 'invalid_response', 'The state response is invalid.');
  return state;
};
export const getConflicts = (t: string) => apiFetch<ConflictRecord[]>(`${tenderPath(t)}/conflicts`);
export const decideConflict = (t: string, id: string, body: unknown) =>
  apiFetch(`${tenderPath(t)}/conflicts/${encodeURIComponent(id)}/decisions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
export const getIssues = (t: string) => apiFetch<ReviewIssue[]>(`${tenderPath(t)}/issues`);
export const getCoverage = (t: string) => apiFetch<Coverage[]>(`${tenderPath(t)}/coverage`);
export const establishBaseline = (t: string, request: BaselineRequest, conflict_ids?: string[]) =>
  apiFetchWithStatus<{
    status?: string;
    result?: { state: State };
    conflicts?: BaselineConflict[];
  }>(`${tenderPath(t)}/baseline`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ request, ...(conflict_ids ? { conflict_ids } : {}) }),
  });

// Callers pass only the query options they need; keys and fetchers stay owned here.
type QueryOptions = { enabled?: boolean; retry?: boolean };

export const useTenderState = (t: string, options?: QueryOptions) =>
  useQuery({ queryKey: reviewKeys.state(t), queryFn: () => getState(t), ...options });
export const useStateHistory = (t: string) =>
  useQuery({ queryKey: reviewKeys.history(t), queryFn: () => getHistory(t) });
export const useConflicts = (t: string, options?: QueryOptions) =>
  useQuery({ queryKey: reviewKeys.conflicts(t), queryFn: () => getConflicts(t), ...options });
export const useIssues = (t: string) =>
  useQuery({ queryKey: reviewKeys.issues(t), queryFn: () => getIssues(t) });
export const useCoverage = (t: string) =>
  useQuery({ queryKey: reviewKeys.coverage(t), queryFn: () => getCoverage(t) });
