import { ApiError, apiFetch, apiFetchWithStatus } from '@/lib/api/client';
import type { DocumentResponse } from '@/features/documents/types';
import type {
  AmendmentBlockers,
  AmendmentDecision,
  AmendmentProposal,
  ApplyResult,
  Preconditions,
  Resolution,
  StateReference,
} from './types';

const base = (t: string) => `/api/tenders/${encodeURIComponent(t)}`;
const isRecord = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === 'object' && !Array.isArray(value);
export const reconciliationKeys = {
  proposal: (t: string, e: string) =>
    ['tenders', t, 'executions', e, 'amendment-proposal'] as const,
  blockers: (t: string, e: string) =>
    ['tenders', t, 'executions', e, 'amendment-blockers'] as const,
  documents: (t: string) => ['tenders', t, 'reconciliation-documents'] as const,
  resolve: (t: string, e: string, s: string, decision: string) =>
    ['tenders', t, 'executions', e, 'resolve', s, decision] as const,
};
export const getProposal = (t: string, e: string) =>
  apiFetch<AmendmentProposal>(
    `${base(t)}/verification-executions/${encodeURIComponent(e)}/amendment-proposal`,
  );
export const getBlockers = (t: string, e: string) =>
  apiFetch<AmendmentBlockers>(
    `${base(t)}/verification-executions/${encodeURIComponent(e)}/amendment-blockers`,
  );
export async function listAllDocuments(tenderId: string): Promise<DocumentResponse[]> {
  const all: DocumentResponse[] = [];
  for (let offset = 0; ; offset += 100) {
    const page = await apiFetch<DocumentResponse[]>(
      `${base(tenderId)}/documents?limit=100&offset=${offset}`,
    );
    all.push(...page);
    if (page.length < 100) return all;
  }
}
export const resolveAmendment = (
  t: string,
  body: { prior_state: StateReference; source_document_ids: string[]; decision: AmendmentDecision },
) =>
  apiFetch<Resolution>(`${base(t)}/amendments/resolve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
export async function applyAmendment(t: string, body: string): Promise<ApplyResult> {
  let result: { status: number; data: unknown };
  try {
    result = await apiFetchWithStatus<unknown>(`${base(t)}/amendments/apply`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
    });
  } catch (cause) {
    if (cause instanceof ApiError && cause.status === 409 && isRecord(cause.body)) {
      if (validApplyResult(cause.body, false)) return cause.body as ApplyResult;
    }
    throw cause;
  }
  const data = result.data;
  if (!validApplyResult(data, true))
    throw new ApiError(
      result.status,
      'invalid_response',
      'The application response is invalid.',
      data,
    );
  return data as ApplyResult;
}
function validApplyResult(value: unknown, success: boolean): value is Record<string, unknown> {
  const statuses = [
    'applied',
    'already_applied',
    'stale_state',
    'unresolved',
    'precondition_failed',
    'conflict',
  ];
  if (
    !isRecord(value) ||
    typeof value.status !== 'string' ||
    !statuses.includes(value.status) ||
    typeof value.reason_code !== 'string' ||
    (success && !['applied', 'already_applied'].includes(value.status)) ||
    (!success && ['applied', 'already_applied'].includes(value.status))
  )
    return false;
  if (value.status === 'applied')
    return (
      isRecord(value.resulting_state) &&
      typeof value.resulting_state.id === 'string' &&
      typeof value.resulting_state.version === 'number' &&
      typeof value.resulting_state.as_of_order === 'number'
    );
  if (value.resulting_state != null) return false;
  return (
    value.conflict_ids === undefined ||
    (Array.isArray(value.conflict_ids) && value.conflict_ids.every((id) => typeof id === 'string'))
  );
}
export function isPreconditions(value: unknown): value is Preconditions {
  if (
    !isRecord(value) ||
    !isRecord(value.prior_state) ||
    typeof value.operation_id !== 'string' ||
    typeof value.source_document_id !== 'string' ||
    typeof value.source_sha256 !== 'string' ||
    typeof value.operation_sha256 !== 'string' ||
    !['1', '2', '3'].includes(String(value.operation_version))
  )
    return false;
  if (value.target === null) return true;
  return (
    isRecord(value.target) &&
    typeof value.target.requirement_id === 'string' &&
    typeof value.target.revision_id === 'string' &&
    typeof value.target.current_value_sha256 === 'string'
  );
}
