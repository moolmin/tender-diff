import { apiFetch } from '@/lib/api/client';
import { documentKeys } from '@/features/documents/api';
import type { ExecutionDecision, VerificationExecution, VerificationInputs } from './types';

export const verificationKeys = {
  history: (tenderId: string, runId: string) =>
    ['tenders', tenderId, 'verification-executions', { extractionRunId: runId }] as const,
  execution: (tenderId: string, id: string) =>
    ['tenders', tenderId, 'verification-executions', id] as const,
  decisions: (tenderId: string, id: string) =>
    ['tenders', tenderId, 'verification-executions', id, 'decisions'] as const,
};

export { documentKeys };
export const listExecutions = (tenderId: string, runId: string, offset: number) =>
  apiFetch<VerificationExecution[]>(
    `/api/tenders/${encodeURIComponent(tenderId)}/verification-executions?extraction_run_id=${encodeURIComponent(runId)}&limit=100&offset=${offset}`,
  );
export const getExecution = (tenderId: string, id: string) =>
  apiFetch<VerificationExecution>(
    `/api/tenders/${encodeURIComponent(tenderId)}/verification-executions/${encodeURIComponent(id)}`,
  );
export const getDecisions = (tenderId: string, id: string) =>
  apiFetch<ExecutionDecision[]>(
    `/api/tenders/${encodeURIComponent(tenderId)}/verification-executions/${encodeURIComponent(id)}/decisions`,
  );
export const verifyCandidate = (tenderId: string, inputs: VerificationInputs) =>
  apiFetch<VerificationExecution>(
    `/api/tenders/${encodeURIComponent(tenderId)}/verification-executions`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ inputs }),
    },
  );

export const operationKey = (tenderId: string) => documentKeys.operation(tenderId);
