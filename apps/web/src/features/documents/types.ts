export type DocumentResponse = {
  id: string;
  tender_id: string;
  kind: 'original' | 'amendment';
  amendment_order: number | null;
  filename: string;
  content_sha256: string;
  published_at: string | null;
};

export type ParseRunResponse = {
  id: string;
  source_document_id: string;
  source_sha256: string;
  outcome: 'success' | 'no_text' | 'partial' | 'failed';
  parser: string;
  configuration_fingerprint: string;
  artifact_sha256: string | null;
  artifact_size_bytes: number | null;
  started_at: string;
  finished_at: string;
  failure_code: string | null;
};

export type ParsedDocumentArtifact = {
  pages: {
    page_number: number;
    tables: {
      table_index: number;
      cells: { row_index: number; column_index: number; text: string | null }[];
    }[];
  }[];
};

export type ExtractionRunResponse = {
  id: string;
  source_document_id: string;
  source_sha256: string;
  document_kind: 'original' | 'amendment' | null;
  strategy: 'native_pdf' | 'parsed_document' | null;
  outcome: 'success' | 'failed';
  prompt_version: string | null;
  normalization_version: string | null;
  requested_model: string | null;
  returned_model: string | null;
  started_at: string;
  finished_at: string;
  duration_seconds: number;
  input_tokens: number | null;
  output_tokens: number | null;
  cached_input_tokens: number | null;
  reasoning_tokens: number | null;
  total_tokens: number | null;
  artifact_available: boolean;
  artifact_sha256: string | null;
  artifact_size_bytes: number | null;
  failure_code: string | null;
  failure_stage: string | null;
  failure_validation_errors: Record<string, unknown>[] | null;
};

export type ExtractionArtifact = {
  schema_version: string;
  output: {
    document_kind: 'original' | 'amendment';
    metadata?: Candidate[];
    requirements?: Candidate[];
    proposals?: Proposal[];
    instructions?: Candidate[];
  };
  normalization: Record<string, unknown>;
};

export type Candidate = {
  category: ProcurementCategory;
  name: string;
  status: CandidateStatus;
  extracted_value: string | null;
  issue: string | null;
  evidence: { page_number: number | null; quote: string | null }[];
};

export type Proposal = {
  intent: 'add' | 'update' | 'remove' | 'clarify' | 'unresolved';
  category: ProcurementCategory;
  target_description: string | null;
  previous_value: string | null;
  proposed_value: string | null;
  issue: string | null;
  evidence: { page_number: number | null; quote: string | null }[];
};

export type CandidateStatus =
  | 'extracted'
  | 'not_found'
  | 'explicitly_absent'
  | 'ambiguous'
  | 'conflicting'
  | 'insufficient_context';

export type ProcurementCategory =
  | 'tender_metadata'
  | 'date'
  | 'eligibility'
  | 'mandatory_requirement'
  | 'submission_document'
  | 'submission_instruction'
  | 'evaluation_criterion'
  | 'financial_requirement'
  | 'insurance_requirement'
  | 'bonding_requirement'
  | 'amendment_instruction'
  | 'other_requirement';
