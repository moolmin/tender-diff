import type { VerificationInputs } from '@/features/verification/types';

export type ReviewDecision = {
  id: string;
  decision: {
    decision: 'accept' | 'reject' | 'defer';
    rationale: string;
    decided_at: string;
    reviewer: string;
  };
};
export type BaselineRequest = {
  tender_id: string;
  source_document_id: string;
  source_sha256: string;
  extraction_run_id: string;
  extraction_artifact_sha256: string;
  acceptances: { verification: VerificationInputs; verification_id: string; decision_id: string }[];
};
export type ConflictInput = {
  input_id: string;
  source_document_id: string;
  candidate: VerificationInputs['candidate'];
  verification_id: string;
  decision_id: string;
};
export type BaselineConflict = {
  identity: string;
  field_key: string;
  inputs: ConflictInput[];
};
export type ConflictRecord = {
  id: string;
  kind: string;
  status: 'open' | 'resolved';
  snapshot: Record<string, unknown>;
};
export type ReviewIssue = {
  id: string;
  kind: string;
  description: string;
  source_document_ids: string[];
  evidence_ids: string[];
};
export type Coverage = { source_document_id: string; status: string; reason: string };
export type StateValue =
  { kind: 'text' | 'date' | 'decimal'; value: string } | { kind: 'boolean'; value: boolean };
export type StateRequirement = {
  id: string;
  tender_id: string;
  name: string;
  value: StateValue;
  evidence_ids: string[];
};
export type StateFact = {
  id: string;
  tender_id: string;
  field_name: string;
  value: StateValue;
  evidence_ids: string[];
};
export type State = {
  id: string;
  tender_id: string;
  version: number;
  as_of_order: number;
  requirements: StateRequirement[];
  accepted_facts: StateFact[];
  applied_change_ids: string[];
};
