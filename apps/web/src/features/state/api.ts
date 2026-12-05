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
// The evidence endpoints accept at most 100 IDs per request.
const chunks = (ids: string[]) => {
  const groups: string[][] = [];
  for (let i = 0; i < ids.length; i += 100) groups.push(ids.slice(i, i + 100));
  return groups;
};
const idsQuery = (group: string[]) => group.map((id) => `ids=${encodeURIComponent(id)}`).join('&');
export async function getEvidence(
  t: string,
  ids: string[],
): Promise<{ evidence: EvidenceSpan[]; missing_ids: string[] }> {
  const results = await Promise.all(
    chunks(ids).map(async (group) => {
      const data: unknown = await apiFetch(`${base(t)}/evidence?${idsQuery(group)}`);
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
export type EvidenceExcerpt = {
  evidence: EvidenceSpan;
  filename: string;
  document_kind: 'original' | 'amendment';
  amendment_order: number | null;
  parse_run_id: string | null;
  excerpt: {
    status:
      | 'at_recorded_offsets'
      | 'unique_text_match'
      | 'ambiguous_text_match'
      | 'quote_not_found'
      | 'page_failed'
      | 'page_unavailable'
      | 'parse_unavailable';
    text: string | null;
    quote_start: number | null;
    quote_end: number | null;
    truncated_before: boolean;
    truncated_after: boolean;
  };
};
const excerptItem = (x: unknown) => {
  if (!record(x) || !record(x.evidence) || !record(x.excerpt)) return false;
  const { text, quote_start: start, quote_end: end } = x.excerpt;
  return (
    typeof x.evidence.id === 'string' &&
    typeof x.evidence.quote === 'string' &&
    typeof x.filename === 'string' &&
    ['original', 'amendment'].includes(String(x.document_kind)) &&
    typeof x.excerpt.status === 'string' &&
    (text === null ||
      (typeof text === 'string' &&
        typeof start === 'number' &&
        typeof end === 'number' &&
        0 <= start &&
        start <= end &&
        end <= text.length))
  );
};
export async function getEvidenceExcerpts(
  t: string,
  ids: string[],
): Promise<{ items: EvidenceExcerpt[]; missing_ids: string[] }> {
  const result = { items: [] as EvidenceExcerpt[], missing_ids: [] as string[] };
  // Sequential on purpose: excerpts share the processing capacity gate (default 1 slot),
  // so parallel chunks would be refused with 503 processing_capacity_exhausted.
  for (const group of chunks(ids)) {
    const data: unknown = await apiFetch(`${base(t)}/evidence/excerpts?${idsQuery(group)}`);
    if (
      !record(data) ||
      !Array.isArray(data.items) ||
      !data.items.every(excerptItem) ||
      !Array.isArray(data.missing_ids)
    )
      invalid();
    const page = data as { items: EvidenceExcerpt[]; missing_ids: string[] };
    result.items.push(...page.items);
    result.missing_ids.push(...page.missing_ids);
  }
  return result;
}
export const getSourceDocument = (id: string) =>
  apiFetch<DocumentResponse>(`/api/documents/${encodeURIComponent(id)}`);
