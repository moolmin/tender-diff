import type { ExtractionArtifact, ExtractionRunResponse } from '@/features/documents/types';
import type { VerificationExecution } from '@/features/verification/types';
import type { ConflictRecord } from './types';

export function candidateValue(
  artifact: ExtractionArtifact,
  ref: { collection: string; candidate_index: number; evidence_index: number | null },
) {
  const rows = artifact.output[ref.collection as keyof typeof artifact.output];
  const candidate = Array.isArray(rows) ? rows[ref.candidate_index] : undefined;
  return candidate && 'extracted_value' in candidate
    ? (candidate.extracted_value ?? 'Unknown')
    : candidate && 'proposed_value' in candidate
      ? (candidate.proposed_value ?? 'Unknown')
      : 'Unknown';
}
export function candidateName(
  artifact: ExtractionArtifact,
  ref: { collection: string; candidate_index: number },
) {
  const rows = artifact.output[ref.collection as keyof typeof artifact.output];
  const candidate = Array.isArray(rows) ? rows[ref.candidate_index] : undefined;
  return candidate && 'name' in candidate ? candidate.name : undefined;
}
export function snapshotPaths(item: ConflictRecord) {
  const inputs = item.snapshot.inputs;
  return Array.isArray(inputs)
    ? inputs
        .map((input) => {
          const candidate = (
            input as { candidate?: { collection: string; candidate_index: number } }
          ).candidate;
          return candidate ? `${candidate.collection}[${candidate.candidate_index}]` : '';
        })
        .join(', ')
    : '';
}

export const artifactMatches = (item: VerificationExecution, selectedRun?: ExtractionRunResponse) =>
  !!selectedRun &&
  item.verification.inputs.extraction_run_id === selectedRun.id &&
  item.verification.inputs.extraction_artifact_sha256 === selectedRun.artifact_sha256;
