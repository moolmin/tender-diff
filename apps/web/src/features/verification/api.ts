import { apiFetch, tenderPath } from '@/lib/api/client';
import { documentKeys } from '@/features/documents/api';
import type {
  DocumentResponse,
  ExtractionArtifact,
  ExtractionRunResponse,
  ParseRunResponse,
} from '@/features/documents/types';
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

export async function listAllExecutions(tenderId: string, runId: string) {
  const all: VerificationExecution[] = [];
  for (;;) {
    const page = await listExecutions(tenderId, runId, all.length);
    all.push(...page);
    if (page.length < 100) return all;
  }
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
