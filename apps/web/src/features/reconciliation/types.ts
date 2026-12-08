import type { Proposal } from '@/features/documents/types';
import type { State } from '@/features/review/types';
import type { VerificationInputs } from '@/features/verification/types';

export type AmendmentProposal = {
  verification_execution_id: string;
  tender_id: string;
  source_document_id: string;
  source_sha256: string;
  verification_inputs: VerificationInputs;
  proposal: Proposal;
  proposal_sha256: string;
};
export type ReviewDecision = {
  id: string;
  tender_id: string;
  source_document_id: string;
  verification_execution_id: string;
  decision: { decision: 'accept' | 'reject' | 'defer'; rationale: string; decided_at: string };
};
export type AmendmentBlockers = {
  verification_execution_id: string;
  status: 'clear' | 'blocked' | 'ambiguous';
  blocking_decision_ids: string[] | null;
  blocking_decisions: ReviewDecision[] | null;
  reason_code?: string | null;
};
export type AmendmentApplication = {
  verification_execution_id: string;
  status: 'not_applied' | 'applied' | 'ambiguous';
  reason_code: 'application_identity_ambiguous' | null;
  applications:
    | {
        operation_id: string;
        decision_id: string;
        verification_execution_id: string;
        operation_kind: 'add' | 'update' | 'remove';
        /** Null for an accepted-fact update, which names the updated prior-state fact row. */
        requirement_id: string | null;
        accepted_fact_id?: string | null;
        change_id: string;
        resulting_state: StateReference;
        superseded_review_decision_ids: string[];
      }[]
    | null;
};
export type StateReference = Pick<State, 'id' | 'version' | 'as_of_order'>;
export type AmendmentDecision = {
  version: 'amendment-review-v1' | 'amendment-review-v2';
  id: string;
  decision: 'accept';
  tender_id: string;
  source_document_id: string;
  source_sha256: string;
  verification_execution_id: string;
  verification_inputs: VerificationInputs;
  proposal_sha256: string;
  prior_state: StateReference;
  selected_target_id?: string;
  approved_addition_name?: string;
  rationale: string;
  reviewed_at: string;
  reviewer: 'local_unattributed';
  supersedes_review_decision_ids?: string[];
  resolved_intent?: 'add' | 'update';
  metadata_approval?: {
    category: { action: 'unknown' } | { action: 'approved'; value: string };
    normalized: { action: 'unknown' };
  };
};
export type Preconditions = {
  prior_state: StateReference;
  operation_id: string;
  source_document_id: string;
  source_sha256: string;
  operation_version: '1' | '2' | '3';
  operation_sha256: string;
  target: { requirement_id: string; revision_id: string; current_value_sha256: string } | null;
};
export type Resolution = {
  status: string;
  reason: string;
  candidate_target_ids: string[];
  accepted: {
    operation: {
      kind: 'add' | 'update' | 'remove';
      target_requirement_id?: string | null;
      requirement?: { name: string; value: { kind: string; value: string | boolean } };
      new_value?: { kind: string; value: string | boolean };
    };
  } | null;
  evidence: { quote: string } | null;
  decision_id: string;
  verification_execution_id: string;
  proposal_sha256: string;
  preconditions: Preconditions | null;
};
export type ApplyResult = {
  status: string;
  reason_code: string;
  operation_ids?: string[];
  prior_state?: StateReference;
  resulting_state?: StateReference | null;
  conflict_ids?: string[];
};
