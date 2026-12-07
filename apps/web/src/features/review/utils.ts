import type { ExtractionArtifact, ExtractionRunResponse } from '@/features/documents/types';
import type { VerificationExecution } from '@/features/verification/types';
import type { ConflictRecord } from './types';

/** Mirrors the server's acceptance preconditions; the server still enforces them. */
export function isAcceptEligible(execution: VerificationExecution) {
  return (
    execution.policy.status === 'eligible_for_human_decision' &&
    execution.verification.resolution.status === 'resolved' &&
    execution.verification.source_match.status === 'unique' &&
    ((execution.verification.semantic.status === 'supported' &&
      !!execution.verification.semantic.rule_id) ||
      (execution.policy.reason === 'source_matched_text_requires_human_judgment' &&
        execution.verification.semantic.status === 'unsupported') ||
      (execution.policy.reason === 'source_matched_scalar_requires_human_judgment' &&
        execution.verification.semantic.status === 'unsupported' &&
        execution.verification.semantic.diagnostic === 'quote_value_not_safely_normalized')) &&
    execution.verification.inputs.document_kind === 'original'
  );
}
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
