import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/api/client';
import type { CaseDetail, Mode, RunDetail, RunSummary } from './types';

export const evaluationKeys = {
  runs: (mode: Mode) => ['evaluations', mode, 'runs'] as const,
  run: (id: string) => ['evaluations', 'run', id] as const,
  case: (id: string, caseId: string) => ['evaluations', 'run', id, 'case', caseId] as const,
};
export function useEvaluationRuns(mode: Mode) {
  return useQuery({
    queryKey: evaluationKeys.runs(mode),
    queryFn: () => apiFetch<{ runs: RunSummary[] }>(`/api/evaluations/runs?mode=${mode}`),
  });
}
export function useEvaluationRun(id: string | undefined) {
  return useQuery({
    enabled: !!id,
    queryKey: evaluationKeys.run(id ?? ''),
    queryFn: () =>
      apiFetch<{ run: RunDetail }>(`/api/evaluations/runs/${encodeURIComponent(id!)}`).then(
        (x) => x.run,
      ),
  });
}
export function useEvaluationCase(id: string, caseId: string) {
  return useQuery({
    queryKey: evaluationKeys.case(id, caseId),
    queryFn: () =>
      apiFetch<CaseDetail>(
        `/api/evaluations/runs/${encodeURIComponent(id)}/cases/${encodeURIComponent(caseId)}`,
      ),
  });
}
