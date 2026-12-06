/* eslint-disable @typescript-eslint/no-explicit-any -- The API's persisted aggregate and artifact payloads are intentionally nested dictionaries. */
export type Mode = 'extraction' | 'end_to_end';
export type RunStatus = 'completed' | 'partial' | 'failed';
export type ExecutionStatus = 'completed' | 'partial' | 'failed' | 'unavailable' | 'unknown';
export type MetricResponse = {
  numerator: number | null;
  denominator: number | null;
  value: number | null;
};
export type MetricValue =
  | {
      micro?: {
        value: number | null;
        numerator: number | null;
        denominator: number | null;
        precision?: unknown;
        recall?: unknown;
      };
      macro?: { value: number | null; contributing_case_count: number };
    }
  | 'not_applicable'
  | null;
export type RunSummary = {
  id: string;
  mode: Mode;
  dataset_id: string;
  dataset_version: string;
  dataset_fingerprint: string;
  status: RunStatus;
  provider_kind: string;
  protocol_version: string;
  scoring_version: string;
  created_at: string;
  finished_at: string | null;
  artifact_sha256: string;
  rescored_from_run_id: string | null;
};
export type RunMethod = {
  method: string;
  condition: string | null;
  execution: ExecutionStatus;
  failure_category: string | null;
  failure_stage: string | null;
  metrics: Record<string, MetricResponse | 'not_applicable' | null>;
  cost: { basis?: string; value: number | null; currency?: string; unknown_reason?: string } | null;
};
export type RunCase = {
  case_id: string;
  cohort: string | null;
  split: string | null;
  methods: RunMethod[];
};
export type RunDetail = {
  id: string;
  mode: Mode;
  dataset: { id: string; version: string; fingerprint: string };
  provider_kind: string;
  protocol_version: string;
  scoring_version: string;
  git: Record<string, unknown>;
  conditions: unknown;
  pricing_basis: Record<string, unknown> | null;
  extraction_reuse: unknown;
  execution: { executed_via: 'cli'; command: string | string[] } | null;
  aggregates: Record<string, any>;
  cases: RunCase[];
  limitations: unknown[];
  rescored_from_run_id: string | null;
  status: RunStatus;
  created_at: string;
  finished_at: string;
  redaction: {
    redacted_record_count?: number;
    rescore_supported?: boolean;
    [key: string]: unknown;
  };
  artifact_sha256: string;
  configuration: Record<string, unknown>;
};
export type CaseRecord = {
  case_id: string;
  method: string | null;
  condition: string | null;
  strategy: string | null;
  source_document: string | null;
  source_sha256: string | null;
  prediction: Record<string, any> | null;
  execution: Record<string, any> | null;
  outcome: string | null;
  failure_category: string | null;
  failure_stage: string | null;
  decision_provenance: any;
  score: Record<string, any> | null;
  phase9_score: Record<string, any> | null;
  outcomes: {
    status: 'available' | 'unavailable';
    reason?:
      | 'dataset_unavailable'
      | 'fingerprint_mismatch'
      | 'scoring_version_mismatch'
      | 'prediction_unavailable'
      | 'prediction_unparseable'
      | 'score_mismatch'
      | null;
    documents?: {
      document_id: string;
      produced: boolean;
      items: {
        index: number;
        name: string;
        status: string;
        outcome: string;
        expected_key: string | null;
        value_match: string | null;
      }[];
      missing_keys: string[];
    }[];
    issues?: {
      index: number;
      document_id: string;
      outcome: string;
      silent: boolean;
      flag_index: number | null;
    }[];
    expected_items?: { collection: string; index: number; outcome: string }[];
    predicted_items?: {
      collection: string;
      index: number;
      outcome: string;
      expected: { collection: string; index: number } | null;
    }[];
  };
  redaction: Record<string, any> | null;
  latency: any;
  parsing_duration_seconds: number | null;
  duration_seconds: number | null;
  provider_duration_seconds: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cached_input_tokens: number | null;
  reasoning_tokens: number | null;
  total_tokens: number | null;
  provider_calls: number | null;
  estimated_cost: Record<string, any> | null;
  operational: Record<string, any>;
};
export type CaseDetail = { case_id: string; records: CaseRecord[]; expected: Record<string, any> };
