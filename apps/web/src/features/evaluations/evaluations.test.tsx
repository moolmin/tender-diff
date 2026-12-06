import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMemoryHistory, createRouter, RouterProvider } from '@tanstack/react-router';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { routeTree } from '@/routeTree.gen';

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
});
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
  } = {},
) {
  const summary = runSummary(selectedMode, options.status ?? 'partial');
  const data = detail(selectedMode, options.status ?? 'partial');
  const caseData =
    selectedMode === 'extraction'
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
                      name: 'Submission deadline',
                      value: '2027-04-30',
                      status: 'stated',
                      evidence: [{ quote: '[redacted]', document_id: 'original', page_number: 1 }],
                    },
                  ],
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
                states: [[]],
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
            },
          ],
        };
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes('/runs?mode='))
      return Promise.resolve(Response.json({ runs: options.empty ? [] : [summary] }));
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
  vi.restoreAllMocks();
});

describe('Evaluations workspace', () => {
  it('shows extraction metrics, preserves null and not-applicable, and labels scripted provider', async () => {
    renderApp('/evaluations/extraction');
    expect(await screen.findByRole('heading', { name: 'Method comparison' })).toBeInTheDocument();
    expect(screen.getByText('Value accuracy')).toBeInTheDocument();
    expect(screen.getAllByText('n/a').length).toBeGreaterThan(0);
    expect(screen.getByText('Not applicable')).toBeInTheDocument();
    expect(
      screen.getByText(/Scripted fake provider: validates the pipeline, not model quality/),
    ).toBeInTheDocument();
    expect(screen.getByText('V9 synthetic data only')).toBeInTheDocument();
    const caseLink = screen.getByRole('link', { name: /deadline-change/ });
    expect(caseLink).toHaveAttribute('href', expect.stringContaining(`run=${id}`));
    expect(caseLink).toHaveTextContent('90.0% 9/10');
    expect(caseLink).toHaveTextContent('Precision (2 of 3 documents)');
    expect(caseLink).not.toHaveTextContent('100.0% 6/6');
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
    expect(
      screen.getAllByRole('table').filter((table) => table.textContent?.includes('Review Burden')),
    ).toHaveLength(2);
    expect(screen.getByRole('group', { name: 'Case view' })).toBeInTheDocument();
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
    expect(
      screen.getAllByRole('table').some((table) => table.textContent?.includes('Quote redacted')),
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
    expect(screen.getAllByText('Submission deadline').length).toBeGreaterThan(0);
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
});
