import type { State } from '@/features/review/types';

export type Analysis = {
  tender_id: string;
  baseline_state_id: string;
  baseline_version: number;
  target_state_id: string;
  target_version: number;
  finding_scope: 'current' | 'historical';
  applied_revision_events: {
    change_id: string;
    /** Null for an accepted-fact update, which carries fact_lineage_id instead. */
    requirement_id: string | null;
    fact_lineage_id?: string;
    /** For a fact update these are the fact's from-state and to-state row IDs. */
    previous_revision_id: string | null;
    revision_id: string;
    from_state_id: string;
    to_state_id: string;
    operation: string;
    evidence_ids: string[];
    comparison_reason: string | null;
  }[];
  findings: {
    finding_id: string;
    requirement_id: string | null;
    fact_lineage_id?: string;
    revision_ids: string[];
    from_state_id: string;
    to_state_id: string;
    operation: string;
    category: string | null;
    application_status: string;
    semantic_status: string;
    comparison_reason: string;
    materiality: string;
    materiality_reason: string;
    evidence_ids: string[];
    superseded_by_finding_id: string | null;
  }[];
  summary: {
    reference: { summary_id: string; findings: { finding_ids: string[] } | null };
    finding_count: number;
    material_count: number;
    non_material_count: number;
    undetermined_count: number;
    text: string;
    coverage: { status: string; reasons: string[] };
    review_issue_ids: string[];
    descriptions: { finding_id: string; text: string; evidence_ids: string[] }[];
  };
  actions: {
    reference: {
      action_id: string;
      findings: { finding_ids: string[] } | null;
      issue_ids: string[];
    };
    scope: string;
    text: string;
  }[];
  current_issues: { id: string; kind: string; description: string; evidence_ids: string[] }[];
  current_coverage: {
    source_document_id: string;
    status: string;
    reason: string | null;
    unresolved_reference_ids: string[];
  }[];
  historical_issue_coverage: { status: string; reasons: string[] };
  historical_document_coverage: { status: string; reasons: string[] };
  proposal_selection: {
    status: string;
    items: {
      identity: string;
      run_id: string;
      source_document_id: string;
      proposal_index: number;
      application_status: string;
      review_status: string;
      proposal: {
        intent: string;
        category: string;
        target_description: string | null;
        section_hint: string | null;
        target_quote: string | null;
        previous_value: string | null;
        proposed_value: string | null;
        evidence: { page_number: number | null; quote: string | null }[];
        issue: string | null;
      };
    }[];
  };
};
export type Snapshot = State;
