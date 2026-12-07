import type { Candidate, Proposal } from '@/features/documents/types';

export type VerificationExecution = {
  id: string;
  tender_id: string;
  verification: {
    policy_version: string;
    inputs: VerificationInputs;
    resolution: { status: string; diagnostic: string | null };
    source_match: {
      status: string;
      diagnostic: string | null;
      locations: VerifiedLocation[];
      method?: 'exact' | 'whitespace_normalized' | null;
      source_text_limitations?: string[];
    };
    semantic: { status: string; rule_id: string | null; diagnostic: string | null };
  };
  policy: { status: string; reason: string; verification_policy_version: string };
  record_sequence: number | null;
  recorded_at: string | null;
};

export type VerificationResultItem = {
  candidate: VerificationInputs['candidate'];
  inputs: VerificationInputs;
  current_state: 'current' | 'unordered' | 'none';
  current_basis: 'recorded_order' | 'single_result' | null;
  current_execution: VerificationExecution | null;
  reverification_eligible: boolean;
  reverification_reason: 'not_verified' | 'earlier_policy_only' | 'current_policy_unordered' | null;
  history: {
    total: number;
    current_version: number;
    earlier_version: number;
    unsequenced: number;
    decisions_on_other_executions: number;
  };
};

export type VerificationResultsResponse = {
  extraction_run_id: string;
  parse_run_id: string;
  source_document_id: string;
  document_kind: string;
  versions: {
    verification_policy_version: string;
    implementation_version: string;
    acceptance_policy_version: string;
  };
  totals: {
    clues: number;
    current: number;
    unordered: number;
    none: number;
    reverification_eligible: number;
  };
  limit: number;
  offset: number;
  total_matching: number;
  items: VerificationResultItem[];
};

export type VerificationInputs = {
  extraction_run_id: string;
  extraction_artifact_sha256: string;
  document_kind: string;
  candidate: { collection: string; candidate_index: number; evidence_index: number | null };
  source_document_id: string;
  source_sha256: string;
  parse_artifact: { run_id: string; artifact_sha256: string } | null;
};

export type VerifiedLocation = {
  source_document_id: string;
  parse_run_id: string;
  parse_artifact_sha256: string;
  location: {
    page: number | null;
    section: string | null;
    paragraph: number | null;
    start_offset: number | null;
    end_offset: number | null;
  };
  geometry_mapping: string;
  bounding_boxes: unknown[];
  representation?: 'page_text' | 'table_cell';
  table_cell?: {
    table_index: number;
    row_index: number;
    column_index: number;
    start_offset: number;
    end_offset: number;
    cell_bounding_box: { x0: number; top: number; x1: number; bottom: number };
  } | null;
};

export type ExecutionDecision = {
  id: string;
  decision: { decision: string; rationale: string; decided_at?: string; reviewer?: string };
};

export type Clue = {
  collection: string;
  candidate: Candidate | Proposal;
  candidateIndex: number;
  evidenceIndex: number;
  quote: string | null;
  page: number | null;
};

export type VerificationSearch = {
  document?: string;
  run?: string;
  parse?: string;
  execution?: string;
  location?: number;
  inspect?: true;
  currentState?: 'current' | 'unordered' | 'none';
  sourceMatch?: 'unique' | 'ambiguous' | 'not_matched' | 'unassessed';
};
