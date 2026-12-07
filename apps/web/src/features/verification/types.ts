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
    };
    semantic: { status: string; rule_id: string | null; diagnostic: string | null };
  };
  policy: { status: string; reason: string; verification_policy_version: string };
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
