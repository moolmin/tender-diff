import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DecisionForm } from './DecisionForm';
import { DecisionHistory } from './DecisionHistory';
import { ReviewSections } from './ReviewSections';
import type { VerificationExecution } from '@/features/verification/types';
import { verificationKeys } from '@/features/verification/api';
import * as reviewApi from '@/features/review/api';
import { ApiError } from '@/lib/api/client';
import { TooltipProvider } from '@/components/ui/tooltip';
import type { ExtractionArtifact, ExtractionRunResponse } from '@/features/documents/types';

const tender = '11111111-1111-4111-8111-111111111111';
const doc = '22222222-2222-4222-8222-222222222222';
const runId = '33333333-3333-4333-8333-333333333333';
const execId = '55555555-5555-4555-8555-555555555555';
const sha = 'a'.repeat(64);
const run: ExtractionRunResponse = {
  id: runId,
  source_document_id: doc,
  source_sha256: sha,
  document_kind: 'original',
  strategy: 'native_pdf',
  outcome: 'success',
  prompt_version: null,
  normalization_version: null,
  requested_model: null,
  returned_model: null,
  started_at: '',
  finished_at: '',
  duration_seconds: 0,
  input_tokens: null,
  output_tokens: null,
  cached_input_tokens: null,
  reasoning_tokens: null,
  total_tokens: null,
  artifact_available: true,
  artifact_sha256: sha,
  artifact_size_bytes: 1,
  failure_code: null,
  failure_stage: null,
  failure_validation_errors: null,
};
const selectedDoc = {
  id: doc,
  tender_id: tender,
  kind: 'original' as const,
  amendment_order: null,
  filename: 'source.pdf',
  content_sha256: sha,
  published_at: null,
};
const conflictId = 'c'.repeat(64);
const conflictBody = {
  identity: conflictId,
  field_key: 'requirements.bid_amount',
  inputs: [
    {
      input_id: '88888888-8888-4888-8888-888888888888',
      source_document_id: doc,
      candidate: { collection: 'requirements', candidate_index: 0, evidence_index: 0 },
      verification_id: execId,
      decision_id: 'decision-1',
    },
    {
      input_id: '99999999-9999-4999-8999-999999999999',
      source_document_id: doc,
      candidate: { collection: 'requirements', candidate_index: 1, evidence_index: 0 },
      verification_id: execId,
      decision_id: 'decision-2',
    },
  ],
};
const selectedDecision = {
  id: 'decision-1',
  decision: {
    decision: 'accept',
    rationale: 'accepted',
    decided_at: '2025-01-01T00:00:00Z',
    reviewer: 'reviewer',
  },
};
const baselineRequest = {
  tender_id: tender,
  source_document_id: doc,
  source_sha256: sha,
  extraction_run_id: runId,
  extraction_artifact_sha256: sha,
  acceptances: [
    {
      verification: execution().verification.inputs,
      verification_id: execId,
      decision_id: 'decision-1',
    },
  ],
};
function execution(overrides: Partial<VerificationExecution> = {}): VerificationExecution {
  return {
    id: execId,
    tender_id: tender,
    record_sequence: 1,
    recorded_at: '2026-01-01T00:00:00Z',
    verification: {
      policy_version: 'v',
      inputs: {
        extraction_run_id: runId,
        extraction_artifact_sha256: sha,
        document_kind: 'original',
        candidate: { collection: 'requirements', candidate_index: 0, evidence_index: 0 },
        source_document_id: doc,
        source_sha256: sha,
        parse_artifact: null,
      },
      resolution: { status: 'resolved', diagnostic: null },
      source_match: { status: 'unique', diagnostic: null, locations: [] },
      semantic: { status: 'supported', rule_id: 'rule', diagnostic: null },
    },
    policy: {
      status: 'eligible_for_human_decision',
      reason: 'eligible',
      verification_policy_version: 'v',
    },
    ...overrides,
  };
}
function harness(ui: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: 1, retryDelay: 0 } },
  });
  return render(
    <TooltipProvider>
      <QueryClientProvider client={client}>{ui}</QueryClientProvider>
    </TooltipProvider>,
  );
}
function DecisionObserver({ id }: { id: string }) {
  const query = useQuery({
    queryKey: verificationKeys.decisions(tender, id),
    queryFn: async () => {
      const response = await fetch(
        `/api/tenders/${tender}/verification-executions/${id}/decisions`,
      );
      return response.json();
    },
  });
  return <span data-testid="history-loads">{query.data ? 'loaded' : 'loading'}</span>;
}
function withObserver(item: VerificationExecution) {
  return (
    <>
      <DecisionObserver id={item.id} />
      <DecisionForm tenderId={tender} execution={item} />
    </>
  );
}
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe('original review and baseline acceptance scenarios', () => {
  it('shows baseline establishment disabled in demo on the Review screen', async () => {
    vi.stubEnv('VITE_APP_MODE', 'demo');
    vi.spyOn(reviewApi, 'useTenderState').mockReturnValue({
      data: undefined,
      error: new ApiError(404, 'baseline_missing', 'missing'),
      isError: true,
      isSuccess: false,
      isFetching: false,
      isPending: false,
      refetch: vi.fn(),
    } as never);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(reviewApi.reviewKeys.decisions(tender, execId), [selectedDecision]);
    client.setQueryData(reviewApi.reviewKeys.effectiveDecision(tender, execId), {
      status: 'effective',
      decision: selectedDecision,
    });
    render(
      <TooltipProvider>
        <QueryClientProvider client={client}>
          <ReviewSections
            tenderId={tender}
            document={selectedDoc}
            run={run}
            executions={[execution()]}
          />
        </QueryClientProvider>
      </TooltipProvider>,
    );
    await userEvent.setup().click(await screen.findByLabelText('Select decision-1'));
    expect(screen.getByRole('button', { name: 'Establish baseline' })).toBeDisabled();
  });

  it('hides decision inputs in demo while keeping recorded decision history visible', () => {
    vi.stubEnv('VITE_APP_MODE', 'demo');
    harness(
      <>
        <DecisionForm tenderId={tender} execution={execution()} />
        <DecisionHistory decisions={[selectedDecision]} loading={false} error="" />
      </>,
    );
    expect(screen.queryByRole('radio', { name: 'accept' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Record decision' })).toBeDisabled();
    expect(screen.getByText(/accepted/)).toBeInTheDocument();
  });

  it('A6 disables an accepted decision superseded by the effective-decision endpoint', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const path = String(input);
        if (path.endsWith('/state'))
          return Response.json(
            { error: { code: 'baseline_missing', message: 'missing' } },
            { status: 404 },
          );
        if (path.endsWith('/effective-decision'))
          return Response.json({
            verification_execution_id: execId,
            status: 'effective',
            decision: { ...selectedDecision, id: 'later-decision' },
          });
        if (path.endsWith('/decisions')) return Response.json([selectedDecision]);
        if (path.endsWith('/conflicts') || path.endsWith('/issues')) return Response.json([]);
        if (path.endsWith('/coverage')) return Response.json([]);
        throw new Error(`Unexpected ${path}`);
      }),
    );
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    expect(
      await screen.findByText('Superseded by a later decision — not effective.'),
    ).toBeInTheDocument();
    expect(await screen.findByLabelText('Select decision-1')).toBeDisabled();
  });

  it.each(['ambiguous', 'error', 'loading'] as const)(
    'A6 leaves accepts selectable with an unknown label for %s effectiveness',
    async (mode) => {
      vi.stubGlobal(
        'fetch',
        vi.fn(async (input: RequestInfo | URL) => {
          const path = String(input);
          if (path.endsWith('/state'))
            return Response.json(
              { error: { code: 'baseline_missing', message: 'missing' } },
              { status: 404 },
            );
          if (path.endsWith('/effective-decision')) {
            if (mode === 'loading') return new Promise<Response>(() => {});
            if (mode === 'error')
              return Response.json(
                { error: { code: 'persistence_unavailable', message: 'offline' } },
                { status: 503 },
              );
            return Response.json({
              verification_execution_id: execId,
              status: 'ambiguous',
              decision: null,
            });
          }
          if (path.endsWith('/decisions')) return Response.json([selectedDecision]);
          if (path.endsWith('/conflicts') || path.endsWith('/issues')) return Response.json([]);
          if (path.endsWith('/coverage')) return Response.json([]);
          throw new Error(`Unexpected ${path}`);
        }),
      );
      harness(
        <ReviewSections
          tenderId={tender}
          document={selectedDoc}
          run={run}
          executions={[execution()]}
        />,
      );
      expect(
        await screen.findByText('Effectiveness unknown; the server decides.'),
      ).toBeInTheDocument();
      expect(screen.getByLabelText('Select decision-1')).toBeEnabled();
    },
  );
  it('DC1/DC2 sends only an explicit human category decision, never the model suggestion', async () => {
    const posts: Record<string, unknown>[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method === 'POST') posts.push(JSON.parse(String(init.body)));
        return Response.json({ id: 'decision-1' }, { status: init?.method === 'POST' ? 201 : 200 });
      }),
    );
    const artifact: ExtractionArtifact = {
      schema_version: 'v1',
      normalization: {},
      output: {
        document_kind: 'original',
        requirements: [
          {
            category: 'date',
            name: 'Deadline',
            status: 'extracted',
            extracted_value: 'Friday',
            issue: null,
            evidence: [],
          },
        ],
      },
    };
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} artifact={artifact} />);
    await user.click(screen.getByRole('radio', { name: 'accept' }));
    expect(screen.getByText('Model-suggested category (unverified): date')).toBeInTheDocument();
    const category = screen.getByRole('combobox', { name: /Requirement category/ });
    expect(category).toHaveTextContent('No category decision');
    fireEvent.change(screen.getByLabelText('Rationale'), { target: { value: 'Accepted value' } });
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).not.toHaveProperty('metadata_approval');
    await user.click(screen.getByRole('radio', { name: 'accept' }));
    await user.click(screen.getByRole('combobox', { name: /Requirement category/ }));
    await user.keyboard('{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}{Enter}');
    fireEvent.change(screen.getByLabelText('Rationale'), {
      target: { value: 'Accepted with category' },
    });
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[1]).toMatchObject({
      metadata_approval: { category: { action: 'approved', value: 'mandatory_requirement' } },
    });
  });

  it.each(['reject', 'defer'] as const)('DC1 omits category approval for %s', async (decision) => {
    let body: Record<string, unknown> | undefined;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method === 'POST') body = JSON.parse(String(init.body));
        return Response.json({ id: 'd' }, { status: 201 });
      }),
    );
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(screen.getByRole('radio', { name: decision }));
    expect(screen.queryByLabelText(/Requirement category/)).not.toBeInTheDocument();
    await user.type(screen.getByLabelText('Rationale'), 'Reviewed');
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    await waitFor(() => expect(body).toBeDefined());
    expect(body).not.toHaveProperty('metadata_approval');
  });
  it('R1 enables eligible accept and posts the trimmed exact decision, then refreshes history', async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(url), init });
        return init?.method === 'POST'
          ? Response.json({ id: 'decision-1' }, { status: 201 })
          : Response.json([]);
      }),
    );
    const user = userEvent.setup();
    harness(withObserver(execution()));
    expect(screen.getByRole('radio', { name: 'accept' })).toBeEnabled();
    await user.click(screen.getByRole('radio', { name: 'accept' }));
    await user.type(screen.getByLabelText('Rationale'), '  reviewed  ');
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    await screen.findByText(/not applied to tender state until a baseline/);
    const post = calls.find((call) => call.init?.method === 'POST')!;
    expect(post.url).toBe(`/api/tenders/${tender}/verification-executions/${execId}/decisions`);
    expect(JSON.parse(String(post.init?.body))).toEqual({
      decision: 'accept',
      rationale: 'reviewed',
      decided_at: expect.stringMatching(/^\d{4}-\d\d-\d\dT.*Z$/),
    });
    expect(
      calls.filter((call) => call.url.endsWith('/decisions') && !call.init?.method).length,
    ).toBeGreaterThanOrEqual(2);
  });
  it('R1 disables accept for ineligible inputs while reject and defer stay available', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json([])),
    );
    harness(
      <DecisionForm
        tenderId={tender}
        execution={execution({
          policy: { status: 'review_required', reason: 'review', verification_policy_version: 'v' },
        })}
      />,
    );
    expect(screen.getByRole('radio', { name: 'accept' })).toBeDisabled();
    expect(screen.getByRole('radio', { name: 'reject' })).toBeEnabled();
    expect(screen.getByRole('radio', { name: 'defer' })).toBeEnabled();
  });
  it('R1 allows acceptance of v2 textual evidence only with the human judgment reason', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json([])),
    );
    harness(
      <DecisionForm
        tenderId={tender}
        execution={execution({
          verification: {
            ...execution().verification,
            semantic: {
              status: 'unsupported',
              rule_id: null,
              diagnostic: 'candidate_value_not_normalized',
            },
          },
          policy: {
            status: 'eligible_for_human_decision',
            reason: 'source_matched_text_requires_human_judgment',
            verification_policy_version: 'human-review-readiness-v2',
          },
        })}
      />,
    );
    expect(screen.getByRole('radio', { name: 'accept' })).toBeEnabled();
  });
  it('R1 allows acceptance of a sentence-quoted scalar only with the v3 human judgment reason', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json([])),
    );
    const scalar = (reason: string) =>
      execution({
        verification: {
          ...execution().verification,
          semantic: {
            status: 'unsupported',
            rule_id: null,
            diagnostic: 'quote_value_not_safely_normalized',
          },
        },
        policy: {
          status: 'eligible_for_human_decision',
          reason,
          verification_policy_version: 'human-review-readiness-v3',
        },
      });
    const { unmount } = harness(
      <DecisionForm
        tenderId={tender}
        execution={scalar('source_matched_scalar_requires_human_judgment')}
      />,
    );
    expect(screen.getByRole('radio', { name: 'accept' })).toBeEnabled();
    unmount();
    harness(<DecisionForm tenderId={tender} execution={scalar('unrecognized_reason')} />);
    expect(screen.getByRole('radio', { name: 'accept' })).toBeDisabled();
  });
  it('R2 rejects blank rationale without a request and associates the field error', async () => {
    const fetcher = vi.fn(async () => Response.json([]));
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    expect(await screen.findByText('Enter a rationale.')).toBeInTheDocument();
    expect(screen.getByLabelText('Rationale')).toHaveAttribute('aria-describedby');
    expect(fetcher).not.toHaveBeenCalled();
  });
  it('G5 requires a decision choice when accept is ineligible, then submits an explicit reject', async () => {
    const fetcher = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) =>
      init?.method === 'POST'
        ? Response.json({ id: 'rejected' }, { status: 201 })
        : Response.json([]),
    );
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <DecisionForm
        tenderId={tender}
        execution={execution({
          policy: { status: 'review_required', reason: 'review', verification_policy_version: 'v' },
        })}
      />,
    );
    await user.type(screen.getByLabelText('Rationale'), 'reviewed');
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a decision.');
    expect(fetcher.mock.calls.some((call) => call[1]?.method === 'POST')).toBe(false);
    await user.click(screen.getByRole('radio', { name: 'reject' }));
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    await waitFor(() =>
      expect(fetcher.mock.calls.some((call) => call[1]?.method === 'POST')).toBe(true),
    );
    const post = fetcher.mock.calls.find((call) => call[1]?.method === 'POST')!;
    expect(JSON.parse(String(post[1]?.body))).toMatchObject({
      decision: 'reject',
      rationale: 'reviewed',
    });
  });
  it('R3 locks rapid double submit to one POST and disables controls pending', async () => {
    let finish!: (response: Response) => void;
    const fetcher = vi.fn((_url: RequestInfo | URL, init?: RequestInit) =>
      init?.method === 'POST'
        ? new Promise<Response>((resolve) => {
            finish = resolve;
          })
        : Promise.resolve(Response.json([])),
    );
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.type(screen.getByLabelText('Rationale'), 'because');
    await user.click(screen.getByRole('radio', { name: 'accept' }));
    const button = screen.getByRole('button', { name: 'Record decision' });
    fireEvent.click(button);
    fireEvent.click(button);
    await waitFor(() =>
      expect(fetcher.mock.calls.filter((call) => call[1]?.method === 'POST')).toHaveLength(1),
    );
    const post = fetcher.mock.calls.find((call) => call[1]?.method === 'POST')!;
    expect(String(post[0])).toBe(
      `/api/tenders/${tender}/verification-executions/${execId}/decisions`,
    );
    expect(JSON.parse(String(post[1]?.body))).toEqual({
      decision: 'accept',
      rationale: 'because',
      decided_at: expect.stringMatching(/^\d{4}-\d\d-\d\dT.*Z$/),
    });
    expect(screen.getByLabelText('Rationale')).toBeDisabled();
    finish(Response.json({ id: 'd' }, { status: 201 }));
  });
  it('R4 shows server 409 and preserves rationale without retry', async () => {
    const fetcher = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) =>
      init?.method === 'POST'
        ? Response.json(
            {
              error: {
                code: 'decision_not_allowed',
                message: 'Decision does not satisfy review policy',
              },
            },
            { status: 409 },
          )
        : Response.json([]),
    );
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.type(screen.getByLabelText('Rationale'), 'keep me');
    await user.click(screen.getByRole('radio', { name: 'reject' }));
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Decision does not satisfy review policy',
    );
    expect(screen.getByLabelText('Rationale')).toHaveValue('keep me');
    const posts = fetcher.mock.calls.filter((call) => call[1]?.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(String(posts[0]![0])).toBe(
      `/api/tenders/${tender}/verification-executions/${execId}/decisions`,
    );
    expect(JSON.parse(String(posts[0]![1]?.body))).toEqual({
      decision: 'reject',
      rationale: 'keep me',
      decided_at: expect.stringMatching(/^\d{4}-\d\d-\d\dT.*Z$/),
    });
    expect(screen.queryByText(/Accept recorded/)).not.toBeInTheDocument();
  });
  it('R5 reports unknown network outcome, refreshes decision history, retains draft, and does not retry', async () => {
    let reads = 0;
    const fetcher = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === 'POST') throw new TypeError('offline');
      reads++;
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(withObserver(execution()));
    await user.type(screen.getByLabelText('Rationale'), 'retain this');
    await user.click(screen.getByRole('radio', { name: 'defer' }));
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    expect(await screen.findByText(/decision outcome is unknown/)).toBeInTheDocument();
    expect(screen.getByLabelText('Rationale')).toHaveValue('retain this');
    const posts = fetcher.mock.calls.filter((call) => call[1]?.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(String(posts[0]![0])).toBe(
      `/api/tenders/${tender}/verification-executions/${execId}/decisions`,
    );
    expect(JSON.parse(String(posts[0]![1]?.body))).toEqual({
      decision: 'defer',
      rationale: 'retain this',
      decided_at: expect.stringMatching(/^\d{4}-\d\d-\d\dT.*Z$/),
    });
    expect(reads).toBeGreaterThanOrEqual(2);
  });
  it('A4 treats an unreadable original decision response as unknown and refetches history', async () => {
    let reads = 0;
    const fetcher = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === 'POST') return new Response('{', { status: 201 });
      reads++;
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(withObserver(execution()));
    await user.type(screen.getByLabelText('Rationale'), 'keep draft');
    await user.click(screen.getByRole('radio', { name: 'defer' }));
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    expect(await screen.findByText(/decision outcome is unknown/)).toBeInTheDocument();
    await waitFor(() => expect(reads).toBeGreaterThan(1));
    expect(screen.getByLabelText('Rationale')).toHaveValue('keep draft');
    expect(fetcher.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1);
  });
  it('R6 hides decision controls for an amendment execution even when a document could be original', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json([])),
    );
    harness(
      <DecisionForm
        tenderId={tender}
        execution={execution({
          verification: {
            ...execution().verification,
            inputs: { ...execution().verification.inputs, document_kind: 'amendment' },
          },
        })}
      />,
    );
    expect(screen.queryByRole('radio', { name: 'accept' })).not.toBeInTheDocument();
    expect(
      screen.getByText('Amendment decisions are recorded during amendment reconciliation.'),
    ).toBeInTheDocument();
  });
  it('R7 renders append-only decision history without inferring order or authority', () => {
    harness(
      <DecisionHistory
        loading={false}
        error=""
        decisions={[
          {
            id: 'd1',
            decision: {
              decision: 'reject',
              rationale: 'first',
              decided_at: '2025-01-01T00:00:00Z',
              reviewer: 'local_unattributed',
            },
          },
          {
            id: 'd2',
            decision: {
              decision: 'accept',
              rationale: 'second',
              decided_at: '2024-01-01T00:00:00Z',
              reviewer: 'local_unattributed',
            },
          },
        ]}
      />,
    );
    expect(screen.getByText(/Multiple decisions are recorded/)).toBeInTheDocument();
    expect(screen.getByText(/Retrieval order; not chronological/)).toBeInTheDocument();
    expect(screen.getByText(/server determines the effective decision/)).toBeInTheDocument();
    expect(screen.getByText(/second/)).toBeInTheDocument();
    expect(screen.getByText(/d2/)).toBeInTheDocument();
    expect(screen.queryByText(/current|latest/i)).not.toBeInTheDocument();
  });
  it('R8 remounting for another execution starts with a separate rationale and targets its ID', async () => {
    const other = '66666666-6666-4666-8666-666666666666';
    const calls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method === 'POST') calls.push(String(url));
        return Response.json({ id: 'd' }, { status: 201 });
      }),
    );
    const user = userEvent.setup();
    const { rerender } = harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.type(screen.getByLabelText('Rationale'), 'draft A');
    rerender(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <DecisionForm tenderId={tender} execution={execution({ id: other })} />
      </QueryClientProvider>,
    );
    expect(screen.getByLabelText('Rationale')).toHaveValue('');
    await user.type(screen.getByLabelText('Rationale'), 'draft B');
    await user.click(screen.getByRole('radio', { name: 'accept' }));
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]).toContain(`/verification-executions/${other}/decisions`);
  });
  it('B1 reports a missing baseline and exposes no state mutation from a recorded accept', async () => {
    let stateReads = 0;
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state')) {
        stateReads++;
        return Response.json(
          { error: { code: 'baseline_missing', message: 'Tender has no initialized baseline' } },
          { status: 404 },
        );
      }
      if (path.endsWith(`/verification-executions/${execId}/decisions`))
        return init?.method === 'POST'
          ? Response.json({ id: 'decision-recorded' }, { status: 201 })
          : Response.json([]);
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <>
        <DecisionForm tenderId={tender} execution={execution()} />
        <ReviewSections tenderId={tender} document={selectedDoc} run={run} executions={[]} />
      </>,
    );
    expect(await screen.findByText('Baseline not established.')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Rationale'), 'accepted candidate');
    await user.click(screen.getByRole('radio', { name: 'accept' }));
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    expect(
      await screen.findByText(/not applied to tender state until a baseline/),
    ).toBeInTheDocument();
    expect(stateReads).toBe(1);
    expect(fetcher.mock.calls.some((call) => String(call[0]).endsWith('/baseline'))).toBe(false);
  });
  it('B-sel requires a matching accepted selection and shows the selected decision in confirmation', async () => {
    const selected = execution();
    const duplicate = execution({ id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' });
    const foreign = execution({
      id: '77777777-7777-4777-8777-777777777777',
      verification: {
        ...execution().verification,
        inputs: { ...execution().verification.inputs, extraction_artifact_sha256: 'b'.repeat(64) },
      },
    });
    const fetcher = vi.fn(async (url: RequestInfo | URL) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith(`/${selected.id}/decisions`)) return Response.json([selectedDecision]);
      if (path.endsWith(`/${duplicate.id}/decisions`))
        return Response.json([{ ...selectedDecision, id: 'duplicate-decision' }]);
      if (path.endsWith(`/${foreign.id}/decisions`))
        return Response.json([{ ...selectedDecision, id: 'foreign-decision' }]);
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[selected, duplicate, foreign]}
      />,
    );
    expect(await screen.findByLabelText('Select decision-1')).toBeInTheDocument();
    expect(screen.queryByLabelText('Select foreign-decision')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Establish baseline' })).toBeDisabled();
    await user.click(await screen.findByLabelText('Select decision-1'));
    expect(await screen.findByLabelText('Select duplicate-decision')).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    expect(
      await screen.findByText(/Only the listed accepted decisions are included/),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/decision-1/).length).toBeGreaterThan(0);
  });
  it('G1 pairs filtered executions with their own decision query in the baseline request', async () => {
    const selected = execution();
    const foreign = execution({
      id: '77777777-7777-4777-8777-777777777777',
      verification: {
        ...execution().verification,
        inputs: { ...execution().verification.inputs, source_document_id: 'other-doc' },
      },
    });
    const wrongRun = execution({
      id: '66666666-6666-4666-8666-666666666666',
      verification: {
        ...execution().verification,
        inputs: {
          ...execution().verification.inputs,
          extraction_run_id: '44444444-4444-4444-8444-444444444444',
        },
      },
    });
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith(`/${selected.id}/decisions`)) return Response.json([selectedDecision]);
      if (path.endsWith(`/${foreign.id}/decisions`))
        return Response.json([{ ...selectedDecision, id: 'foreign-decision' }]);
      if (path.endsWith(`/${wrongRun.id}/decisions`))
        return Response.json([{ ...selectedDecision, id: 'wrong-run-decision' }]);
      if (path.endsWith('/baseline') && init?.method === 'POST')
        return Response.json(
          {
            status: 'initialized',
            result: { state: { id: 's', version: 1, requirements: [], accepted_facts: [] } },
          },
          { status: 201 },
        );
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[foreign, wrongRun, selected]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    expect(screen.queryByLabelText('Select wrong-run-decision')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await waitFor(() =>
      expect(fetcher.mock.calls.some((call) => String(call[0]).endsWith('/baseline'))).toBe(true),
    );
    const post = fetcher.mock.calls.find((call) => String(call[0]).endsWith('/baseline'))!;
    expect(JSON.parse(String(post[1]?.body))).toEqual({ request: baselineRequest });
  });
  it('G1/G2 refetch effectiveness and omit a newly superseded accept from baseline', async () => {
    const secondId = '77777777-7777-4777-8777-777777777777';
    const secondExecution = execution({
      id: secondId,
      verification: {
        ...execution().verification,
        inputs: {
          ...execution().verification.inputs,
          candidate: { collection: 'requirements', candidate_index: 1, evidence_index: 0 },
        },
      },
    });
    const secondDecision = { ...selectedDecision, id: 'decision-2' };
    let deferred = false;
    let postedBaseline: unknown;
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith('/effective-decision')) {
        const id = path.includes(secondId)
          ? secondDecision.id
          : deferred
            ? 'decision-defer'
            : selectedDecision.id;
        return Response.json({
          status: 'effective',
          decision: { ...(id === 'decision-2' ? secondDecision : selectedDecision), id },
        });
      }
      if (path.endsWith('/decisions') && init?.method === 'POST') {
        deferred = true;
        return Response.json({ id: 'decision-defer' }, { status: 201 });
      }
      if (path.endsWith('/decisions'))
        return Response.json(
          path.includes(secondId)
            ? [secondDecision]
            : deferred
              ? [
                  selectedDecision,
                  {
                    ...selectedDecision,
                    id: 'decision-defer',
                    decision: { ...selectedDecision.decision, decision: 'defer' },
                  },
                ]
              : [selectedDecision],
        );
      if (path.endsWith('/baseline') && init?.method === 'POST') {
        postedBaseline = JSON.parse(String(init.body));
        return Response.json(
          {
            status: 'initialized',
            result: { state: { id: 's', version: 1, requirements: [], accepted_facts: [] } },
          },
          { status: 201 },
        );
      }
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <>
        <ReviewSections
          tenderId={tender}
          document={selectedDoc}
          run={run}
          executions={[execution(), secondExecution]}
        />
        <DecisionForm tenderId={tender} execution={execution()} />
      </>,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByLabelText('Select decision-2'));
    await user.click(screen.getByRole('radio', { name: 'defer' }));
    await user.type(screen.getByLabelText('Rationale'), 'Wait for more information');
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    expect(
      await screen.findByText('Superseded by a later decision — not effective.'),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Select decision-1')).not.toBeChecked();
    expect(screen.getByLabelText('Select decision-1')).toBeDisabled();
    expect(
      screen.getByText('Superseded acceptances were removed from the baseline selection.'),
    ).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await waitFor(() => expect(postedBaseline).toBeDefined());
    expect(
      (postedBaseline as { request: { acceptances: { decision_id: string }[] } }).request
        .acceptances,
    ).toEqual([expect.objectContaining({ decision_id: 'decision-2' })]);
  });
  it('G3 disables a second accept decision for the same execution and candidate path', async () => {
    const item = execution();
    const fetcher = vi.fn(async (url: RequestInfo | URL) =>
      String(url).endsWith('/state')
        ? Response.json(
            { error: { code: 'baseline_missing', message: 'missing' } },
            { status: 404 },
          )
        : String(url).endsWith('/decisions')
          ? Response.json([selectedDecision, { ...selectedDecision, id: 'decision-2' }])
          : Response.json([]),
    );
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections tenderId={tender} document={selectedDoc} run={run} executions={[item]} />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    expect(screen.getByLabelText('Select decision-2')).toBeDisabled();
  });
  it('B-confirm closes with Escape and sends no baseline request', async () => {
    const item = execution();
    const fetcher = vi.fn(async (url: RequestInfo | URL) =>
      String(url).endsWith('/state')
        ? Response.json(
            { error: { code: 'baseline_missing', message: 'missing' } },
            { status: 404 },
          )
        : String(url).endsWith('/decisions')
          ? Response.json([selectedDecision])
          : Response.json([]),
    );
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections tenderId={tender} document={selectedDoc} run={run} executions={[item]} />,
    );
    const trigger = await screen.findByRole('button', { name: 'Establish baseline' });
    await user.click(screen.getByLabelText('Select decision-1'));
    await user.click(trigger);
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(trigger).toHaveFocus());
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(fetcher.mock.calls.some((call) => String(call[0]).endsWith('/baseline'))).toBe(false);
  });
  it('B-confirm Cancel returns focus to the baseline opener', async () => {
    const fetcher = vi.fn(async (url: RequestInfo | URL) =>
      String(url).endsWith('/state')
        ? Response.json(
            { error: { code: 'baseline_missing', message: 'missing' } },
            { status: 404 },
          )
        : String(url).endsWith('/decisions')
          ? Response.json([selectedDecision])
          : Response.json([]),
    );
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    const trigger = await screen.findByRole('button', { name: 'Establish baseline' });
    await user.click(screen.getByLabelText('Select decision-1'));
    await user.click(trigger);
    await user.click(await screen.findByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(trigger).toHaveFocus());
  });
  it('B-confirm Cancel returns focus to the reviewed-conflict retry opener', async () => {
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
      if (path.endsWith('/baseline'))
        return Response.json({ status: 'conflict', conflicts: [conflictBody] }, { status: 201 });
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    const retry = await screen.findByRole('button', {
      name: 'Retry baseline with reviewed conflicts',
    });
    await user.click(retry);
    await user.click(await screen.findByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(retry).toHaveFocus());
  });
  it('B-confirm restores focus after a confirmed request settles with a stale 409', async () => {
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
      if (path.endsWith('/baseline'))
        return Response.json(
          { error: { code: 'baseline_unavailable', message: 'The baseline is stale.' } },
          { status: 409 },
        );
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    const trigger = await screen.findByRole('button', { name: 'Establish baseline' });
    await user.click(screen.getByLabelText('Select decision-1'));
    await user.click(trigger);
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await screen.findByRole('alert');
    await waitFor(() => expect(trigger).toHaveFocus());
  });
  it('B4 existing state replaces baseline controls', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL) =>
        String(url).endsWith('/state')
          ? Response.json({
              id: 'state-id',
              tender_id: tender,
              version: 1,
              as_of_order: 0,
              requirements: [],
              accepted_facts: [],
              applied_change_ids: [],
            })
          : Response.json([]),
      ),
    );
    harness(
      <ReviewSections
        tenderId={tender}
        document={{
          id: doc,
          tender_id: tender,
          kind: 'original',
          amendment_order: null,
          filename: 'x',
          content_sha256: sha,
          published_at: null,
        }}
        run={run}
        executions={[]}
      />,
    );
    expect(
      await screen.findByText(/Baseline established\. Current state version 1/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Establish baseline' })).not.toBeInTheDocument();
  });
  it('B2 reviews a returned conflict explicitly and retries the identical baseline request with identities', async () => {
    let baselineCalls = 0;
    const postCalls: { url: string; body: unknown }[] = [];
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith('/conflicts'))
        return Response.json([
          { id: conflictId, kind: 'baseline', status: 'open', snapshot: conflictBody },
        ]);
      if (path.endsWith('/issues')) return Response.json([]);
      if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
      if (path.endsWith('/baseline')) {
        const body = JSON.parse(String(init?.body));
        postCalls.push({ url: path, body });
        baselineCalls++;
        return baselineCalls === 1
          ? Response.json({ status: 'conflict', conflicts: [conflictBody] }, { status: 201 })
          : Response.json(
              {
                status: 'initialized',
                result: {
                  state: { id: 'state-2', version: 2, requirements: [], accepted_facts: [] },
                },
              },
              { status: 201 },
            );
      }
      if (path.endsWith(`/conflicts/${conflictId}/decisions`)) {
        postCalls.push({ url: path, body: JSON.parse(String(init?.body)) });
        return Response.json({ status: 'recorded' });
      }
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(await screen.findByRole('button', { name: 'Confirm baseline' }));
    expect(
      await screen.findByRole('heading', { name: conflictBody.field_key }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Resolved does not mean accepted/)).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'accept' }));
    const firstInput = screen.getByRole('radio', {
      name: new RegExp(`requirements\\[0\\]\\.evidence\\[0\\].*${execId}`),
    });
    const secondInput = screen.getByRole('radio', {
      name: new RegExp(`requirements\\[1\\]\\.evidence\\[0\\].*${execId}`),
    });
    expect(firstInput).not.toBeChecked();
    expect(secondInput).not.toBeChecked();
    await user.click(firstInput);
    await user.type(screen.getByLabelText('Rationale'), 'reviewed conflict');
    await user.click(screen.getByRole('button', { name: 'Record conflict decision' }));
    await waitFor(() =>
      expect(
        postCalls.some((call) => call.url.endsWith(`/conflicts/${conflictId}/decisions`)),
      ).toBe(true),
    );
    const review = postCalls.find((call) =>
      call.url.endsWith(`/conflicts/${conflictId}/decisions`),
    )!.body as { review: Record<string, unknown> };
    expect(review.review).toEqual({
      conflict_id: conflictId,
      action: 'accept',
      selected_input_id: conflictBody.inputs[0]!.input_id,
      rationale: 'reviewed conflict',
      reviewer: 'local_unattributed',
      decided_at: expect.stringMatching(/^\d{4}-\d\d-\d\dT.*Z$/),
    });
    await user.click(
      screen.getByRole('button', { name: 'Retry baseline with reviewed conflicts' }),
    );
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await screen.findByText('Baseline established. Current state version 2.');
    expect(postCalls.filter((call) => call.url.endsWith('/baseline'))).toEqual([
      { url: `/api/tenders/${tender}/baseline`, body: { request: baselineRequest } },
      {
        url: `/api/tenders/${tender}/baseline`,
        body: { request: baselineRequest, conflict_ids: [conflictId] },
      },
    ]);
  });
  it('B3 treats baseline_unavailable with an existing state as established and never loops', async () => {
    let stateReads = 0;
    const posts: unknown[] = [];
    const user = userEvent.setup();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        const path = String(url);
        if (path.endsWith('/state')) {
          stateReads++;
          return stateReads === 1
            ? Response.json(
                { error: { code: 'baseline_missing', message: 'missing' } },
                { status: 404 },
              )
            : Response.json({
                id: 'v1',
                tender_id: tender,
                version: 1,
                as_of_order: 0,
                requirements: [],
                accepted_facts: [],
                applied_change_ids: [],
              });
        }
        if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
        if (path.endsWith('/baseline')) {
          posts.push(JSON.parse(String(init?.body)));
          return Response.json(
            {
              error: {
                code: 'baseline_unavailable',
                message: 'Baseline references are invalid or unresolved',
              },
            },
            { status: 409 },
          );
        }
        return Response.json([]);
      }),
    );
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    expect(
      await screen.findByText(/Baseline established\. Current state version 1/),
    ).toBeInTheDocument();
    expect(posts).toEqual([{ request: baselineRequest }]);
    expect(stateReads).toBe(2);
    expect(screen.queryByRole('button', { name: 'Establish baseline' })).not.toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(
      'A baseline is already established for this tender.',
    );
  });
  it('B-stale explains a rejected baseline without claiming why and does not retry automatically', async () => {
    let stateReads = 0;
    let decisionReads = 0;
    const posts: unknown[] = [];
    const user = userEvent.setup();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        const path = String(url);
        if (path.endsWith('/state')) {
          stateReads++;
          return Response.json(
            { error: { code: 'baseline_missing', message: 'Tender has no initialized baseline' } },
            { status: 404 },
          );
        }
        if (path.endsWith('/decisions') && !init?.method) {
          decisionReads++;
          return Response.json([selectedDecision]);
        }
        if (path.endsWith('/baseline')) {
          posts.push(JSON.parse(String(init?.body)));
          return Response.json(
            {
              error: {
                code: 'baseline_unavailable',
                message: 'Baseline references are invalid or unresolved',
              },
            },
            { status: 409 },
          );
        }
        return Response.json([]);
      }),
    );
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    expect(
      await screen.findByText(
        /A selected acceptance may no longer be effective, or a conflict was not accepted/,
      ),
    ).toBeInTheDocument();
    expect(posts).toEqual([{ request: baselineRequest }]);
    expect(stateReads).toBeGreaterThanOrEqual(2);
    expect(decisionReads).toBeGreaterThanOrEqual(2);
  });
  it('G2 rebuilds a failed baseline request from the changed selection without conflict IDs', async () => {
    const first = execution();
    const second = execution({ id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' });
    const posts: unknown[] = [];
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith(`/${second.id}/decisions`) && !init?.method)
        return Response.json([{ ...selectedDecision, id: 'decision-2' }]);
      if (path.endsWith(`/${first.id}/decisions`) && !init?.method)
        return Response.json([selectedDecision]);
      if (path.endsWith('/baseline')) {
        posts.push(JSON.parse(String(init?.body)));
        return posts.length === 1
          ? Response.json(
              { error: { code: 'baseline_unavailable', message: 'stale' } },
              { status: 409 },
            )
          : Response.json(
              {
                status: 'initialized',
                result: { state: { id: 's', version: 1, requirements: [], accepted_facts: [] } },
              },
              { status: 201 },
            );
      }
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[first, second]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await screen.findByText(/selected acceptance may no longer be effective/);
    await user.click(screen.getByLabelText('Select decision-1'));
    await user.click(screen.getByLabelText('Select decision-2'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[1]).toEqual({
      request: {
        ...baselineRequest,
        acceptances: [
          {
            ...baselineRequest.acceptances[0]!,
            verification: second.verification.inputs,
            verification_id: second.id,
            decision_id: 'decision-2',
          },
        ],
      },
    });
    expect(posts[1]).not.toHaveProperty('conflict_ids');
  });
  it('G2 clears reviewed conflict identities when the selected decisions change', async () => {
    const secondId = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith(`/${secondId}/decisions`) && !init?.method)
        return Response.json([{ ...selectedDecision, id: 'decision-2' }]);
      if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
      if (path.endsWith('/baseline'))
        return Response.json({ status: 'conflict', conflicts: [conflictBody] }, { status: 201 });
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution(), execution({ id: secondId })]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await screen.findByRole('heading', { name: conflictBody.field_key });
    await user.click(screen.getAllByLabelText('Select decision-1')[0]!);
    expect(screen.queryByRole('heading', { name: conflictBody.field_key })).not.toBeInTheDocument();
  });
  it('G4 locks conflict decision double clicks and reports a 409 failure', async () => {
    let finish!: (response: Response) => void;
    const conflictPost = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          finish = resolve;
        }),
    );
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
      if (path.endsWith('/baseline'))
        return Response.json({ status: 'conflict', conflicts: [conflictBody] }, { status: 201 });
      if (path.endsWith(`/conflicts/${conflictId}/decisions`)) return conflictPost();
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await screen.findByRole('heading', { name: conflictBody.field_key });
    await user.click(screen.getByRole('radio', { name: 'reject' }));
    await user.type(screen.getByLabelText('Rationale'), 'no');
    const submit = screen.getByRole('button', { name: 'Record conflict decision' });
    fireEvent.click(submit);
    fireEvent.click(submit);
    await waitFor(() => expect(conflictPost).toHaveBeenCalledTimes(1));
    finish(
      Response.json(
        {
          error: {
            code: 'conflict_unresolved',
            message: 'Conflict decision could not be recorded.',
          },
        },
        { status: 409 },
      ),
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Conflict decision could not be recorded.',
    );
    expect(screen.queryByText('Conflict decision recorded.')).not.toBeInTheDocument();
  });
  it('K1 identifies the accepted input and submits its exact input ID; K3 requires an explicit action', async () => {
    const payloads: unknown[] = [];
    const artifact: ExtractionArtifact = {
      schema_version: '1',
      output: {
        document_kind: 'original',
        requirements: [
          {
            category: 'mandatory_requirement',
            name: 'Bid amount',
            status: 'extracted',
            extracted_value: '100',
            issue: null,
            evidence: [],
          },
          {
            category: 'mandatory_requirement',
            name: 'Delivery period',
            status: 'extracted',
            extracted_value: '30 days',
            issue: null,
            evidence: [],
          },
        ],
      },
      normalization: {},
    };
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
      if (path.endsWith('/baseline'))
        return Response.json({ status: 'conflict', conflicts: [conflictBody] }, { status: 201 });
      if (path.endsWith(`/conflicts/${conflictId}/decisions`)) {
        payloads.push(JSON.parse(String(init?.body)));
        return Response.json({ status: 'recorded' });
      }
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
        artifact={artifact}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await screen.findByRole('heading', { name: conflictBody.field_key });
    for (const action of ['accept', 'reject', 'defer'])
      expect(screen.getByRole('radio', { name: action })).not.toBeChecked();
    await user.type(screen.getByLabelText('Rationale'), 'choose second evidence');
    expect(screen.getByRole('button', { name: 'Record conflict decision' })).toBeDisabled();
    await user.click(screen.getByRole('radio', { name: 'accept' }));
    const secondInput = screen.getByRole('radio', {
      name: new RegExp(
        `requirements\\[1\\]\\.evidence\\[0\\].*${execId}.*Delivery period.*Extracted candidate value \\(unverified\\): 30 days`,
      ),
    });
    await user.click(secondInput);
    await user.click(screen.getByRole('button', { name: 'Record conflict decision' }));
    await waitFor(() => expect(payloads).toHaveLength(1));
    expect(payloads[0]).toMatchObject({
      review: { action: 'accept', selected_input_id: conflictBody.inputs[1]!.input_id },
    });
  });
  it('K2 locks a failed payload until discard, then submits edited values with a new timestamp', async () => {
    const payloads: unknown[] = [];
    let attempts = 0;
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
      if (path.endsWith('/baseline'))
        return Response.json({ status: 'conflict', conflicts: [conflictBody] }, { status: 201 });
      if (path.endsWith(`/conflicts/${conflictId}/decisions`)) {
        payloads.push(JSON.parse(String(init?.body)));
        attempts++;
        if (attempts <= 2)
          return Response.json(
            { error: { code: 'conflict_unresolved', message: 'Try again' } },
            { status: 409 },
          );
        return Response.json({ status: 'recorded' });
      }
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await screen.findByRole('heading', { name: conflictBody.field_key });
    await user.click(screen.getByRole('radio', { name: 'reject' }));
    await user.type(screen.getByLabelText('Rationale'), 'stored rationale');
    await user.click(screen.getByRole('button', { name: 'Record conflict decision' }));
    await screen.findByRole('alert');
    expect(screen.getByRole('radio', { name: 'reject' })).toBeDisabled();
    expect(screen.getByRole('radio', { name: 'defer' })).not.toBeChecked();
    expect(screen.getByLabelText('Rationale')).toBeDisabled();
    expect(screen.getByLabelText('Rationale')).toHaveValue('stored rationale');
    const original = payloads[0] as { review: { decided_at: string } };
    await user.click(screen.getByRole('button', { name: 'Retry conflict decision' }));
    await waitFor(() => expect(payloads).toHaveLength(2));
    expect(payloads[1]).toEqual(payloads[0]);
    await user.click(screen.getByRole('button', { name: 'Discard and edit' }));
    await user.click(screen.getByRole('radio', { name: 'defer' }));
    const rationale = screen.getByLabelText('Rationale');
    await user.clear(rationale);
    await user.type(rationale, 'edited rationale');
    await new Promise((resolve) => setTimeout(resolve, 5));
    await user.click(screen.getByRole('button', { name: 'Record conflict decision' }));
    await waitFor(() => expect(payloads).toHaveLength(3));
    expect(payloads[2]).toMatchObject({
      review: { action: 'defer', rationale: 'edited rationale' },
    });
    expect((payloads[2] as { review: { decided_at: string } }).review.decided_at).not.toBe(
      original.review.decided_at,
    );
  });
  it('H1 explains deferred conflict baseline requirements without retrying automatically', async () => {
    let baselinePosts = 0;
    let conflictPosts = 0;
    const fetcher = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const path = String(url);
      if (path.endsWith('/state'))
        return Response.json(
          { error: { code: 'baseline_missing', message: 'missing' } },
          { status: 404 },
        );
      if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
      if (path.endsWith('/baseline')) {
        baselinePosts++;
        return Response.json({ status: 'conflict', conflicts: [conflictBody] }, { status: 201 });
      }
      if (path.endsWith(`/conflicts/${conflictId}/decisions`)) {
        conflictPosts++;
        return Response.json({ status: 'recorded' });
      }
      return Response.json([]);
    });
    vi.stubGlobal('fetch', fetcher);
    const user = userEvent.setup();
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await screen.findByRole('heading', { name: conflictBody.field_key });
    expect(
      screen.getByText(/only if every listed conflict has an accepted input.*server refuses/i),
    ).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'defer' }));
    await user.type(screen.getByLabelText('Rationale'), 'need more evidence');
    await user.click(screen.getByRole('button', { name: 'Record conflict decision' }));
    expect(
      await screen.findByText(
        'Deferred in this session — this request cannot establish a baseline with it.',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/only if every listed conflict has an accepted input.*server refuses/i),
    ).toBeInTheDocument();
    expect(conflictPosts).toBe(1);
    expect(baselinePosts).toBe(1);
  });
  it('G6 explains incomplete execution history while keeping baseline unavailable', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL) =>
        String(url).endsWith('/state')
          ? Response.json(
              { error: { code: 'baseline_missing', message: 'missing' } },
              { status: 404 },
            )
          : Response.json([]),
      ),
    );
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[]}
        hasMoreExecutions
      />,
    );
    expect(
      await screen.findByText('More executions may exist; load all history before selecting.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Establish baseline' })).not.toBeInTheDocument();
  });
  it('B-unknown refetches state for a 2xx response with no status and never reports success', async () => {
    let stateReads = 0;
    const posts: { url: string; body: unknown }[] = [];
    const user = userEvent.setup();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        const path = String(url);
        if (path.endsWith('/state')) {
          stateReads++;
          return Response.json(
            { error: { code: 'baseline_missing', message: 'missing' } },
            { status: 404 },
          );
        }
        if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
        if (path.endsWith('/baseline')) {
          posts.push({ url: path, body: JSON.parse(String(init?.body)) });
          return new Response('{', { status: 201 });
        }
        return Response.json([]);
      }),
    );
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    expect(await screen.findByText(/baseline outcome is unknown/)).toBeInTheDocument();
    expect(stateReads).toBeGreaterThanOrEqual(2);
    expect(posts).toEqual([
      { url: `/api/tenders/${tender}/baseline`, body: { request: baselineRequest } },
    ]);
    expect(
      screen.queryByText(/Baseline established\. Current state version/),
    ).not.toBeInTheDocument();
  });
  it('A4 manual conflict-decision retry reuses the identical payload after invalid_response', async () => {
    let conflictAttempts = 0;
    const payloads: unknown[] = [];
    const user = userEvent.setup();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
        const path = String(url);
        if (path.endsWith('/state'))
          return Response.json(
            { error: { code: 'baseline_missing', message: 'missing' } },
            { status: 404 },
          );
        if (path.endsWith('/conflicts'))
          return Response.json([
            { id: conflictId, kind: 'baseline', status: 'open', snapshot: conflictBody },
          ]);
        if (path.endsWith('/issues')) return Response.json([]);
        if (path.endsWith('/decisions') && !init?.method) return Response.json([selectedDecision]);
        if (path.endsWith('/baseline'))
          return Response.json({ status: 'conflict', conflicts: [conflictBody] }, { status: 201 });
        if (path.endsWith(`/conflicts/${conflictId}/decisions`)) {
          payloads.push(JSON.parse(String(init?.body)));
          conflictAttempts++;
          if (conflictAttempts === 1) return new Response('{', { status: 201 });
          return Response.json({ status: 'already_recorded' });
        }
        return Response.json([]);
      }),
    );
    harness(
      <ReviewSections
        tenderId={tender}
        document={selectedDoc}
        run={run}
        executions={[execution()]}
      />,
    );
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    await screen.findByRole('heading', { name: conflictBody.field_key });
    await user.click(screen.getByRole('radio', { name: 'reject' }));
    await user.type(screen.getByLabelText('Rationale'), 'keep same');
    await user.click(screen.getByRole('button', { name: 'Record conflict decision' }));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Retry conflict decision' })).toBeInTheDocument(),
    );
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Retry conflict decision' }));
    await waitFor(() => expect(payloads).toHaveLength(2));
    const success = await screen.findByText('Conflict decision already recorded.');
    expect(success.closest('[role="status"]')).not.toBeNull();
    expect(
      screen.queryByRole('button', { name: 'Retry conflict decision' }),
    ).not.toBeInTheDocument();
    expect(payloads[1]).toEqual(payloads[0]);
    expect((payloads[0] as { review: { decided_at: string } }).review.decided_at).toMatch(
      /^\d{4}-\d\d-\d\dT.*Z$/,
    );
  });
  it('B-err does not treat a state load failure as missing', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL) =>
        String(url).endsWith('/state')
          ? Response.json(
              { error: { code: 'persistence_unavailable', message: 'offline' } },
              { status: 503 },
            )
          : Response.json([]),
      ),
    );
    harness(
      <ReviewSections
        tenderId={tender}
        document={{
          id: doc,
          tender_id: tender,
          kind: 'original',
          amendment_order: null,
          filename: 'x',
          content_sha256: sha,
          published_at: null,
        }}
        run={run}
        executions={[]}
      />,
    );
    expect(await screen.findByRole('alert')).toHaveTextContent('Tender state could not be loaded');
    expect(screen.queryByRole('button', { name: 'Establish baseline' })).not.toBeInTheDocument();
  });
  it('I1 shows issue text verbatim and unknown coverage with its reason', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL) =>
        String(url).endsWith('/issues')
          ? Response.json([
              {
                id: 'i',
                kind: 'baseline',
                description: 'Conflict needs review verbatim',
                source_document_ids: [doc],
                evidence_ids: ['e'],
              },
            ])
          : String(url).endsWith('/coverage')
            ? Response.json([
                {
                  source_document_id: doc,
                  status: 'unknown',
                  reason: 'explicit_processing_selection_required',
                },
              ])
            : String(url).endsWith('/state')
              ? Response.json(
                  { error: { code: 'baseline_missing', message: 'missing' } },
                  { status: 404 },
                )
              : Response.json([]),
      ),
    );
    harness(<ReviewSections tenderId={tender} executions={[]} />);
    expect(await screen.findByText('Conflict needs review verbatim')).toBeInTheDocument();
    expect(
      await screen.findByText(/Coverage unknown.*explicit_processing_selection_required/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/complete/i)).not.toBeInTheDocument();
  });
});
