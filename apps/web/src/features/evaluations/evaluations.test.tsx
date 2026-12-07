import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMemoryHistory, createRouter, RouterProvider } from '@tanstack/react-router';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { routeTree } from '@/routeTree.gen';
import type { CaseRecord, RunMethod } from './types';

const id = '44444444-4444-4444-8444-444444444444';
const metric = (value: number | null, numerator: number | null, denominator: number | null) => ({
  micro: { value, numerator, denominator },
  macro: { value, contributing_case_count: 1 },
});
const runSummary = (mode: string, status = 'completed') => ({
  id,
  mode,
  dataset_id: 'synthetic-sequences-v1',
  dataset_version: '2',
  dataset_fingerprint: 'abc',
  status,
  provider_kind: 'scripted_fake',
  protocol_version: 'p1',
  scoring_version: 's1',
  created_at: '2026-12-01T00:00:00Z',
  finished_at: null,
  artifact_sha256: 'sha',
  rescored_from_run_id: null,
});
const caseRecord = (strategy: string, sourceDocument: string, status: string) => ({
  case_id: 'deadline-change',
  method: strategy,
  condition: null,
  strategy,
  source_document: `pdfs/deadline-change/${sourceDocument}`,
  source_sha256: null,
  prediction: {},
  execution: { status, provider_calls: 1 },
  outcome: status === 'succeeded' ? 'succeeded' : status,
  failure_category: status === 'failed' ? 'provider_error' : null,
  failure_stage: status === 'failed' ? 'extraction' : null,
  decision_provenance: null,
  score: null,
  phase9_score: null,
  redaction: null,
  latency: 0.25,
  parsing_duration_seconds: null,
  duration_seconds: 0.25,
  provider_duration_seconds: 0.2,
  input_tokens: 10,
  output_tokens: 5,
  cached_input_tokens: null,
  reasoning_tokens: null,
  total_tokens: 15,
  provider_calls: 1,
  estimated_cost: {
    basis: 'estimated',
    value: null,
    currency: 'USD',
    unknown_reason: 'pricing_missing',
  },
  operational: {},
  outcomes: {
    status: 'available',
    documents: [],
    issues: [],
    expected_items: [],
    predicted_items: [],
  },
});
type FixtureRecord = Omit<CaseRecord, 'execution' | 'prediction' | 'outcomes'> & {
  execution: NonNullable<CaseRecord['execution']>;
  prediction: NonNullable<CaseRecord['prediction']>;
  outcomes: CaseRecord['outcomes'] & {
    documents: NonNullable<CaseRecord['outcomes']['documents']>;
    issues: NonNullable<CaseRecord['outcomes']['issues']>;
  };
};
type CaseFixture = {
  case_id: string;
  expected: {
    status: string;
    reason?: string;
    extractions?: Record<string, Record<string, unknown[]>>;
    states?: Record<string, unknown[]>;
    issues?: unknown[];
  };
  records: FixtureRecord[];
};
function detail(mode: 'extraction' | 'end_to_end', status = 'partial') {
  const view = {
    metrics: {
      normalized_value_correct: metric(null, 0, 0),
      evidence_reference_validity: metric(1, 2, 2),
      unsupported_claim_rate: 'not_applicable',
      precision: metric(0.5, 1, 2),
      'final.precision': metric(0.5, 1, 2),
      'final.recall': metric(0.5, 1, 2),
      'acceptance.far': metric(null, 0, 0),
      'evidence.reference_validity': metric(1, 2, 2),
      'issues.recall': metric(0.5, 1, 2),
    },
    case_count: 1,
    execution_coverage: 1,
  };
  const common = {
    id,
    mode,
    dataset: { id: 'synthetic-sequences-v1', version: '2', fingerprint: 'abc' },
    provider_kind: 'scripted_fake',
    protocol_version: 'p1',
    scoring_version: 's1',
    git: {},
    pricing_basis: null,
    extraction_reuse: null,
    execution: null,
    cases: [
      {
        case_id: 'deadline-change',
        cohort: 'synthetic',
        split: 'development',
        methods:
          mode === 'extraction'
            ? [
                {
                  method: 'native_pdf',
                  condition: null,
                  execution: 'completed',
                  failure_category: null,
                  failure_stage: null,
                  metrics: {
                    f1: { value: 0.5, numerator: 1, denominator: 2 },
                    precision: { value: 1, numerator: 6, denominator: 6 },
                  },
                  cost: {
                    basis: 'estimated',
                    value: null,
                    currency: 'USD',
                    unknown_reason: 'pricing_missing',
                  },
                },
                {
                  method: 'native_pdf',
                  condition: null,
                  execution: 'failed',
                  failure_category: 'provider_error',
                  failure_stage: 'extraction',
                  metrics: {
                    f1: { value: null, numerator: 0, denominator: 0 },
                    precision: { value: 0.75, numerator: 3, denominator: 4 },
                  },
                  cost: null,
                },
                {
                  method: 'native_pdf',
                  condition: null,
                  execution: 'partial',
                  failure_category: null,
                  failure_stage: null,
                  metrics: { f1: { value: 0.5, numerator: 1, denominator: 2 } },
                  cost: null,
                },
                {
                  method: 'parsed_document',
                  condition: null,
                  execution: 'completed',
                  failure_category: null,
                  failure_stage: null,
                  metrics: { f1: { value: 1, numerator: 1, denominator: 1 } },
                  cost: null,
                },
              ]
            : [
                {
                  method: 'tenderdiff',
                  condition: 'tenderdiff_policy_reviewer',
                  execution: 'partial',
                  failure_category: null,
                  failure_stage: null,
                  metrics: { 'operations.precision': { value: 0.5, numerator: 1, denominator: 2 } },
                  cost: {
                    basis: 'estimated',
                    value: null,
                    currency: 'USD',
                    unknown_reason: 'pricing_missing',
                  },
                },
              ],
      },
    ],
    limitations: ['V9 synthetic data only'],
    rescored_from_run_id: null,
    status,
    created_at: '2026-12-01T00:00:00Z',
    finished_at: '2026-12-01T00:00:01Z',
    redaction: { redacted_record_count: 0, rescore_supported: true },
    artifact_sha256: 'sha',
    configuration: {},
  };
  const aggregates =
    mode === 'extraction'
      ? {
          native_pdf: {
            synthetic: {
              development: {
                scored: view,
                all_cases: view,
                succeeded: 1,
                failed: 0,
                not_attempted: 0,
                planned_cases: 1,
                operational_totals: {},
                estimated_cost: null,
              },
            },
          },
        }
      : {
          llm_only_baseline: {
            baseline_unassisted: {
              synthetic: { development: { scored: view, all_cases: view } },
              synthetic_adversarial: { development: { scored: view, all_cases: view } },
            },
          },
          tenderdiff: {
            tenderdiff_policy_reviewer: {
              synthetic: { development: { scored: view, all_cases: view } },
              synthetic_adversarial: { development: { scored: view, all_cases: view } },
            },
            tenderdiff_oracle_reviewer: {
              synthetic: { development: { scored: view, all_cases: view } },
              synthetic_adversarial: { development: { scored: view, all_cases: view } },
            },
          },
        };
  const conditions =
    mode === 'extraction'
      ? []
      : [
          { condition: 'baseline_unassisted', label: 'LLM-only baseline' },
          { condition: 'tenderdiff_policy_reviewer', label: 'TenderDiff · policy reviewer' },
          {
            condition: 'tenderdiff_oracle_reviewer',
            label: 'TenderDiff · oracle reviewer · Oracle-assisted · upper bound',
          },
        ];
  return { ...common, conditions, aggregates };
}
function renderApp(
  path: string,
  selectedMode: 'extraction' | 'end_to_end' = 'extraction',
  options: {
    status?: string;
    empty?: boolean;
    exportResponse?: Response;
    expectedUnavailable?: boolean;
    noScoredCases?: boolean;
    outcomesUnavailable?: boolean;
    extractionCollectionOrder?: boolean;
    e2eExtraCollision?: boolean;
    outcomeRowsMissing?: boolean;
    metricNotApplicable?: boolean;
    noCases?: boolean;
    unknownScope?: boolean;
    longCohortSplit?: boolean;
    multipleRuns?: boolean;
    quietCompletedRun?: boolean;
    caveatOrder?: boolean;
    limitationsOnly?: boolean;
    fieldCaveatsOnly?: boolean;
    noMetricRecorded?: boolean;
    undefinedMetric?: boolean;
    structuredCaseSummaries?: boolean;
  } = {},
) {
  const summary = runSummary(selectedMode, options.status ?? 'partial');
  const data = detail(selectedMode, options.status ?? 'partial');
  const alternateId = '55555555-5555-4555-8555-555555555555';
  const alternateSummary = {
    ...summary,
    id: alternateId,
    status: 'failed',
    provider_kind: 'native',
    created_at: '2026-11-30T12:30:00Z',
  };
  const alternateData = {
    ...data,
    id: alternateId,
    status: 'failed',
    provider_kind: 'native',
  };
  if (options.structuredCaseSummaries && selectedMode === 'end_to_end') {
    const methods = data.cases[0]!.methods as unknown as RunMethod[];
    methods[0]!.metrics['operations.f1'] = 'not_applicable';
    methods.push({
      ...methods[0]!,
      condition: 'summary_percent',
      metrics: { 'operations.precision': { value: 1, numerator: 1, denominator: 1 } },
    });
    methods.push({ ...methods[0]!, condition: 'summary_missing', metrics: {} });
  }
  if (options.noCases) data.cases = [];
  if (options.unknownScope) {
    const scopedCase = data.cases[0] as { cohort: string | null; split: string | null };
    scopedCase.cohort = null;
    scopedCase.split = null;
  }
  if (options.longCohortSplit) {
    const scopedCase = data.cases[0] as { cohort: string | null; split: string | null };
    scopedCase.cohort = 'cohort'.repeat(20);
    scopedCase.split = 'split'.repeat(20);
  }
  if (options.quietCompletedRun) {
    data.status = 'completed';
    data.provider_kind = 'native';
    data.limitations = [];
  }
  if (options.caveatOrder) {
    data.redaction.redacted_record_count = 3;
    data.limitations = ['First limitation: keep this wording.', 'Second limitation, unchanged.'];
  }
  if (options.limitationsOnly) {
    data.status = 'completed';
    data.provider_kind = 'native';
    data.redaction.redacted_record_count = 0;
    data.limitations = ['A limitation without field caveats.'];
  }
  if (options.fieldCaveatsOnly) data.limitations = [];
  if (options.noMetricRecorded) {
    const extraction = data.aggregates['native_pdf'] as unknown as {
      synthetic: {
        development: {
          scored: { metrics: Record<string, unknown> };
          all_cases: { metrics: Record<string, unknown> };
        };
      };
    };
    Reflect.deleteProperty(
      extraction.synthetic.development.scored.metrics,
      'unsupported_claim_rate',
    );
    Reflect.deleteProperty(
      extraction.synthetic.development.all_cases.metrics,
      'unsupported_claim_rate',
    );
  }
  if (options.undefinedMetric && selectedMode === 'end_to_end') {
    const baseline = data.aggregates['llm_only_baseline'] as unknown as {
      baseline_unassisted: {
        synthetic: { development: { scored: { metrics: Record<string, unknown> } } };
      };
    };
    baseline.baseline_unassisted.synthetic.development.scored.metrics['final.precision'] = null;
  }
  if (options.metricNotApplicable && selectedMode === 'end_to_end') {
    const node = data.aggregates['llm_only_baseline']!.baseline_unassisted.synthetic
      .development as unknown as { scored: { metrics: Record<string, unknown> } };
    const metrics = Object.fromEntries(
      Object.entries(node.scored.metrics).filter(([key]) => key !== 'final.precision'),
    );
    node.scored = { ...node.scored, metrics };
  }
  if (options.noScoredCases) {
    const zeroCases = (node: unknown) => {
      if (!node || typeof node !== 'object') return;
      if ('case_count' in node) (node as { case_count: number }).case_count = 0;
      for (const value of Object.values(node)) zeroCases(value);
    };
    zeroCases(data.aggregates);
  }
  const caseData = (selectedMode === 'extraction'
    ? {
        case_id: 'deadline-change',
        expected: options.expectedUnavailable
          ? { status: 'unavailable', reason: 'dataset_unavailable' }
          : {
              status: 'available',
              extractions: {
                original: {
                  metadata: [
                    {
                      name: 'Tender title',
                      status: 'extracted',
                      extracted_value: 'Riverside Pump Station Renewal',
                    },
                    {
                      name: 'Submission deadline',
                      status: 'extracted',
                      extracted_value: '2027-04-30',
                    },
                  ],
                },
                'amendment-1': {
                  requirements: [
                    {
                      name: 'Submission deadline',
                      status: 'extracted',
                      extracted_value: '2027-05-21',
                    },
                  ],
                },
              },
            },
        records: [
          {
            ...caseRecord('parsed_document', 'amendment-1.pdf', 'failed'),
            prediction: {
              document_kind: 'amendment',
              requirements: [
                {
                  name: 'Submission deadline',
                  status: 'extracted',
                  extracted_value: '[redacted]',
                  evidence: [{ quote: '[redacted]', page_number: 1 }],
                },
              ],
            },
            phase9_score: {
              evidence_source_match: { value: 1, numerator: 6, denominator: 6 },
              evidence_reference_validity: { value: 1 },
            },
          },
          {
            ...caseRecord('native_pdf', 'original.pdf', 'succeeded'),
            prediction: {
              document_kind: 'original',
              metadata: [
                {
                  name: 'Tender title',
                  status: 'extracted',
                  extracted_value: 'Riverside Pump Station Renewal',
                  evidence: [
                    { quote: 'Tender title', page_number: 1 },
                    { document_id: 'original' },
                    {
                      document_id: 'redacted-table-context',
                      page_number: 2,
                      table_context: '[redacted]',
                    },
                  ],
                },
              ],
            },
            phase9_score: {
              evidence_source_match: { value: 1, numerator: 6, denominator: 6 },
              evidence_reference_validity: null,
            },
            outcomes: {
              status: 'available',
              expected_items: [{ collection: 'metadata', index: 0, outcome: 'correct' }],
              predicted_items: [
                {
                  collection: 'metadata',
                  index: 0,
                  outcome: 'correct',
                  expected: { collection: 'metadata', index: 0 },
                },
              ],
            },
          },
          {
            ...caseRecord('native_pdf', 'amendment-2.pdf', 'succeeded'),
            prediction: { document_kind: 'amendment', requirements: [] },
          },
        ],
      }
    : {
        case_id: 'deadline-change',
        expected: options.expectedUnavailable
          ? { status: 'unavailable', reason: 'fingerprint_mismatch' }
          : {
              status: 'available',
              states: {
                original: [
                  {
                    key: 'Submission deadline',
                    value: '2027-04-30',
                    evidence: [{ quote: '[redacted]' }],
                  },
                ],
              },
              issues: [
                {
                  kind: 'unverified_change',
                  keys: ['Submission deadline'],
                  description: 'Deadline evidence remains uncertain',
                },
              ],
            },
        records: [
          {
            ...caseRecord('llm_only_baseline', 'original.pdf', 'completed'),
            method: 'llm_only_baseline',
            condition: 'baseline_unassisted',
            prediction: {
              states: [
                [
                  {
                    name: 'Tender deadline',
                    value: 'April 30, 2027',
                    status: 'stated',
                    evidence: [{ quote: '[redacted]', document_id: 'original', page_number: 1 }],
                  },
                ],
              ],
            },
            outcomes: {
              status: 'available',
              documents: [
                {
                  document_id: 'original',
                  produced: true,
                  items: [
                    {
                      index: 0,
                      name: 'Tender deadline',
                      status: 'stated',
                      outcome: 'correct',
                      expected_key: 'Submission deadline',
                      value_match: 'alias',
                    },
                  ],
                  missing_keys: [],
                },
              ],
              issues: [
                {
                  index: 0,
                  document_id: 'amendment-1',
                  outcome: 'detected',
                  silent: false,
                  flag_index: 0,
                },
              ],
            },
          },
          {
            ...caseRecord('tenderdiff', 'original.pdf', 'failed'),
            condition: 'tenderdiff_policy_reviewer',
            execution: {
              ...caseRecord('tenderdiff', 'original.pdf', 'failed').execution,
              decisions: [
                {
                  condition: 'tenderdiff_policy_reviewer',
                  reviewer_version: 'policy-reviewer-v1',
                  decision: 'defer',
                  rationale: 'Acceptance policy requires deferral',
                },
                {
                  condition: 'tenderdiff_policy_reviewer',
                  reviewer_version: 'policy-reviewer-v1',
                  decision: 'defer',
                  rationale: 'Acceptance policy requires deferral',
                },
              ],
            },
            prediction: {
              candidates: [
                {
                  name: 'Submission deadline',
                  target_name: 'Tender deadline',
                  document_id: 'amendment-1',
                  collection: 'fact',
                  intent: 'update',
                  routing: 'review_required',
                  decision: 'deferred',
                  resolution: null,
                  verification: {
                    semantic: 'supported',
                    source_match: 'unique',
                    resolution: 'resolved',
                  },
                },
                {
                  name: 'Contract duration',
                  document_id: 'original',
                  collection: 'fact',
                  intent: null,
                  routing: 'policy_rejected',
                  decision: 'accepted',
                  resolution: 'resolved',
                  verification: { semantic: 'supported', source_match: 'unique' },
                },
              ],
              states: [[{ name: 'Contract duration', value: '18 months', status: 'stated' }]],
              flags: [
                {
                  kind: 'uncertain',
                  names: ['Submission deadline'],
                  origin: 'verification',
                  description: 'Source is ambiguous',
                  document_id: 'original',
                },
              ],
              operations: [
                {
                  name: 'Submission deadline',
                  intent: 'update',
                  value: '2027-05-21',
                  evidence: [{ quote: '[redacted]', document_id: 'amendment-1', page_number: 1 }],
                },
              ],
            },
            outcomes: {
              status: 'available',
              documents: [
                {
                  document_id: 'original',
                  produced: true,
                  items: [],
                  missing_keys: ['Submission deadline'],
                },
              ],
              issues: [
                {
                  index: 0,
                  document_id: 'amendment-1',
                  outcome: 'not_detected',
                  silent: false,
                  flag_index: null,
                },
              ],
            },
          },
          {
            ...caseRecord('tenderdiff', 'original.pdf', 'completed'),
            condition: 'tenderdiff_oracle_reviewer',
            prediction: {
              states: [
                [{ name: 'Submission deadline', value: '2027-04-30', status: 'stated' }],
                [{ name: 'Submission deadline', value: '2027-05-21', status: 'stated' }],
              ],
            },
            outcomes: {
              status: 'available',
              documents: [
                {
                  document_id: 'original',
                  produced: true,
                  items: [
                    {
                      index: 0,
                      name: 'Submission deadline',
                      status: 'stated',
                      outcome: 'correct',
                      expected_key: 'Submission deadline',
                      value_match: 'exact',
                    },
                  ],
                  missing_keys: [],
                },
              ],
              issues: [
                {
                  index: 0,
                  document_id: 'amendment-1',
                  outcome: 'detected',
                  silent: false,
                  flag_index: 0,
                },
              ],
            },
          },
        ],
      }) as unknown as CaseFixture;
  if (options.extractionCollectionOrder && selectedMode === 'extraction') {
    caseData.expected.extractions!['amendment-1'] = {
      proposals: [{ name: 'Suggested delivery term', value: '30 days' }],
      instructions: [{ name: 'Submission instructions', value: 'Submit online' }],
    };
    const parsed = caseData.records[0];
    parsed.outcome = 'succeeded';
    parsed.execution.status = 'succeeded';
    parsed.prediction = {
      document_kind: 'amendment',
      proposals: [{ name: 'Suggested delivery term', value: '30 days', status: 'extracted' }],
      instructions: [
        { name: 'Submission instructions', value: 'Submit online', status: 'extracted' },
      ],
    };
    parsed.outcomes = {
      status: 'available',
      documents: [],
      issues: [],
      expected_items: [{ collection: 'instructions', index: 0, outcome: 'correct' }],
      predicted_items: [
        {
          collection: 'instructions',
          index: 0,
          outcome: 'correct',
          expected: { collection: 'instructions', index: 0 },
        },
      ],
    };
  }
  if (options.e2eExtraCollision && selectedMode === 'end_to_end') {
    const records = caseData.records;
    records[0].prediction.states = [
      [
        { name: 'Tender deadline', value: 'April 30, 2027', status: 'stated' },
        { name: 'Extra from A', value: 'A only value', status: 'stated' },
      ],
    ];
    records[0].outcomes.documents[0].items = [
      {
        index: 0,
        name: 'Tender deadline',
        status: 'stated',
        outcome: 'correct',
        expected_key: 'Submission deadline',
        value_match: 'alias',
      },
      {
        index: 1,
        name: 'Extra from A',
        status: 'stated',
        outcome: 'extra',
        expected_key: null,
        value_match: null,
      },
    ];
    records[0].outcomes.documents[0].missing_keys = [];
    records[2].prediction.states = [
      [{ name: 'Submission deadline', value: 'B deadline value', status: 'stated' }],
    ];
    records[2].outcomes.documents[0].items = [
      {
        index: 0,
        name: 'Submission deadline',
        status: 'stated',
        outcome: 'correct',
        expected_key: 'Submission deadline',
        value_match: 'exact',
      },
    ];
    records[2].outcomes.documents[0].missing_keys = [];
  }
  if (options.outcomeRowsMissing && selectedMode === 'end_to_end') {
    for (const record of caseData.records) {
      for (const document of record.outcomes.documents ?? []) {
        document.items = [];
        document.missing_keys = [];
      }
      record.outcomes.issues = [];
    }
  }
  if (options.outcomesUnavailable)
    for (const record of (caseData as { records: { outcomes: CaseRecord['outcomes'] }[] }).records)
      record.outcomes = {
        status: 'unavailable',
        reason: 'score_mismatch',
      } as CaseRecord['outcomes'];
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes('/runs?mode='))
      return Promise.resolve(
        Response.json({
          runs: options.empty ? [] : [summary, ...(options.multipleRuns ? [alternateSummary] : [])],
        }),
      );
    if (url.endsWith(`/runs/${alternateId}`))
      return Promise.resolve(Response.json({ run: alternateData }));
    if (url.endsWith(`/runs/${id}`)) return Promise.resolve(Response.json({ run: data }));
    if (url.endsWith(`/runs/${id}/export`))
      return Promise.resolve(options.exportResponse ?? new Response('{}', { status: 503 }));
    if (url.includes(`/runs/${id}/cases/`)) return Promise.resolve(Response.json(caseData));
    throw new Error(`Unexpected request: ${url}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, fetchMock };
}
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe('Evaluations workspace', () => {
  it('shows export disabled on the demo evaluation screen', async () => {
    vi.stubEnv('VITE_APP_MODE', 'demo');
    renderApp('/evaluations/extraction');
    expect(await screen.findByRole('heading', { name: 'Method comparison' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Export run' })).toBeDisabled();
    expect(screen.getByText(/Empirical evaluation pending/)).toBeInTheDocument();
  });

  it('shows extraction metrics, preserves null and not-applicable, and labels scripted provider', async () => {
    renderApp('/evaluations/extraction');
    expect(await screen.findByRole('heading', { name: 'Method comparison' })).toBeInTheDocument();
    expect(screen.getByText('Value accuracy')).toBeInTheDocument();
    expect(screen.getAllByText(/n\/a/).length).toBeGreaterThan(0);
    expect(screen.getByText('Not applicable')).toBeInTheDocument();
    expect(
      screen.getByText(/Scripted fake provider: validates the pipeline, not model quality/),
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Run context' })).toBeInTheDocument();
    expect(screen.getByText(id)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Copy run ID' })).toBeInTheDocument();
    expect(screen.getByText('synthetic-sequences-v1 · v2')).toBeInTheDocument();
    expect(screen.getByText('p1')).toBeInTheDocument();
    expect(screen.getByText('s1')).toBeInTheDocument();
    expect(screen.getByText('synthetic · development')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Interpretation' })).toBeInTheDocument();
    expect(screen.getByText('Dec 1, 2026').closest('time')).toHaveAttribute(
      'dateTime',
      '2026-12-01T00:00:00Z',
    );
    expect(screen.getByText('V9 synthetic data only')).toBeInTheDocument();
    const caseLink = screen.getByRole('link', { name: /deadline-change/ });
    expect(caseLink).toHaveAttribute('href', expect.stringContaining(`run=${id}`));
    expect(caseLink).toHaveTextContent('90.0% 9/10');
    expect(caseLink).toHaveTextContent('Precision (2 of 3 documents)');
    expect(caseLink).not.toHaveTextContent('100.0% 6/6');
    const extractionResult = within(caseLink).getByText('90.0%').parentElement!;
    expect(extractionResult).toHaveTextContent('90.0% 9/10 · Precision (2 of 3 documents)');
    expect(within(extractionResult).getByText('9/10')).toHaveClass('text-muted-foreground');
    expect(extractionResult.children[2]).toHaveClass('text-muted-foreground');
    expect(extractionResult.children[2]).toHaveTextContent('Precision (2 of 3 documents)');
  });
  it('renders case summary states as whole values from structured metric parts', async () => {
    renderApp('/evaluations/end-to-end', 'end_to_end', { structuredCaseSummaries: true });
    const caseLink = await screen.findByRole('link', { name: /deadline-change/ });

    const notApplicable = within(caseLink).getByText('Not applicable');
    expect(notApplicable).toHaveClass('font-medium');
    expect(notApplicable.parentElement).toHaveTextContent('F1 Not applicable');

    const unavailable = within(caseLink)
      .getAllByText('n/a')
      .find(
        (element) =>
          element.classList.contains('font-medium') &&
          element.parentElement?.textContent === 'Metric n/a',
      )!;
    expect(unavailable).toHaveClass('font-medium');
    expect(unavailable.parentElement).toHaveTextContent('Metric n/a');

    const percent = within(caseLink)
      .getAllByText('100.0%')
      .find((element) => element.classList.contains('font-medium'))!;
    expect(percent.parentElement).toHaveTextContent('Operations precision 100.0%');
  });
  it('preserves caveat order and verbatim limitation text', async () => {
    renderApp('/evaluations/extraction', 'extraction', { caveatOrder: true });
    await screen.findByRole('heading', { name: 'Method comparison' });
    const caveats = screen.getByRole('region', { name: 'Interpretation' });
    expect(Array.from(caveats.querySelectorAll('dt')).map((label) => label.textContent)).toEqual([
      'Provider',
      'Redaction',
      'Run status',
    ]);
    expect(caveats).toHaveTextContent(
      'Scripted fake provider: validates the pipeline, not model quality',
    );
    expect(caveats).toHaveTextContent('Quotes redacted for 3 records; rescoring unavailable');
    expect(within(caveats).getByText('Partial')).toBeInTheDocument();
    expect(within(caveats).getByRole('heading', { name: 'Limitations (2)' })).toBeInTheDocument();
    expect(Array.from(caveats.querySelectorAll('ol li')).map((item) => item.textContent)).toEqual([
      'First limitation: keep this wording.',
      'Second limitation, unchanged.',
    ]);
  });
  it('keeps missing metric, undefined metric, macro, and oracle explanations', async () => {
    renderApp('/evaluations/extraction', 'extraction', { noMetricRecorded: true });
    await screen.findByRole('heading', { name: 'Method comparison' });
    expect(await screen.findAllByText('No metric recorded')).not.toHaveLength(0);

    cleanup();
    renderApp('/evaluations/end-to-end', 'end_to_end', { undefinedMetric: true });
    await screen.findAllByText('Final-state precision');
    const undefinedMetric = screen
      .getAllByRole('row', { name: /Final-state precision/ })[0]
      ?.querySelector('[tabindex="0"]');
    expect(undefinedMetric).not.toBeNull();
    fireEvent.focus(undefinedMetric!);
    expect(await screen.findByText('undefined: zero denominator')).toBeInTheDocument();

    const macro = screen
      .getAllByRole('row', { name: /Final-state recall/ })[0]
      ?.querySelector('[tabindex="0"]');
    expect(macro).not.toBeNull();
    fireEvent.focus(macro!);
    expect(await screen.findByText('Macro: 50.0%')).toBeInTheDocument();
    const oracleHelp = screen.getAllByRole('button', {
      name: 'About TenderDiff · oracle reviewer',
    })[0]!;
    fireEvent.focus(oracleHelp);
    expect(
      await screen.findByText('Uses ground truth; not system performance.'),
    ).toBeInTheDocument();
  });
  it('shows unknown scope labels and a truthful empty scope, and omits empty interpretation', async () => {
    renderApp('/evaluations/extraction', 'extraction', { unknownScope: true });
    await screen.findByRole('heading', { name: 'Method comparison' });
    expect(screen.getByText('Cohort unknown · Split unknown')).toBeInTheDocument();

    cleanup();
    renderApp('/evaluations/extraction', 'extraction', {
      noCases: true,
      quietCompletedRun: true,
    });
    await screen.findByText('No cases recorded');
    expect(screen.queryByRole('heading', { name: 'Interpretation' })).not.toBeInTheDocument();
  });
  it('renders limitations without an empty caveat list or divider', async () => {
    renderApp('/evaluations/extraction', 'extraction', { limitationsOnly: true });
    const interpretation = await screen.findByRole('region', { name: 'Interpretation' });
    expect(interpretation.querySelector('dl')).not.toBeInTheDocument();
    expect(
      within(interpretation).getByRole('heading', { name: 'Limitations (1)' }),
    ).toBeInTheDocument();
    expect(interpretation.querySelector('div.border-t')).not.toBeInTheDocument();
  });
  it('omits the limitations heading when there are only field caveats', async () => {
    renderApp('/evaluations/extraction', 'extraction', { fieldCaveatsOnly: true });
    const interpretation = await screen.findByRole('region', { name: 'Interpretation' });
    expect(interpretation.querySelector('dl')).toBeInTheDocument();
    expect(
      within(interpretation).queryByRole('heading', { name: /Limitations/ }),
    ).not.toBeInTheDocument();
  });
  it('shows a two-line run option with selected state, date/time, provider, and status', async () => {
    renderApp('/evaluations/extraction');
    await screen.findByRole('heading', { name: 'Method comparison' });
    const trigger = screen.getByRole('combobox', { name: 'Experiment run' });
    expect(trigger).toHaveTextContent('44444444');
    expect(trigger).toHaveTextContent('Dec 1, 2026, 00:00 UTC');
    expect(trigger).toHaveTextContent('Partial');
    expect(trigger).toHaveTextContent('Scripted fake');
    fireEvent.click(trigger);
    const option = await screen.findByRole('option', { name: new RegExp(id) });
    expect(option).toHaveAttribute('aria-selected', 'true');
    expect(option).toHaveAttribute('data-state', 'checked');
    expect(option).toHaveTextContent('Dec 1, 2026, 00:00 UTC');
    expect(option).toHaveTextContent('Partial');

    cleanup();
    renderApp('/evaluations/extraction', 'extraction', { status: 'failed' });
    await screen.findByRole('heading', { name: 'Method comparison' });
    fireEvent.click(screen.getByRole('combobox', { name: 'Experiment run' }));
    expect(await screen.findByRole('option', { name: new RegExp(id) })).toHaveTextContent('Failed');
  });
  it('allows long cohort and split tags to wrap within the case row', async () => {
    renderApp('/evaluations/extraction', 'extraction', { longCohortSplit: true });
    const cohort = 'cohort'.repeat(20);
    const split = 'split'.repeat(20);
    const tag = await screen.findByText(`${cohort} / ${split}`);
    expect(tag).toHaveClass('block', 'w-fit', 'max-w-full', 'wrap-anywhere');
  });
  it('shows end-to-end methods and the oracle upper-bound label', async () => {
    renderApp('/evaluations/end-to-end', 'end_to_end');
    expect(await screen.findAllByText('LLM-only baseline')).not.toHaveLength(0);
    expect(screen.getAllByText(/Oracle-assisted · upper bound/).length).toBeGreaterThan(0);
    expect(screen.getAllByText('Final-state precision')).not.toHaveLength(0);
    expect(screen.getByRole('link', { name: /Operations precision/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show all metrics' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
    const caseView = screen.getByRole('group', { name: 'Case view' });
    const scoredButton = screen.getByRole('button', { name: 'Scored' });
    const allCasesButton = screen.getByRole('button', { name: 'All cases' });
    expect(caseView).toBeInTheDocument();
    expect(scoredButton).toHaveAttribute('type', 'button');
    expect(scoredButton).toHaveAttribute('aria-pressed', 'true');
    expect(allCasesButton).toHaveAttribute('type', 'button');
    expect(allCasesButton).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(allCasesButton);
    expect(allCasesButton).toHaveAttribute('aria-pressed', 'true');
    expect(scoredButton).toHaveAttribute('aria-pressed', 'false');
    const allMetrics = screen.getByRole('button', { name: 'Show all metrics' });
    fireEvent.click(allMetrics);
    expect(screen.getByRole('button', { name: 'Show headline metrics' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    expect(screen.getAllByRole('button', { name: 'About Final-state precision' })).not.toHaveLength(
      0,
    );
    expect(
      screen.getAllByRole('button', { name: 'About TenderDiff · oracle reviewer' }),
    ).not.toHaveLength(0);
    expect(screen.queryByRole('button', { name: 'Metric definition' })).not.toBeInTheDocument();
    expect(
      screen
        .getAllByRole('row', { name: /Final-state precision/ })
        .some((row) => row.textContent?.includes('50.0% 1/2 n=1')),
    ).toBe(true);
    expect(
      screen.getAllByRole('heading', {
        name: 'Cohort: synthetic · Split: development',
        level: 3,
      }),
    ).toHaveLength(2);
    const diagnosticSection = screen.getByRole('heading', { name: 'TenderDiff diagnostics' })
      .parentElement?.parentElement?.parentElement;
    const diagnosticTables = Array.from(diagnosticSection?.querySelectorAll('table') ?? []);
    expect(diagnosticTables).toHaveLength(2);
    for (const table of diagnosticTables) {
      expect(
        Array.from(table.querySelectorAll('thead th')).map((header) => header.textContent),
      ).not.toContain('LLM-only baseline');
      expect(table.querySelector('.sr-only')).toBeNull();
    }
    expect(
      screen.getAllByRole('table').filter((table) => table.textContent?.includes('Review Burden')),
    ).toHaveLength(2);
    for (const table of screen.getAllByRole('table')) {
      expect(table).toHaveClass('table-fixed');
      expect(table.querySelector('colgroup col')).toHaveClass('w-52');
      expect(table.querySelector('colgroup col[span]')).not.toHaveClass('w-48');
    }
    expect(screen.queryByText('No baseline counterpart')).not.toBeInTheDocument();
    expect(screen.queryByText('tenderdiff_policy_reviewer')).not.toBeInTheDocument();
  });
  it('renders aggregate cohort and repeated strategy rows without React key warnings', async () => {
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {});
    renderApp('/evaluations/extraction');
    await screen.findByRole('heading', { name: 'Method comparison' });
    cleanup();
    renderApp('/evaluations/end-to-end', 'end_to_end');
    await screen.findAllByText('Final-state precision');
    expect(errors.mock.calls.flat().join(' ')).not.toMatch(/same key|unique key/i);
  });
  it('shows a partial run and exports with one request through the API URL', async () => {
    const { fetchMock } = renderApp('/evaluations/extraction');
    expect(await screen.findAllByText('Partial')).not.toHaveLength(0);
    fireEvent.click(screen.getByRole('link', { name: /Export run/ }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(`/api/evaluations/runs/${id}/export`),
    );
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes('/export'))).toHaveLength(1);
  });
  it('shows an inline message when export fails', async () => {
    const { fetchMock } = renderApp('/evaluations/extraction');
    const exportButton = await screen.findByRole('link', { name: /Export run/ });
    fireEvent.click(exportButton);
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(`/api/evaluations/runs/${id}/export`),
    );
    expect(await screen.findByRole('alert')).toHaveTextContent('Run export failed. Try again.');
  });
  it('downloads a successful export using the response filename', async () => {
    const createObjectURL = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:evaluation');
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    const { fetchMock } = renderApp('/evaluations/extraction', 'extraction', {
      exportResponse: new Response('{"ok":true}', {
        headers: { 'Content-Disposition': 'attachment; filename="run.json"' },
      }),
    });
    fireEvent.click(await screen.findByRole('link', { name: /Export run/ }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(`/api/evaluations/runs/${id}/export`),
    );
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(createObjectURL.mock.calls[0]?.[0]).toHaveProperty('size', 11);
    expect(createObjectURL.mock.calls[0]?.[0]).toHaveProperty('type', 'text/plain;charset=utf-8');
    expect(click.mock.contexts[0]).toHaveProperty('download', 'run.json');
  });
  it('masks redacted quotations in case details and displays the lineage', async () => {
    renderApp(`/evaluations/extraction/runs/${id}/cases/deadline-change`);
    expect(await screen.findAllByText('Quote redacted')).not.toHaveLength(0);
    expect(screen.queryByText('[redacted]')).not.toBeInTheDocument();
    const evidence = screen
      .getAllByRole('heading', { name: 'Evidence references' })
      .map((heading) => heading.closest('section'))
      .find((section) => section?.textContent?.includes('redacted-table-context'));
    expect(evidence).toHaveTextContent('Quote redacted');
    expect(evidence).not.toHaveTextContent('[redacted]');
    expect(screen.getAllByText('original').length).toBeGreaterThan(0);
    const detailTables = screen.getAllByRole('table');
    expect(detailTables[0]).toHaveTextContent('Tender title');
    expect(detailTables[1]).toHaveTextContent('2027-05-21');
    expect(screen.getByText('Parsed document')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /amendment-2/ })).toBeInTheDocument();
    expect(screen.getAllByText('Tender title')).not.toHaveLength(0);
    expect(screen.getAllByText('Riverside Pump Station Renewal')).not.toHaveLength(0);
    expect(screen.getByText('Failed')).toBeInTheDocument();
    expect(screen.getAllByText('Evidence checks')).not.toHaveLength(0);
    const checks = screen.getAllByRole('heading', { name: 'Evidence checks' });
    expect(
      checks.some((heading) => heading.parentElement?.textContent?.includes('100.0% 6/6')),
    ).toBe(true);
    expect(checks.some((heading) => heading.parentElement?.textContent?.includes('n/a'))).toBe(
      true,
    );
    expect(screen.getAllByText('Technical details')).not.toHaveLength(0);
    expect(screen.getAllByText('Quote redacted')).not.toHaveLength(0);
    expect(screen.getAllByText('No quote recorded')).not.toHaveLength(0);
    expect(screen.getAllByText(/Page not recorded/)).not.toHaveLength(0);
    const execution = screen
      .getAllByRole('heading', { name: 'Execution and failure' })
      .map((heading) => heading.closest('section'))
      .find((section) => section?.textContent?.includes('Completed'));
    expect(execution).toHaveTextContent('Failure categoryNoneStageNoneDetailNone');
    expect(screen.getAllByRole('columnheader', { name: 'Expected value' })).not.toHaveLength(0);
    expect(
      screen.getAllByRole('table').some((table) => table.textContent?.includes('Correct')),
    ).toBe(true);
  });
  it('shows extraction predictions and document lineage when expected data is unavailable', async () => {
    renderApp(`/evaluations/extraction/runs/${id}/cases/deadline-change`, 'extraction', {
      expectedUnavailable: true,
    });
    expect(
      await screen.findByText(/Expected data unavailable: Dataset unavailable/),
    ).toBeInTheDocument();
    const sourceHeadings = screen.getAllByRole('heading', { level: 2 });
    const original = sourceHeadings.find((heading) => heading.textContent?.includes('original'));
    const amendment = sourceHeadings.find((heading) =>
      heading.textContent?.includes('amendment-1'),
    );
    expect(original).toBeTruthy();
    expect(amendment).toBeTruthy();
    expect(
      original!.compareDocumentPosition(amendment!) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(screen.getAllByText('Tender title').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Submission deadline').length).toBeGreaterThan(0);
    expect(screen.getByText('Riverside Pump Station Renewal')).toBeInTheDocument();
    expect(screen.getAllByText('Quote redacted')).not.toHaveLength(0);
    expect(screen.getByText('No candidates extracted')).toBeInTheDocument();
    expect(screen.getByText('A1')).toBeInTheDocument();
    expect(screen.getByText('A2')).toBeInTheDocument();
    expect(screen.getAllByText('Expected unavailable')).not.toHaveLength(0);
    for (const label of ['Correct', 'Missing', 'Wrong value', 'Extra'])
      expect(screen.queryByText(label)).not.toBeInTheDocument();
  });
  it('shows predicted states and flags without expected outcomes when expected data is unavailable', async () => {
    renderApp(`/evaluations/end-to-end/runs/${id}/cases/deadline-change`, 'end_to_end', {
      expectedUnavailable: true,
      outcomesUnavailable: true,
    });
    expect(
      await screen.findByText(/Expected data unavailable: Dataset fingerprint changed/),
    ).toBeInTheDocument();
    expect(
      screen.getAllByText(
        'Expected issues unavailable (Dataset fingerprint changed (fingerprint_mismatch)).',
      ),
    ).not.toHaveLength(0);
    expect(screen.queryByText('No expected issues.')).not.toBeInTheDocument();
    expect(screen.getAllByText('Tender deadline').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Not predicted').length).toBeGreaterThan(0);
    expect(screen.getAllByText('2027-05-21')).not.toHaveLength(0);
    expect(screen.getByText(/uncertain: Submission deadline/)).toBeInTheDocument();
    expect(screen.getAllByText('No predicted state').length).toBeGreaterThan(0);
    for (const heading of [
      'Applied operations',
      'Decision provenance',
      'Execution and failure',
      'Operational measurements',
      'Evidence references',
    ])
      expect(screen.getAllByRole('heading', { name: heading })).not.toHaveLength(0);
    for (const label of ['Correct', 'Missing', 'Wrong value', 'Extra', 'Detected', 'Not detected'])
      expect(screen.queryByText(label)).not.toBeInTheDocument();
  });
  it('preserves the selected run in case detail return links and breadcrumb', async () => {
    const { router } = renderApp(
      `/evaluations/extraction/runs/${id}/cases/deadline-change?run=${id}`,
    );
    await screen.findByRole('heading', { name: 'deadline-change' });
    const backLink = screen.getByRole('link', { name: 'Go back to Evaluations' });
    const breadcrumb = screen.getByRole('link', { name: id.slice(0, 8) });
    expect(backLink).toHaveAttribute('href', expect.stringContaining(`run=${id}`));
    expect(breadcrumb).toHaveAttribute('href', expect.stringContaining(`run=${id}`));
    fireEvent.click(backLink);
    await waitFor(() => expect(router.state.location.search).toEqual({ run: id }));
  });
  it('shows a case outcome label for expected and predicted state values', async () => {
    renderApp(`/evaluations/end-to-end/runs/${id}/cases/deadline-change`, 'end_to_end');
    expect(await screen.findAllByText('Correct')).not.toHaveLength(0);
    expect(screen.getByText('Predicted as Tender deadline')).toBeInTheDocument();
    expect(screen.getByText(/alias value/)).toBeInTheDocument();
    expect(screen.queryByText('Wrong value')).not.toBeInTheDocument();
    expect(screen.queryByText('Extra')).not.toBeInTheDocument();
    expect(
      screen
        .getAllByRole('row', { name: /Submission deadline/ })
        .some((row) => row.textContent?.includes('Predicted as Tender deadline')),
    ).toBe(true);
    expect(screen.getByText('Decision provenance')).toBeInTheDocument();
    const provenance = screen
      .getByRole('heading', { name: 'Decision provenance' })
      .closest('section');
    expect(provenance).toHaveTextContent('TenderDiff · policy reviewer');
    expect(provenance).toHaveTextContent('Submission deadline');
    expect(provenance).toHaveTextContent('Tender deadline');
    expect(provenance).toHaveTextContent('A1');
    expect(provenance).toHaveTextContent('Review Required');
    expect(provenance).toHaveTextContent('Unique');
    expect(provenance).toHaveTextContent('Reviewer decisions');
    expect(provenance).toHaveTextContent('policy-reviewer-v1');
    expect(provenance).toHaveTextContent('Acceptance policy requires deferral');
    expect(provenance).toHaveTextContent('2');
    expect(provenance).toHaveTextContent('Not recorded');
    expect(provenance?.querySelectorAll('table tbody tr')).toHaveLength(3);
    expect(screen.getAllByText('Not predicted')).not.toHaveLength(0);
    expect(screen.getAllByText('Missing')).not.toHaveLength(0);
    expect(screen.getAllByText('LLM-only baseline')).not.toHaveLength(0);
    expect(screen.queryByText('[redacted]')).not.toBeInTheDocument();
  });

  it('matches extraction outcomes by collection and local index', async () => {
    renderApp(`/evaluations/extraction/runs/${id}/cases/deadline-change`, 'extraction', {
      extractionCollectionOrder: true,
    });
    await screen.findByRole('heading', { name: 'deadline-change' });
    const proposalRow = screen.getByRole('row', { name: /Suggested delivery term/ });
    const instructionRow = screen.getByRole('row', { name: /Submission instructions/ });
    expect(proposalRow).toHaveTextContent('Not scored per item');
    expect(proposalRow).not.toHaveTextContent('Missing');
    expect(instructionRow).toHaveTextContent('Correct');
  });

  it('keeps unmatched end-to-end items scoped to their method', async () => {
    renderApp(`/evaluations/end-to-end/runs/${id}/cases/deadline-change`, 'end_to_end', {
      e2eExtraCollision: true,
    });
    await screen.findByRole('heading', { name: 'deadline-change' });
    const expectedRow = screen
      .getAllByRole('row', { name: /Submission deadline/ })
      .find((row) => row.textContent?.includes('B deadline value'))!;
    const extraRow = screen.getByRole('row', { name: /Extra from A/ });
    expect(expectedRow).toHaveTextContent('B deadline value');
    expect(expectedRow).not.toHaveTextContent('A only value');
    expect(extraRow).toHaveTextContent('A only value');
    expect(extraRow).not.toHaveTextContent('B deadline value');
  });

  it('does not fabricate issue or state outcomes when a row outcome is absent', async () => {
    renderApp(`/evaluations/end-to-end/runs/${id}/cases/deadline-change`, 'end_to_end', {
      outcomeRowsMissing: true,
    });
    await screen.findByRole('heading', { name: 'deadline-change' });
    const expectedRow = screen
      .getAllByRole('row', { name: /Submission deadline/ })
      .find((row) => row.querySelector('th[scope="row"]')?.textContent === 'Submission deadline')!;
    expect(expectedRow).not.toHaveTextContent('Missing');
    expect(expectedRow).not.toHaveTextContent('Correct');
    for (const description of screen.getAllByText('Deadline evidence remains uncertain')) {
      expect(description.closest('li')).not.toHaveTextContent('Not detected');
      expect(description.closest('li')).not.toHaveTextContent('Detected');
    }
  });

  it('shows unavailable outcomes without hiding predictions', async () => {
    renderApp(`/evaluations/end-to-end/runs/${id}/cases/deadline-change`, 'end_to_end', {
      outcomesUnavailable: true,
    });
    expect(
      await screen.findByText(
        'LLM-only baseline: Outcome unavailable (Score mismatch (score_mismatch))',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'TenderDiff · policy reviewer: Outcome unavailable (Score mismatch (score_mismatch))',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('April 30, 2027')).toBeInTheDocument();
    expect(screen.queryByText('Wrong value')).not.toBeInTheDocument();
  });

  it('shows no scored cases for a zero-case aggregate view', async () => {
    renderApp('/evaluations/end-to-end', 'end_to_end', { noScoredCases: true });
    expect(await screen.findAllByText('No scored cases')).not.toHaveLength(0);
  });
  it('shows not applicable when a metric is absent for one scored method', async () => {
    renderApp('/evaluations/end-to-end', 'end_to_end', { metricNotApplicable: true });
    await screen.findAllByText('Final-state precision');
    const metricRow = screen
      .getAllByRole('row', { name: /Final-state precision/ })
      .find((row) => row.textContent?.includes('Not applicable'));
    expect(metricRow).toBeDefined();
  });

  it('labels failed runs and provides the generic CLI command for an empty mode', async () => {
    renderApp('/evaluations/extraction', 'extraction', { status: 'failed' });
    expect(await screen.findAllByText('Failed')).not.toHaveLength(0);
  });
  it('shows the empty state command without a run action', async () => {
    renderApp('/evaluations/extraction', 'extraction', { empty: true });
    expect(
      await screen.findByRole('heading', { name: 'No experiment runs yet' }),
    ).toBeInTheDocument();
    expect(screen.getByText(/python -m app\.evaluation run --mode extraction/)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Export run/ })).not.toBeInTheDocument();
  });
  it('keeps Evaluations active on nested paths', async () => {
    renderApp('/evaluations/extraction');
    const nav = await screen.findByRole('link', { name: 'Evaluations' });
    await waitFor(() => expect(nav).toHaveAttribute('aria-current', 'page'));
  });
  it('updates the run query and selector value when another run is selected', async () => {
    const { router } = renderApp('/evaluations/extraction', 'extraction', { multipleRuns: true });
    await screen.findByRole('heading', { name: 'Method comparison' });
    const trigger = screen.getByRole('combobox', { name: 'Experiment run' });
    fireEvent.click(trigger);
    fireEvent.click(
      await screen.findByRole('option', { name: /55555555-5555-4555-8555-555555555555/ }),
    );

    await waitFor(() =>
      expect(router.state.location.search).toMatchObject({
        run: '55555555-5555-4555-8555-555555555555',
      }),
    );
    await waitFor(() => expect(trigger).toHaveTextContent('55555555'));
    expect(trigger).toHaveTextContent('Failed');
    expect(trigger).toHaveTextContent('Nov 30, 2026, 12:30 UTC');
    expect(trigger).toHaveTextContent('Native');
  });
});
