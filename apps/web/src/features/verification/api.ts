import { apiFetch, tenderPath } from '@/lib/api/client';
import { documentKeys } from '@/features/documents/api';
import type {
  DocumentResponse,
  ExtractionArtifact,
  ExtractionRunResponse,
  ParseRunResponse,
} from '@/features/documents/types';
import type {
  ExecutionDecision,
  VerificationExecution,
  VerificationInputs,
  VerificationResultItem,
  VerificationResultsResponse,
} from './types';

export const verificationKeys = {
  results: (tenderId: string, extractionRunId: string, parseRunId: string, filters: object = {}) =>
    [
      'tenders',
      tenderId,
      'verification-results',
      { extractionRunId, parseRunId, ...filters },
    ] as const,
  history: (tenderId: string, runId: string) =>
    ['tenders', tenderId, 'verification-executions', { extractionRunId: runId }] as const,
  execution: (tenderId: string, id: string) =>
    ['tenders', tenderId, 'verification-executions', id] as const,
  decisions: (tenderId: string, id: string) =>
    ['tenders', tenderId, 'verification-executions', id, 'decisions'] as const,
};

export function listVerificationResults(
  tenderId: string,
  params: {
    extractionRunId: string;
    parseRunId: string;
    limit?: number;
    offset?: number;
    currentState?: VerificationResultItem['current_state'];
    sourceMatch?: 'unique' | 'ambiguous' | 'not_matched' | 'unassessed';
    reverificationEligible?: boolean;
  },
) {
  const query = new URLSearchParams({
    extraction_run_id: params.extractionRunId,
    parse_run_id: params.parseRunId,
  });
  for (const [key, value] of Object.entries({
    limit: params.limit,
    offset: params.offset,
    current_state: params.currentState,
    source_match: params.sourceMatch,
    reverification_eligible: params.reverificationEligible,
  }))
    if (value !== undefined) query.set(key, String(value));
  return apiFetch<VerificationResultsResponse>(
    `${tenderPath(tenderId)}/verification-results?${query}`,
  );
}

export async function listEligibleVerificationInputs(
  tenderId: string,
  extractionRunId: string,
  parseRunId: string,
) {
  const inputs: VerificationInputs[] = [];
  let offset = 0;
  for (;;) {
    const page = await listVerificationResults(tenderId, {
      extractionRunId,
      parseRunId,
      reverificationEligible: true,
      limit: 500,
      offset,
    });
    inputs.push(
      ...page.items.filter((item) => item.reverification_eligible).map((item) => item.inputs),
    );
    offset += page.items.length;
    if (!page.items.length || offset >= page.total_matching) return inputs;
  }
}

export { documentKeys };
export const listExecutions = (tenderId: string, runId: string, offset: number) =>
  apiFetch<VerificationExecution[]>(
    `${tenderPath(tenderId)}/verification-executions?extraction_run_id=${encodeURIComponent(runId)}&limit=100&offset=${offset}`,
  );
export const getExecution = (tenderId: string, id: string) =>
  apiFetch<VerificationExecution>(
    `${tenderPath(tenderId)}/verification-executions/${encodeURIComponent(id)}`,
  );
export const getDecisions = (tenderId: string, id: string) =>
  apiFetch<ExecutionDecision[]>(
    `${tenderPath(tenderId)}/verification-executions/${encodeURIComponent(id)}/decisions`,
  );
export const verifyCandidate = (tenderId: string, inputs: VerificationInputs) =>
  apiFetch<VerificationExecution>(`${tenderPath(tenderId)}/verification-executions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ inputs }),
  });

export const operationKey = (tenderId: string) => documentKeys.operation(tenderId);

export const clueCollections = ['metadata', 'requirements', 'proposals', 'instructions'] as const;

/** One verification input per evidence clue in an extraction artifact. */
export function clueInputs(
  artifact: ExtractionArtifact,
  document: Pick<DocumentResponse, 'id' | 'kind' | 'content_sha256'>,
  run: Pick<ExtractionRunResponse, 'id' | 'artifact_sha256'>,
  parse: Pick<ParseRunResponse, 'id' | 'artifact_sha256'>,
): VerificationInputs[] {
  return clueCollections.flatMap((collection) => {
    const rows: unknown = artifact.output[collection];
    if (!Array.isArray(rows)) return [];
    return rows.flatMap((candidate: { evidence?: unknown } | null, candidateIndex) =>
      candidate && Array.isArray(candidate.evidence)
        ? candidate.evidence.map((_, evidenceIndex) => ({
            extraction_run_id: run.id,
            extraction_artifact_sha256: run.artifact_sha256!,
            document_kind: document.kind,
            candidate: {
              collection,
              candidate_index: candidateIndex,
              evidence_index: evidenceIndex,
            },
            source_document_id: document.id,
            source_sha256: document.content_sha256,
            parse_artifact: { run_id: parse.id, artifact_sha256: parse.artifact_sha256! },
          }))
        : [],
    );
  });
}

/** Structural equality for verification inputs, independent of key order. */
export const sameInputs = (a: unknown, b: unknown): boolean =>
  Object.is(a, b) ||
  (!!a &&
    !!b &&
    typeof a === 'object' &&
    typeof b === 'object' &&
    Object.keys(a).length === Object.keys(b).length &&
    Object.keys(a).every(
      (key) =>
        key in b &&
        sameInputs((a as Record<string, unknown>)[key], (b as Record<string, unknown>)[key]),
    ));
