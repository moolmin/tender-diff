import { ApiError, apiFetch } from '@/lib/api/client';
import type { State } from '@/features/review/types';
import type { DocumentResponse } from '@/features/documents/types';

const base = (t: string) => `/api/tenders/${encodeURIComponent(t)}`;
const record = (x: unknown): x is Record<string, unknown> => !!x && typeof x === 'object';
const value = (x: unknown) =>
  record(x) &&
  ((x.kind === 'boolean' && typeof x.value === 'boolean') ||
    (['text', 'date', 'decimal'].includes(String(x.kind)) && typeof x.value === 'string'));
const item = (x: unknown, label: string) =>
  record(x) &&
  typeof x.id === 'string' &&
  typeof x.tender_id === 'string' &&
  typeof x[label] === 'string' &&
  value(x.value) &&
  Array.isArray(x.evidence_ids) &&
  x.evidence_ids.length > 0 &&
  x.evidence_ids.every((id) => typeof id === 'string');
export function isState(x: unknown): x is State {
  return (
    record(x) &&
    typeof x.id === 'string' &&
    typeof x.tender_id === 'string' &&
    typeof x.version === 'number' &&
    typeof x.as_of_order === 'number' &&
    Array.isArray(x.requirements) &&
    x.requirements.every((row) => item(row, 'name')) &&
    Array.isArray(x.accepted_facts) &&
    x.accepted_facts.every((row) => item(row, 'field_name')) &&
    Array.isArray(x.applied_change_ids) &&
    x.applied_change_ids.every((id) => typeof id === 'string')
  );
}
function invalid(): never {
  throw new ApiError(200, 'invalid_response', 'The response body is invalid.');
}
export async function getHistory(t: string) {
  const data: unknown = await apiFetch(`${base(t)}/history`);
  if (!Array.isArray(data) || !data.every(isState)) invalid();
  return data;
}
export type EvidenceSpan = {
  id: string;
  tender_id: string;
  source_document_id: string;
  quote: string;
  location: {
    page: number | null;
    section: string | null;
    paragraph: number | null;
    start_offset: number | null;
    end_offset: number | null;
  };
};
export async function getEvidence(
  t: string,
  ids: string[],
): Promise<{ evidence: EvidenceSpan[]; missing_ids: string[] }> {
  const groups: string[][] = [];
  for (let i = 0; i < ids.length; i += 100) groups.push(ids.slice(i, i + 100));
  const results = await Promise.all(
    groups.map(async (group) => {
      const query = group.map((id) => `ids=${encodeURIComponent(id)}`).join('&');
      const data: unknown = await apiFetch(`${base(t)}/evidence?${query}`);
      if (!record(data) || !Array.isArray(data.evidence) || !Array.isArray(data.missing_ids))
        invalid();
      return data as { evidence: EvidenceSpan[]; missing_ids: string[] };
    }),
  );
  return {
    evidence: results.flatMap((x) => x.evidence),
    missing_ids: results.flatMap((x) => x.missing_ids),
  };
}
export const getSourceDocument = (id: string) =>
  apiFetch<DocumentResponse>(`/api/documents/${encodeURIComponent(id)}`);
