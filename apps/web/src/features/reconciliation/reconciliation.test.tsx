import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DecisionForm } from '@/features/review/DecisionForm';
import { reviewKeys } from '@/features/review/api';
import { verificationKeys } from '@/features/verification/api';
import { analysisKeys } from '@/features/analysis/api';
import { reconciliationKeys } from './api';
import type { VerificationExecution } from '@/features/verification/types';

vi.mock('@tanstack/react-router', () => ({
  Link: ({ children, href, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => (
    <a {...props} href={href ?? '#'}>
      {children}
    </a>
  ),
}));

const tender = 'tender-1';
const executionId = 'execution-1';
const sourceId = 'source-1';
const state = {
  id: 'state-1',
  tender_id: tender,
  version: 1,
  as_of_order: 0,
  requirements: [
    {
      id: 'requirement-1',
      tender_id: tender,
      name: 'Bond',
      value: { kind: 'decimal', value: '10.00' },
      evidence_ids: ['ev-1'],
    },
  ],
  accepted_facts: [],
  applied_change_ids: [],
};
const proposal = {
  verification_execution_id: executionId,
  tender_id: tender,
  source_document_id: sourceId,
  source_sha256: 'a'.repeat(64),
  verification_inputs: {
    extraction_run_id: 'run-1',
    extraction_artifact_sha256: 'b'.repeat(64),
    document_kind: 'amendment',
    candidate: { collection: 'proposals', candidate_index: 0, evidence_index: null },
    source_document_id: sourceId,
    source_sha256: 'a'.repeat(64),
    parse_artifact: null,
  },
  proposal: {
    intent: 'update',
    category: 'bonding_requirement',
    target_description: 'Bond',
    previous_value: '10.00',
    proposed_value: '12.00',
    issue: null,
    evidence: [{ page_number: 2, quote: 'Bond shall be 12.00' }],
  },
  proposal_sha256: 'c'.repeat(64),
};
const execution = (id = executionId, collection = 'proposals'): VerificationExecution => ({
  id,
  tender_id: tender,
  record_sequence: 1,
  recorded_at: '2026-01-01T00:00:00Z',
  verification: {
    policy_version: 'v1',
    inputs: {
      ...proposal.verification_inputs,
      candidate: { ...proposal.verification_inputs.candidate, collection },
    },
    resolution: { status: 'resolved', diagnostic: null },
    source_match: { status: 'unique', diagnostic: null, locations: [] },
    semantic: { status: 'supported', rule_id: 'rule', diagnostic: null },
  },
  policy: { status: 'eligible_for_human_decision', reason: '', verification_policy_version: 'v1' },
});
const doc = {
  id: sourceId,
  tender_id: tender,
  kind: 'amendment',
  amendment_order: 1,
  filename: 'amendment.pdf',
  content_sha256: 'a'.repeat(64),
  published_at: null,
};
function harness(ui: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}
const json = (body: unknown, status = 200) => Response.json(body, { status });
function apiFetchMock(
  resolve: (url: string, init?: RequestInit) => Response | Promise<Response>,
  onDecisionPost?: (url: string, init?: RequestInit) => Response | Promise<Response>,
) {
  const fn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes('/verification-executions/') && url.endsWith('/decisions'))
      if (init?.method === 'POST' && onDecisionPost) return onDecisionPost(url, init);
    if (url.includes('/verification-executions/') && url.endsWith('/decisions'))
      return init?.method === 'POST'
        ? json(
            {
              id: 'review-decision-1',
              tender_id: tender,
              source_document_id: sourceId,
              verification_execution_id: executionId,
              decision: {
                decision: 'defer',
                rationale: 'Review pending',
                decided_at: '2026-12-05T00:00:00Z',
                reviewer: 'local_unattributed',
              },
            },
            201,
          )
        : json([]);
    if (url.endsWith('/amendment-application')) {
      try {
        return resolve(url, init);
      } catch {
        return json({
          verification_execution_id: executionId,
          status: 'not_applied',
          reason_code: null,
          applications: [],
        });
      }
    }
    return resolve(url, init);
  });
  vi.stubGlobal('fetch', fn);
  return fn;
}
function standard(
  resolveBody: unknown = {
    status: 'unresolved_target',
    reason: 'No target',
    candidate_target_ids: ['requirement-1'],
    accepted: null,
    evidence: null,
    decision_id: 'd',
    verification_execution_id: executionId,
    proposal_sha256: proposal.proposal_sha256,
    preconditions: null,
  },
  applicationBody: unknown = {
    verification_execution_id: executionId,
    status: 'not_applied',
    reason_code: null,
    applications: [],
  },
  blockerBody: unknown = {
    verification_execution_id: executionId,
    status: 'clear',
    blocking_decision_ids: [],
    blocking_decisions: [],
  },
  applyBody: unknown = {
    status: 'applied',
    reason_code: 'applied',
    resulting_state: { id: 's2', version: 2, as_of_order: 1 },
  },
  applyStatus = 200,
) {
  return apiFetchMock((url, init) => {
    if (url.endsWith('/amendment-proposal')) return json(proposal);
    if (url.endsWith('/amendment-blockers')) return json(blockerBody);
    if (url.endsWith('/amendment-application')) return json(applicationBody);
    if (url.includes('/documents?')) return json([doc]);
    if (url.endsWith('/state')) return json(state);
    if (url.endsWith('/amendments/resolve')) return json(resolveBody);
    if (url.endsWith('/amendments/apply')) return json(applyBody, applyStatus);
    throw new Error(`Unexpected request ${url} ${init?.method ?? 'GET'}`);
  });
}
const resolvedPreview = {
  status: 'resolved',
  reason: 'Resolved',
  candidate_target_ids: ['requirement-1'],
  accepted: {
    operation: {
      kind: 'update',
      target_requirement_id: 'requirement-1',
      new_value: { kind: 'decimal', value: '12.00' },
    },
  },
  evidence: { quote: 'Bond shall be 12.00' },
  decision_id: 'decision',
  verification_execution_id: executionId,
  proposal_sha256: proposal.proposal_sha256,
  preconditions: {
    prior_state: { id: state.id, version: 1, as_of_order: 0 },
    operation_id: 'op',
    source_document_id: sourceId,
    source_sha256: 'a'.repeat(64),
    operation_version: '1',
    operation_sha256: 'd'.repeat(64),
    target: {
      requirement_id: 'requirement-1',
      revision_id: 'revision-1',
      current_value_sha256: 'e'.repeat(64),
    },
  },
};
function HistoryWatcher({ tenderId }: { tenderId: string }) {
  useQuery({
    queryKey: reviewKeys.history(tenderId),
    queryFn: () => fetch(`/api/tenders/${tenderId}/history`),
  });
  return null;
}

function DecisionHistoryWatcher({
  tenderId,
  executionId,
}: {
  tenderId: string;
  executionId: string;
}) {
  useQuery({
    queryKey: verificationKeys.decisions(tenderId, executionId),
    queryFn: async () =>
      (
        await fetch(`/api/tenders/${tenderId}/verification-executions/${executionId}/decisions`)
      ).json(),
  });
  return null;
}

function StateWatcher({ tenderId }: { tenderId: string }) {
  const stateQuery = useQuery({
    queryKey: reviewKeys.state(tenderId),
    queryFn: async () => (await fetch(`/api/tenders/${tenderId}/state`)).json(),
  });
  return <p>Observed state: {stateQuery.data?.id}</p>;
}

function AnalysisWatcher({ tenderId, onRead }: { tenderId: string; onRead: () => void }) {
  useQuery({
    queryKey: [...analysisKeys.prefix(tenderId), 'baseline', 'target', [], 'current'],
    queryFn: async () => {
      onRead();
      return null;
    },
  });
  return null;
}

describe('amendment reconciliation', () => {
  it('DB2 renders the newly refetched defer blocker unchecked', async () => {
    let recorded = false;
    let blockerReads = 0;
    const blocker = (status: 'clear' | 'blocked') =>
      json({
        verification_execution_id: executionId,
        status,
        blocking_decision_ids: status === 'blocked' ? ['decision-77'] : [],
        blocking_decisions:
          status === 'blocked'
            ? [
                {
                  id: 'decision-77',
                  tender_id: tender,
                  source_document_id: sourceId,
                  verification_execution_id: executionId,
                  decision: {
                    decision: 'defer',
                    rationale: 'Awaiting clarification',
                    decided_at: '2026-12-05T00:00:00Z',
                  },
                },
              ]
            : [],
      });
    apiFetchMock(
      (url) => {
        if (url.endsWith('/amendment-proposal')) return json(proposal);
        if (url.endsWith('/amendment-blockers')) {
          blockerReads += 1;
          return blocker(recorded ? 'blocked' : 'clear');
        }
        if (url.endsWith('/amendment-application'))
          return json({
            verification_execution_id: executionId,
            status: 'not_applied',
            reason_code: null,
            applications: [],
          });
        if (url.includes('/documents?')) return json([doc]);
        if (url.endsWith('/state')) return json(state);
        if (url.endsWith('/decisions')) return json([]);
        throw new Error(`Unexpected ${url}`);
      },
      () => {
        recorded = true;
        return json({ id: 'decision-77' }, 201);
      },
    );
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('radio', { name: 'Defer' }));
    await user.type(screen.getByLabelText('Why reject or defer?'), 'Please pause.');
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    expect(await screen.findByText('Rationale: Awaiting clarification')).toBeInTheDocument();
    const supersede = screen.getByRole('checkbox', {
      name: /Supersede these 1 decisions for this application only/,
    });
    expect(supersede).not.toBeChecked();
    expect(blockerReads).toBeGreaterThan(1);
  });

  it('DB5 keeps the reject/defer draft after a definitive 409 without blocker refetch', async () => {
    let blockerReads = 0;
    const calls = apiFetchMock(
      (url) => {
        if (url.endsWith('/amendment-proposal')) return json(proposal);
        if (url.endsWith('/amendment-blockers')) {
          blockerReads += 1;
          return json({
            verification_execution_id: executionId,
            status: 'clear',
            blocking_decision_ids: [],
            blocking_decisions: [],
          });
        }
        if (url.endsWith('/amendment-application'))
          return json({
            verification_execution_id: executionId,
            status: 'not_applied',
            reason_code: null,
            applications: [],
          });
        if (url.includes('/documents?')) return json([doc]);
        if (url.endsWith('/state')) return json(state);
        throw new Error(`Unexpected ${url}`);
      },
      () => json({ error: { code: 'decision_not_allowed', message: 'Decision not allowed' } }, 409),
    );
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('radio', { name: 'Defer' }));
    await user.type(screen.getByLabelText('Why reject or defer?'), 'Retain this note');
    await user.click(screen.getByRole('button', { name: 'Record decision' }));
    expect(await screen.findByText('Decision not allowed')).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Defer' })).toBeChecked();
    expect(screen.getByLabelText('Why reject or defer?')).toHaveValue('Retain this note');
    expect(blockerReads).toBe(1);
    expect(calls.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1);
  });

  it.each(['network', 'invalid 2xx'] as const)(
    'DB6 refetches history and never resubmits after %s',
    async (failure) => {
      const calls = apiFetchMock(
        (url) => {
          if (url.endsWith('/amendment-proposal')) return json(proposal);
          if (url.endsWith('/amendment-blockers'))
            return json({
              verification_execution_id: executionId,
              status: 'clear',
              blocking_decision_ids: [],
              blocking_decisions: [],
            });
          if (url.endsWith('/amendment-application'))
            return json({
              verification_execution_id: executionId,
              status: 'not_applied',
              reason_code: null,
              applications: [],
            });
          if (url.includes('/documents?')) return json([doc]);
          if (url.endsWith('/state')) return json(state);
          throw new Error(`Unexpected ${url}`);
        },
        () =>
          failure === 'network'
            ? Promise.reject(new TypeError('offline'))
            : new Response('invalid', { status: 201 }),
      );
      const user = userEvent.setup();
      harness(
        <>
          <DecisionHistoryWatcher tenderId={tender} executionId={executionId} />
          <DecisionForm tenderId={tender} execution={execution()} />
        </>,
      );
      await user.click(await screen.findByRole('radio', { name: 'Defer' }));
      await user.type(screen.getByLabelText('Why reject or defer?'), 'Wait');
      await user.click(screen.getByRole('button', { name: 'Record decision' }));
      expect(await screen.findByText(/decision outcome is unknown/i)).toBeInTheDocument();
      await waitFor(() =>
        expect(
          calls.mock.calls.filter(
            ([url, init]) => String(url).endsWith('/decisions') && init?.method !== 'POST',
          ).length,
        ).toBeGreaterThan(0),
      );
      expect(calls.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1);
    },
  );

  it('records only reject or defer while not applied and refreshes blocker data', async () => {
    const user = userEvent.setup();
    const fetchMock = standard();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(await screen.findByRole('radio', { name: 'Reject' })).not.toBeChecked();
    expect(screen.getByRole('radio', { name: 'Defer' })).not.toBeChecked();
    expect(screen.queryByRole('radio', { name: 'Accept' })).not.toBeInTheDocument();
    await user.type(screen.getByLabelText('Why reject or defer?'), '  Review pending  ');
    const submit = screen.getByRole('button', { name: 'Record decision' });
    expect(submit).toBeDisabled();
    await user.click(screen.getByRole('radio', { name: 'Defer' }));
    expect(submit).toBeEnabled();
    await user.dblClick(submit);
    await screen.findByText('Decision recorded.');
    const posts = fetchMock.mock.calls.filter(
      ([url, init]) => String(url).endsWith('/decisions') && init?.method === 'POST',
    );
    expect(posts).toHaveLength(1);
    expect(String(posts[0][0])).toBe(
      `/api/tenders/${tender}/verification-executions/${executionId}/decisions`,
    );
    expect(JSON.parse(String(posts[0][1]?.body))).toMatchObject({
      decision: 'defer',
      rationale: 'Review pending',
      decided_at: expect.any(String),
    });
    expect(
      fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/amendment-blockers')).length,
    ).toBeGreaterThan(1);
  });

  afterEach(() => {
    window.sessionStorage.clear();
    vi.unstubAllEnvs();
  });
  it('shows amendment apply as disabled in demo on the reconciliation screen', async () => {
    vi.stubEnv('VITE_APP_MODE', 'demo');
    const { TooltipProvider } = await import('@/components/ui/tooltip');
    harness(
      <TooltipProvider>
        <DecisionForm tenderId={tender} execution={execution()} />
      </TooltipProvider>,
    );
    expect(await screen.findByRole('button', { name: 'Apply amendment' })).toBeDisabled();
  });

  it('R1 renders reconciliation only for amendment proposal executions and keeps the original form', async () => {
    apiFetchMock(() =>
      json({
        verification_execution_id: executionId,
        status: 'clear',
        blocking_decision_ids: [],
        blocking_decisions: [],
      }),
    );
    harness(
      <DecisionForm tenderId={tender} execution={execution('exec-instruction', 'instructions')} />,
    );
    expect(
      await screen.findByText('Amendment decisions are recorded during amendment reconciliation.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Preview amendment' })).not.toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: 'accept' })).not.toBeInTheDocument();
  });

  it('R2 displays verbatim unverified proposal values and sends server fingerprint in the preview decision', async () => {
    const calls = standard();
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(
      await screen.findByText('Extracted amendment proposal — unverified candidate, not applied'),
    ).toBeInTheDocument();
    expect(screen.getByText('Previous value: 10.00')).toBeInTheDocument();
    expect(screen.getByText('Proposed value: 12.00')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Find server-matched targets' }));
    await screen.findByRole('radio', { name: /Bond requirement-1/ });
    await user.click(screen.getByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Reviewed source');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await screen.findByText('Resolution status: unresolved_target');
    const call = calls.mock.calls
      .filter(([url]) => String(url).endsWith('/amendments/resolve'))
      .at(-1);
    const body = JSON.parse(String(call?.[1]?.body));
    expect(body.source_document_ids).toEqual([sourceId]);
    expect(body.decision).toMatchObject({
      proposal_sha256: proposal.proposal_sha256,
      rationale: 'Reviewed source',
      selected_target_id: 'requirement-1',
    });
    expect(body.decision.id).toEqual(expect.any(String));
  });

  it('DC3/DC6 previews and applies v2 metadata and discards preview when category changes', async () => {
    const calls = standard(resolvedPreview);
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Reviewed category');
    const category = screen.getByRole('combobox', { name: /Requirement category/ });
    expect(category).toHaveTextContent('No category decision');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await screen.findByText('Resolution status: resolved');
    let resolveCalls = calls.mock.calls.filter(([url]) =>
      String(url).endsWith('/amendments/resolve'),
    );
    let body = JSON.parse(String(resolveCalls.at(-1)?.[1]?.body));
    expect(body.decision.version).toBe('amendment-review-v1');
    expect(body.decision).not.toHaveProperty('metadata_approval');
    await user.click(category);
    await user.keyboard('{ArrowDown}');
    await user.click(await screen.findByRole('option', { name: 'mandatory_requirement' }));
    expect(screen.queryByText('Resolution status: resolved')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await screen.findByText('Resolution status: resolved');
    resolveCalls = calls.mock.calls.filter(([url]) => String(url).endsWith('/amendments/resolve'));
    body = JSON.parse(String(resolveCalls.at(-1)?.[1]?.body));
    expect(body.decision).toMatchObject({
      version: 'amendment-review-v2',
      metadata_approval: {
        category: { action: 'approved', value: 'mandatory_requirement' },
        normalized: { action: 'unknown' },
      },
    });
    await user.click(category);
    await user.keyboard('{ArrowDown}');
    await user.click(await screen.findByRole('option', { name: 'date' }));
    expect(screen.queryByText('Resolution status: resolved')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await screen.findByText('Resolution status: resolved');
    resolveCalls = calls.mock.calls.filter(([url]) => String(url).endsWith('/amendments/resolve'));
    body = JSON.parse(String(resolveCalls.at(-1)?.[1]?.body));
    expect(body.decision.metadata_approval.category.value).toBe('date');
    await user.click(screen.getByRole('button', { name: 'Apply amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Confirm apply' }));
    await waitFor(() =>
      expect(
        calls.mock.calls.some(
          ([url, init]) =>
            String(url).endsWith('/amendments/apply') &&
            JSON.parse(String(init?.body)).decisions[0].metadata_approval.category.value === 'date',
        ),
      ).toBe(true),
    );
  });

  it('DC4 hides category approval for a removal proposal', async () => {
    const calls = standard(resolvedPreview);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) =>
      String(url).endsWith('/amendment-proposal')
        ? json({ ...proposal, proposal: { ...proposal.proposal, intent: 'remove' } })
        : original(url, init),
    );
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await screen.findByRole('button', { name: 'Find server-matched targets' });
    expect(screen.queryByLabelText(/Requirement category/)).not.toBeInTheDocument();
  });

  it('DC5 treats metadata_decision_required as definitive and clears pending apply', async () => {
    const calls = standard(resolvedPreview);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) =>
      String(url).endsWith('/amendments/apply')
        ? json(
            {
              status: 'precondition_failed',
              reason_code: 'metadata_decision_required',
            },
            409,
          )
        : original(url, init),
    );
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Apply');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    expect(await screen.findByRole('status')).toHaveTextContent('The amendment was not applied.');
    expect(screen.getByText(/requirement carries approved metadata/i)).toBeInTheDocument();
    expect(screen.getByText('The amendment was not applied.')).toBeInTheDocument();
    expect(
      window.sessionStorage.getItem(`tenderdiff:pending-amendment-apply:${tender}:${executionId}`),
    ).toBeNull();
    expect(
      screen.queryByRole('button', { name: 'Resend the identical request' }),
    ).not.toBeInTheDocument();
  });

  it('R3 keeps blocker preview disabled until explicit supersession and uses the returned IDs verbatim', async () => {
    const blocker = {
      id: 'decision-77',
      tender_id: tender,
      source_document_id: sourceId,
      verification_execution_id: 'other-execution',
      decision: {
        decision: 'defer',
        rationale: 'Wait',
        decided_at: '2026-01-01T00:00:00Z',
        reviewer: 'local_unattributed',
      },
    };
    const calls = apiFetchMock((url) => {
      if (url.endsWith('/amendment-proposal')) return json(proposal);
      if (url.endsWith('/amendment-blockers'))
        return json({
          verification_execution_id: executionId,
          status: 'blocked',
          blocking_decision_ids: ['decision-77'],
          blocking_decisions: [blocker],
        });
      if (url.includes('/documents?')) return json([doc]);
      if (url.endsWith('/state')) return json(state);
      if (url.endsWith('/amendments/resolve'))
        return json({
          status: 'unresolved_target',
          reason: 'No target',
          candidate_target_ids: ['requirement-1'],
          accepted: null,
          evidence: null,
          decision_id: 'd',
          verification_execution_id: executionId,
          proposal_sha256: proposal.proposal_sha256,
          preconditions: null,
        });
      throw new Error(`Unexpected request ${url}`);
    });
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await screen.findByText('Recorded on another execution with identical inputs.');
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Use blocker supersession');
    expect(screen.getByRole('checkbox', { name: /Supersede these 1 decisions/ })).not.toBeChecked();
    expect(screen.getByRole('button', { name: 'Preview amendment' })).toBeDisabled();
    await user.click(screen.getByRole('checkbox', { name: /Supersede these 1 decisions/ }));
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await screen.findByText('Resolution status: unresolved_target');
    const body = JSON.parse(
      String(
        calls.mock.calls.filter(([url]) => String(url).endsWith('/amendments/resolve')).at(-1)?.[1]
          ?.body,
      ),
    );
    expect(body.decision.supersedes_review_decision_ids).toEqual(['decision-77']);
  });

  it('discards supersession confirmation when the blocker set changes', async () => {
    let blockerReads = 0;
    const calls = apiFetchMock((url) => {
      if (url.endsWith('/amendment-proposal')) return json(proposal);
      if (url.endsWith('/amendment-blockers')) {
        blockerReads++;
        const ids = blockerReads < 2 ? ['A'] : ['A', 'B'];
        return json({
          verification_execution_id: executionId,
          status: 'blocked',
          blocking_decision_ids: ids,
          blocking_decisions: ids.map((id) => ({
            id,
            tender_id: tender,
            source_document_id: sourceId,
            verification_execution_id: executionId,
            decision: { decision: 'defer', rationale: 'Wait', decided_at: 'now' },
          })),
        });
      }
      if (url.includes('/documents?')) return json([doc]);
      if (url.endsWith('/state')) return json(state);
      if (url.endsWith('/amendments/resolve'))
        return json({ ...resolvedPreview, status: 'unresolved_target' });
      throw new Error(`Unexpected request ${url}`);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={client}>
        <DecisionForm tenderId={tender} execution={execution()} />
      </QueryClientProvider>,
    );
    await screen.findByRole('checkbox', { name: /Supersede these 1 decisions/ });
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Review blocker set');
    await user.click(screen.getByRole('checkbox', { name: /Supersede these 1 decisions/ }));
    await client.refetchQueries({ queryKey: reconciliationKeys.blockers(tender, executionId) });
    expect(
      await screen.findByRole('checkbox', { name: /Supersede these 2 decisions/ }),
    ).not.toBeChecked();
    expect(screen.getByRole('alert')).toHaveTextContent(
      'blocker set changed and must be reviewed again',
    );
    expect(screen.getByRole('button', { name: 'Preview amendment' })).toBeDisabled();
    expect(
      calls.mock.calls
        .filter(([url]) => String(url).endsWith('/amendments/resolve'))
        .map(([, init]) => init?.body)
        .filter((body) => String(body).includes('supersedes_review_decision_ids')),
    ).toHaveLength(0);
    await user.click(screen.getByRole('checkbox', { name: /Supersede these 2 decisions/ }));
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await screen.findByText('Resolution status: unresolved_target');
    const previewBody = JSON.parse(
      String(
        calls.mock.calls.filter(([url]) => String(url).endsWith('/amendments/resolve')).at(-1)?.[1]
          ?.body,
      ),
    );
    expect(previewBody.decision.supersedes_review_decision_ids).toEqual(['A', 'B']);
  });

  it('R4 requires state and source documents and identifies the target as a server match', async () => {
    const calls = standard();
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    expect(await screen.findByText('Server-matched target')).toBeInTheDocument();
    expect(
      calls.mock.calls.some(([url]) => String(url).endsWith('/documents?limit=100&offset=0')),
    ).toBe(true);
  });

  it('shows an add operation requirement name and value from the resolved operation', async () => {
    const calls = standard({
      ...resolvedPreview,
      accepted: {
        operation: {
          kind: 'add',
          requirement: { name: 'Site visit', value: { kind: 'text', value: 'Mandatory' } },
        },
      },
      preconditions: { ...resolvedPreview.preconditions, target: null },
    });
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) =>
      String(url).endsWith('/amendment-proposal')
        ? json({ ...proposal, proposal: { ...proposal.proposal, intent: 'add' } })
        : original(url, init),
    );
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.type(await screen.findByLabelText('Approved requirement name'), 'Site visit');
    await user.type(screen.getByLabelText('Rationale'), 'Add required site visit');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    expect(await screen.findByText('Requirement name: Site visit')).toBeInTheDocument();
    expect(screen.getByText('New value: Mandatory')).toBeInTheDocument();
  });

  it('lets a reviewer classify an unresolved proposal and sends the human intent', async () => {
    const calls = standard({
      ...resolvedPreview,
      accepted: {
        operation: {
          kind: 'add',
          requirement: {
            name: 'Holiday patrols',
            value: { kind: 'text', value: 'Two patrols are required' },
          },
        },
      },
      preconditions: { ...resolvedPreview.preconditions, target: null },
    });
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) =>
      String(url).endsWith('/amendment-proposal')
        ? json({
            ...proposal,
            proposal: {
              ...proposal.proposal,
              intent: 'unresolved',
              previous_value: null,
              proposed_value: null,
              issue: 'The addendum does not say whether this adds or updates.',
              evidence: [{ page_number: 1, quote: 'Two patrols are required' }],
            },
          })
        : original(url, init),
    );
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(await screen.findByText('Two patrols are required')).toBeInTheDocument();
    expect(
      screen.queryByText(
        'This proposal intent cannot be applied through amendment reconciliation.',
      ),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Approved requirement name')).not.toBeInTheDocument();
    await user.click(screen.getByLabelText('Adds a new requirement'));
    await user.type(screen.getByLabelText('Approved requirement name'), 'Holiday patrols');
    await user.type(screen.getByLabelText('Rationale'), 'Addendum 1 answer adds this duty');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    expect(await screen.findByText('Requirement name: Holiday patrols')).toBeInTheDocument();
    const resolveCall = calls.mock.calls.find(([url]) =>
      String(url).endsWith('/amendments/resolve'),
    )!;
    expect(JSON.parse(String(resolveCall[1]!.body)).decision).toMatchObject({
      resolved_intent: 'add',
      approved_addition_name: 'Holiday patrols',
    });
  });

  it('R5 submits one exact apply body with server preconditions and locks duplicate submits', async () => {
    let resolveCount = 0;
    let analysisReads = 0;
    let applied = false;
    const resolution = resolvedPreview;
    const calls = standard(resolution);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) => {
      if (String(url).endsWith('/amendments/apply')) {
        applied = true;
        return json({
          status: 'applied',
          reason_code: 'applied',
          resulting_state: { id: 's2', version: 2, as_of_order: 1 },
        });
      }
      if (String(url).endsWith('/amendments/resolve')) resolveCount++;
      if (String(url).endsWith('/state')) {
        return json(applied ? { ...state, id: 'state-2', version: 2 } : state);
      }
      if (String(url).endsWith('/history')) return json([]);
      return original(url, init);
    });
    const user = userEvent.setup();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <>
          <StateWatcher tenderId={tender} />
          <HistoryWatcher tenderId={tender} />
          <AnalysisWatcher tenderId={tender} onRead={() => analysisReads++} />
          <DecisionForm tenderId={tender} execution={execution()} />
        </>
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Apply change');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await screen.findByRole('button', { name: 'Apply amendment' });
    await client.refetchQueries({ queryKey: reviewKeys.state(tender) });
    await client.refetchQueries({ queryKey: reconciliationKeys.blockers(tender, executionId) });
    const analysisReadsBeforeApply = analysisReads;
    expect(screen.getByRole('button', { name: 'Apply amendment' })).toBeInTheDocument();
    const stateReadsBeforeApply = calls.mock.calls.filter(([url]) =>
      String(url).endsWith('/state'),
    ).length;
    const historyReadsBeforeApply = calls.mock.calls.filter(([url]) =>
      String(url).endsWith('/history'),
    ).length;
    await user.click(screen.getByRole('button', { name: 'Apply amendment' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('state version 1 (state state-1)');
    const confirm = screen.getByRole('button', { name: 'Confirm apply' });
    await act(async () => {
      confirm.click();
      confirm.click();
    });
    await waitFor(() =>
      expect(
        calls.mock.calls.filter(([url]) => String(url).endsWith('/amendments/apply')),
      ).toHaveLength(1),
    );
    const body = JSON.parse(
      String(
        calls.mock.calls.find(([url]) => String(url).endsWith('/amendments/apply'))?.[1]?.body,
      ),
    );
    const previewCall = calls.mock.calls
      .filter(([url]) => String(url).endsWith('/amendments/resolve'))
      .at(-1);
    const previewBody = JSON.parse(String(previewCall?.[1]?.body));
    expect(body.expected).toEqual(previewBody.decision.prior_state);
    expect(body.decisions).toHaveLength(1);
    expect(body.preconditions).toEqual([resolution.preconditions]);
    expect(body.preconditions[0].target.revision_id).toBe('revision-1');
    expect(resolveCount).toBe(2);
    expect(screen.getByRole('status')).toHaveTextContent(/Applied — new state version 2/);
    expect(screen.getByRole('link', { name: 'Current state' })).toBeInTheDocument();
    expect(screen.queryByText('The amendment was not applied.')).not.toBeInTheDocument();
    await waitFor(() => {
      expect(
        calls.mock.calls.filter(([url]) => String(url).endsWith('/state')).length,
      ).toBeGreaterThan(stateReadsBeforeApply);
      expect(
        calls.mock.calls.filter(([url]) => String(url).endsWith('/history')).length,
      ).toBeGreaterThan(historyReadsBeforeApply);
      expect(screen.getByText('Observed state: state-2')).toBeInTheDocument();
      expect(analysisReads).toBeGreaterThan(analysisReadsBeforeApply);
    });
    expect(screen.queryByRole('button', { name: 'Preview amendment' })).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Find server-matched targets' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Rationale')).not.toBeInTheDocument();
  });

  it('discards an open preview when the prior state ID changes', async () => {
    let stateReads = 0;
    const calls = standard(resolvedPreview);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) => {
      if (String(url).endsWith('/state')) {
        stateReads++;
        return json(stateReads === 1 ? state : { ...state, id: 'state-2', version: 2 });
      }
      return original(url, init);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={client}>
        <DecisionForm tenderId={tender} execution={execution()} />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Preview against baseline');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await client.refetchQueries({ queryKey: reviewKeys.state(tender) });
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Apply amendment' })).not.toBeInTheDocument();
      expect(screen.getByRole('status')).toHaveTextContent(
        'Preview discarded because the state or blockers changed. Preview again.',
      );
    });
  });

  it('discards a clear-blocker preview when blockers become blocked', async () => {
    let blockerReads = 0;
    const blocker = {
      id: 'new-blocker',
      tender_id: tender,
      source_document_id: sourceId,
      verification_execution_id: 'other-execution',
      decision: { decision: 'defer', rationale: 'Wait', decided_at: 'now' },
    };
    apiFetchMock((url) => {
      if (url.endsWith('/amendment-proposal')) return json(proposal);
      if (url.endsWith('/amendment-blockers')) {
        blockerReads++;
        return blockerReads === 1
          ? json({
              verification_execution_id: executionId,
              status: 'clear',
              blocking_decision_ids: [],
              blocking_decisions: [],
            })
          : json({
              verification_execution_id: executionId,
              status: 'blocked',
              blocking_decision_ids: ['new-blocker'],
              blocking_decisions: [blocker],
            });
      }
      if (url.includes('/documents?')) return json([doc]);
      if (url.endsWith('/state')) return json(state);
      if (url.endsWith('/amendments/resolve')) return json(resolvedPreview);
      throw new Error(`Unexpected request ${url}`);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={client}>
        <DecisionForm tenderId={tender} execution={execution()} />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Preview against clear history');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await screen.findByRole('button', { name: 'Apply amendment' });
    await client.refetchQueries({ queryKey: reconciliationKeys.blockers(tender, executionId) });
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Apply amendment' })).not.toBeInTheDocument();
      expect(screen.getByRole('status')).toHaveTextContent(
        'Preview discarded because the state or blockers changed. Preview again.',
      );
    });
    expect(screen.getByRole('checkbox', { name: /Supersede these 1 decisions/ })).not.toBeChecked();
  });

  it('R7 reports replay without rendering the response as a resulting snapshot', async () => {
    const calls = standard(resolvedPreview);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) =>
      String(url).endsWith('/amendments/apply')
        ? json({
            status: 'already_applied',
            reason_code: 'decision_in_history',
            resulting_state: null,
          })
        : original(url, init),
    );
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Replay unchanged decision');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    expect(await screen.findByRole('status')).toHaveTextContent(
      'already applied earlier; no new version was created',
    );
    expect(screen.queryByText(/new state version/)).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Current state' })).not.toBeInTheDocument();
  });

  it('serializes amendment conflict decisions and confirms a recorded decision', async () => {
    const conflict = {
      id: 'f'.repeat(64),
      kind: 'amendment',
      status: 'open',
      snapshot: {
        reference: {
          conflict_code: 'target_value_mismatch',
          target_requirement_id: 'requirement-1',
        },
        inputs: [{ input_id: 'op-1' }],
      },
    };
    let release!: (response: Response) => void;
    const calls = standard(resolvedPreview);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) => {
      if (String(url).endsWith('/amendments/apply'))
        return json(
          {
            status: 'conflict',
            reason_code: 'application_conflict_gate',
            conflict_ids: [conflict.id],
            operation_ids: ['op-1'],
          },
          409,
        );
      if (String(url).endsWith('/conflicts')) return json([conflict]);
      if (String(url).includes(`/conflicts/${conflict.id}/decisions`))
        return new Promise<Response>((resolve) => {
          release = resolve;
        });
      if (String(url).endsWith('/issues')) return json([]);
      return original(url, init);
    });
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Apply');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    expect(
      await screen.findByText(
        /Accepting the only input records a decision but does not repair the failed precondition/,
      ),
    ).toBeInTheDocument();
    await user.click(await screen.findByRole('radio', { name: 'accept' }));
    await user.click(screen.getByRole('radio', { name: 'Accept operation ID: op-1' }));
    await user.type(screen.getAllByLabelText('Rationale').at(-1)!, 'Resolve conflict');
    const submit = screen.getByRole('button', { name: 'Record conflict decision' });
    await act(async () => {
      submit.click();
      submit.click();
    });
    expect(
      calls.mock.calls.filter(([url]) =>
        String(url).includes(`/conflicts/${conflict.id}/decisions`),
      ),
    ).toHaveLength(1);
    expect(submit).toBeDisabled();
    await act(async () => release(json({ id: 'recorded' })));
    expect(await screen.findByText('Conflict decision recorded.')).toHaveAttribute(
      'role',
      'status',
    );
  });

  it('shows a conflict decision failure accessibly without retrying', async () => {
    const conflict = {
      id: 'f'.repeat(64),
      kind: 'amendment',
      status: 'open',
      snapshot: {
        reference: {
          conflict_code: 'target_value_mismatch',
          target_requirement_id: 'requirement-1',
        },
        inputs: [{ input_id: 'op-1' }],
      },
    };
    const calls = standard(resolvedPreview);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) => {
      if (String(url).endsWith('/amendments/apply'))
        return json(
          {
            status: 'conflict',
            reason_code: 'application_conflict_gate',
            conflict_ids: [conflict.id],
          },
          409,
        );
      if (String(url).endsWith('/conflicts')) return json([conflict]);
      if (String(url).includes(`/conflicts/${conflict.id}/decisions`))
        return json({ error: { code: 'decision_rejected', message: 'Decision rejected' } }, 409);
      if (String(url).endsWith('/issues')) return json([]);
      return original(url, init);
    });
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Apply');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    await user.click(await screen.findByRole('radio', { name: 'defer' }));
    await user.type(screen.getAllByLabelText('Rationale').at(-1)!, 'Defer');
    await user.click(screen.getByRole('button', { name: 'Record conflict decision' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Decision rejected');
    expect(
      calls.mock.calls.filter(([url]) =>
        String(url).includes(`/conflicts/${conflict.id}/decisions`),
      ),
    ).toHaveLength(1);
  });

  it('R8 renders a 409 outcome and lists its amendment conflict for the existing explicit review actions', async () => {
    const conflict = {
      id: 'f'.repeat(64),
      kind: 'amendment',
      status: 'open',
      snapshot: {
        reference: {
          conflict_code: 'target_value_mismatch',
          target_requirement_id: 'requirement-1',
        },
        inputs: [{ input_id: 'operation-1' }, { input_id: 'operation-2' }],
      },
    };
    const calls = standard(resolvedPreview);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) => {
      if (String(url).endsWith('/amendments/apply'))
        return json(
          {
            status: 'conflict',
            reason_code: 'application_conflict_gate',
            conflict_ids: [conflict.id],
          },
          409,
        );
      if (String(url).endsWith('/conflicts')) return json([conflict]);
      if (String(url).endsWith('/issues')) return json([]);
      return original(url, init);
    });
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Apply and review');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    expect(await screen.findByText('Status: conflict')).toBeInTheDocument();
    expect(screen.getByText('Reason code: application_conflict_gate')).toBeInTheDocument();
    expect(screen.getByText('The amendment was not applied.')).toBeInTheDocument();
    expect(await screen.findByText('Code: target_value_mismatch')).toBeInTheDocument();
    expect(screen.getByText('Operation ID: operation-1')).toBeInTheDocument();
    expect(screen.getByText('Operation ID: operation-2')).toBeInTheDocument();
  });

  it('R10 discards a preview when rationale changes', async () => {
    standard(resolvedPreview);
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    const rationale = screen.getByLabelText('Rationale');
    await user.type(rationale, 'First preview');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    expect(await screen.findByRole('button', { name: 'Apply amendment' })).toBeInTheDocument();
    await user.type(rationale, ' changed');
    expect(screen.queryByRole('button', { name: 'Apply amendment' })).not.toBeInTheDocument();
  });

  it('R9 treats invalid 2xx apply responses as unknown and offers an identical explicit resend', async () => {
    const calls = standard({
      status: 'resolved',
      reason: 'Resolved',
      candidate_target_ids: ['requirement-1'],
      accepted: {
        operation: {
          kind: 'update',
          target_requirement_id: 'requirement-1',
          new_value: { kind: 'decimal', value: '12.00' },
        },
      },
      evidence: { quote: 'Bond shall be 12.00' },
      decision_id: 'decision',
      verification_execution_id: executionId,
      proposal_sha256: proposal.proposal_sha256,
      preconditions: {
        prior_state: { id: state.id, version: 1, as_of_order: 0 },
        operation_id: 'op',
        source_document_id: sourceId,
        source_sha256: 'a'.repeat(64),
        operation_version: '1',
        operation_sha256: 'd'.repeat(64),
        target: {
          requirement_id: 'requirement-1',
          revision_id: 'revision-1',
          current_value_sha256: 'e'.repeat(64),
        },
      },
    });
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) =>
      String(url).endsWith('/amendments/apply')
        ? new Response('{', { status: 200 })
        : original(url, init),
    );
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Retry safely');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    expect(await screen.findByRole('status')).toHaveTextContent(
      'The application outcome is unknown',
    );
    const retry = await screen.findByRole('button', { name: 'Resend the identical request' });
    await user.click(retry);
    await waitFor(() =>
      expect(
        calls.mock.calls.filter(([url]) => String(url).endsWith('/amendments/apply')),
      ).toHaveLength(2),
    );
    const bodies = calls.mock.calls
      .filter(([url]) => String(url).endsWith('/amendments/apply'))
      .map(([, init]) => init?.body);
    expect(bodies[1]).toBe(bodies[0]);
  });

  it('keeps an uncertain add operation locked across a state change and remount until identical replay', async () => {
    const calls = standard({
      ...resolvedPreview,
      accepted: {
        operation: {
          kind: 'add',
          requirement: { name: 'Site visit', value: { kind: 'text', value: 'Mandatory' } },
        },
      },
      preconditions: { ...resolvedPreview.preconditions, target: null },
    });
    const original = calls.getMockImplementation()!;
    let applied = false;
    calls.mockImplementation((url, init) => {
      if (String(url).endsWith('/amendment-proposal'))
        return json({ ...proposal, proposal: { ...proposal.proposal, intent: 'add' } });
      if (String(url).endsWith('/amendments/apply')) {
        if (!applied) {
          applied = true;
          throw new Error('network disconnected');
        }
        return json({ status: 'already_applied', reason_code: 'decision_in_history' });
      }
      if (String(url).endsWith('/state'))
        return json(applied ? { ...state, id: 'state-committed', version: 2 } : state);
      if (String(url).endsWith('/history')) return json([]);
      return original(url, init);
    });
    const user = userEvent.setup();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const panel = () => (
      <QueryClientProvider client={client}>
        <>
          <HistoryWatcher tenderId={tender} />
          <DecisionForm tenderId={tender} execution={execution()} />
        </>
      </QueryClientProvider>
    );
    const view = render(panel());
    await user.type(await screen.findByLabelText('Approved requirement name'), 'Site visit');
    await user.type(screen.getByLabelText('Rationale'), 'Add a site visit requirement');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    expect(await screen.findByText(/The application outcome is unknown/)).toHaveAttribute(
      'role',
      'status',
    );
    await client.refetchQueries({ queryKey: reviewKeys.state(tender) });
    expect(screen.getByText(/The application outcome is unknown/)).toHaveTextContent(
      'A changed state version does not prove whether it was applied',
    );
    expect(screen.queryByText(/Preview again/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Preview amendment' })).toBeDisabled();
    expect(screen.getByLabelText('Approved requirement name')).toBeDisabled();
    expect(screen.getByLabelText('Rationale')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Apply amendment' })).not.toBeInTheDocument();
    expect(screen.queryByText('Find server-matched targets')).not.toBeInTheDocument();

    view.unmount();
    render(panel());
    expect(screen.getByText(/The application outcome is unknown/)).toHaveAttribute(
      'role',
      'status',
    );
    const resend = await screen.findByRole('button', { name: 'Resend the identical request' });
    expect(screen.getByRole('button', { name: 'Preview amendment' })).toBeDisabled();
    await user.click(resend);
    expect(await screen.findByRole('status')).toHaveTextContent(
      'already applied earlier; no new version was created',
    );
    expect(
      screen.queryByRole('button', { name: 'Resend the identical request' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Preview amendment' })).not.toBeInTheDocument();
    expect(
      screen.getByText(/a new preview would create a different operation/),
    ).toBeInTheDocument();

    const applyCalls = calls.mock.calls.filter(([url]) =>
      String(url).endsWith('/amendments/apply'),
    );
    const applyBodies = applyCalls.map(([, init]) => String(init?.body));
    expect(applyBodies).toHaveLength(2);
    expect(applyBodies[1]).toBe(applyBodies[0]);
    const resolveCalls = calls.mock.calls.filter(([url]) =>
      String(url).endsWith('/amendments/resolve'),
    );
    expect(resolveCalls).toHaveLength(1);
    const decisionIds = [
      ...resolveCalls.map(([, init]) => JSON.parse(String(init?.body)).decision.id),
      ...applyBodies.map((body) => JSON.parse(body).decisions[0].id),
    ];
    expect(new Set(decisionIds).size).toBe(1);
  });

  it('treats definitive apply rejection as not applied and clears the resend body', async () => {
    const calls = standard(resolvedPreview);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) =>
      String(url).endsWith('/amendments/apply')
        ? json({ error: { code: 'precondition_failed', message: 'Target value changed' } }, 409)
        : original(url, init),
    );
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Apply');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    expect(await screen.findByRole('status')).toHaveTextContent(
      'The amendment was not applied. precondition_failed: Target value changed',
    );
    expect(screen.getByText('The amendment was not applied.')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Resend the identical request' }),
    ).not.toBeInTheDocument();
  });

  it('keeps a 5xx apply failure in the unknown outcome and identical resend path', async () => {
    const calls = standard(resolvedPreview);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) =>
      String(url).endsWith('/amendments/apply')
        ? json({ error: { code: 'persistence_unavailable', message: 'Try later' } }, 503)
        : original(url, init),
    );
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Apply');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    expect(await screen.findByRole('status')).toHaveTextContent(
      'The application outcome is unknown',
    );
    expect(
      await screen.findByRole('button', { name: 'Resend the identical request' }),
    ).toBeInTheDocument();
  });

  it('refetches history on stale_state apply outcome', async () => {
    let historyReads = 0;
    const calls = standard(resolvedPreview);
    const original = calls.getMockImplementation()!;
    calls.mockImplementation((url, init) => {
      if (String(url).endsWith('/amendments/apply'))
        return json({ status: 'stale_state', reason_code: 'state_changed' }, 409);
      if (String(url).endsWith('/history')) {
        historyReads++;
        return json([]);
      }
      return original(url, init);
    });
    const user = userEvent.setup();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <>
          <HistoryWatcher tenderId={tender} />
          <DecisionForm tenderId={tender} execution={execution()} />
        </>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(historyReads).toBe(1));
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Apply');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    await waitFor(() => expect(historyReads).toBeGreaterThan(1));
  });

  it('R11 isolates a late proposal response after execution selection changes', async () => {
    let release!: (response: Response) => void;
    apiFetchMock((url) => {
      if (url.endsWith('/amendment-proposal') && url.includes(executionId))
        return new Promise<Response>((resolve) => {
          release = resolve;
        });
      if (url.endsWith('/amendment-proposal'))
        return json({
          ...proposal,
          verification_execution_id: 'execution-2',
          proposal: { ...proposal.proposal, target_description: 'Second execution value' },
        });
      if (url.endsWith('/amendment-blockers'))
        return json({
          verification_execution_id: 'execution-2',
          status: 'clear',
          blocking_decision_ids: [],
          blocking_decisions: [],
        });
      if (url.includes('/documents?')) return json([doc]);
      if (url.endsWith('/state')) return json(state);
      throw new Error(`Unexpected ${url}`);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const view = render(
      <QueryClientProvider client={client}>
        <DecisionForm tenderId={tender} execution={execution()} />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(release).toBeDefined());
    view.rerender(
      <QueryClientProvider client={client}>
        <DecisionForm tenderId={tender} execution={execution('execution-2')} />
      </QueryClientProvider>,
    );
    expect(
      await screen.findByText('Target description: Second execution value'),
    ).toBeInTheDocument();
    release(json(proposal));
    await waitFor(() =>
      expect(screen.queryByText('Target description: Bond')).not.toBeInTheDocument(),
    );
  });

  it('R12 pages documents until a short page, preserving pagination URLs', async () => {
    let offset0 = false;
    const calls = apiFetchMock((url) => {
      if (url.endsWith('/amendment-proposal')) return json(proposal);
      if (url.endsWith('/amendment-blockers'))
        return json({
          verification_execution_id: executionId,
          status: 'clear',
          blocking_decision_ids: [],
          blocking_decisions: [],
        });
      if (url.includes('offset=0')) {
        offset0 = true;
        return json(Array.from({ length: 100 }, (_, i) => ({ ...doc, id: `doc-${i}` })));
      }
      if (url.includes('offset=100')) return json([doc]);
      if (url.includes('offset=200')) return json([]);
      if (url.endsWith('/state')) return json(state);
      if (url.endsWith('/amendments/resolve'))
        return json({
          ...resolvedPreview,
          status: 'unresolved_target',
          accepted: null,
          preconditions: null,
        });
      throw new Error(`Unexpected ${url}`);
    });
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'All sources');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await screen.findByText('Resolution status: unresolved_target');
    expect(offset0).toBe(true);
    const resolveCall = calls.mock.calls
      .filter(([url]) => String(url).endsWith('/amendments/resolve'))
      .at(-1);
    expect(JSON.parse(String(resolveCall?.[1]?.body)).source_document_ids).toEqual([
      ...Array.from({ length: 100 }, (_, i) => `doc-${i}`),
      sourceId,
    ]);
    await waitFor(() =>
      expect(screen.queryByText('Loading all source documents…')).not.toBeInTheDocument(),
    );
  });

  it('R13 labels form fields and reports proposal failures accessibly', async () => {
    apiFetchMock((url) =>
      url.endsWith('/amendment-proposal')
        ? json(
            {
              error: { code: 'amendment_proposal_unavailable', message: 'Proposal is unavailable' },
            },
            409,
          )
        : json({
            verification_execution_id: executionId,
            status: 'clear',
            blocking_decision_ids: [],
            blocking_decisions: [],
          }),
    );
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(await screen.findByText('Proposal is unavailable')).toHaveAttribute('role', 'alert');
    expect(screen.queryByRole('button', { name: 'Preview amendment' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Preview amendment' })).toBeDisabled();
  });

  it('U1 shows an applied proposal on mount and makes review actions unavailable', async () => {
    const calls = standard(resolvedPreview, {
      verification_execution_id: executionId,
      status: 'applied',
      reason_code: null,
      applications: [
        {
          operation_id: 'op-1',
          decision_id: 'decision-1',
          verification_execution_id: executionId,
          operation_kind: 'add',
          requirement_id: 'req-1',
          change_id: 'change-1',
          resulting_state: { id: 'state-2', version: 2, as_of_order: 1 },
          superseded_review_decision_ids: [],
        },
      ],
    });
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(await screen.findByText('Already applied in state version 2.')).toBeInTheDocument();
    const proposalHeading = screen.getByRole('heading', {
      name: 'Extracted amendment proposal — applied',
    });
    expect(proposalHeading).toBeInTheDocument();
    expect(
      within(proposalHeading.closest('section')!).queryByText(/not applied/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('heading', { name: 'Record amendment review decision' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Find server-matched targets' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Preview amendment' })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Rationale')).not.toBeInTheDocument();
    expect(calls.mock.calls.some(([url]) => String(url).endsWith('/amendments/resolve'))).toBe(
      false,
    );
    expect(calls.mock.calls.some(([url]) => String(url).endsWith('/amendments/apply'))).toBe(false);
  });

  it('U2 keeps preview unavailable when application status is loading, invalid, failed, or ambiguous', async () => {
    let releaseApplication!: (response: Response) => void;
    apiFetchMock((url) => {
      if (url.endsWith('/amendment-proposal')) return json(proposal);
      if (url.endsWith('/amendment-blockers'))
        return json({
          verification_execution_id: executionId,
          status: 'clear',
          blocking_decision_ids: [],
          blocking_decisions: [],
        });
      if (url.endsWith('/amendment-application'))
        return new Promise<Response>((resolve) => {
          releaseApplication = resolve;
        });
      if (url.includes('/documents?')) return json([doc]);
      if (url.endsWith('/state')) return json(state);
      throw new Error(`Unexpected ${url}`);
    });
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(
      await screen.findByText('Checking whether this proposal has already been applied…'),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('heading', { name: 'Record amendment review decision' }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Preview amendment' })).toBeDisabled();
    await act(async () => {
      releaseApplication(
        json({
          verification_execution_id: executionId,
          status: 'not_applied',
          reason_code: null,
          applications: [],
        }),
      );
    });
    await waitFor(() =>
      expect(
        screen.queryByText('Checking whether this proposal has already been applied…'),
      ).not.toBeInTheDocument(),
    );
    cleanup();
    window.sessionStorage.clear();

    for (const applicationResult of [
      json({ bad: true }),
      json({
        verification_execution_id: executionId,
        status: 'ambiguous',
        reason_code: 'application_identity_ambiguous',
        applications: null,
      }),
      json({ error: { code: 'persistence_unavailable', message: 'Unavailable' } }, 503),
    ]) {
      apiFetchMock((url) => {
        if (url.endsWith('/amendment-proposal')) return json(proposal);
        if (url.endsWith('/amendment-blockers'))
          return json({
            verification_execution_id: executionId,
            status: 'clear',
            blocking_decision_ids: [],
            blocking_decisions: [],
          });
        if (url.endsWith('/amendment-application')) return applicationResult;
        if (url.includes('/documents?')) return json([doc]);
        if (url.endsWith('/state')) return json(state);
        throw new Error(`Unexpected ${url}`);
      });
      harness(<DecisionForm tenderId={tender} execution={execution()} />);
      const previewButton = await screen.findByRole('button', { name: 'Preview amendment' });
      await waitFor(() => expect(previewButton).toBeDisabled());
      expect(
        await screen.findByRole('heading', {
          name: 'Extracted amendment proposal — unverified candidate',
        }),
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('heading', {
          name: /Extracted amendment proposal — (?:applied|unverified candidate, not applied)/,
        }),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('heading', { name: 'Record amendment review decision' }),
      ).not.toBeInTheDocument();
      expect(screen.queryByText('Resolution status: resolved')).not.toBeInTheDocument();
      cleanup();
      window.sessionStorage.clear();
    }
  });

  it('U3 labels superseded blockers while retaining other review decisions', async () => {
    standard(
      resolvedPreview,
      {
        verification_execution_id: executionId,
        status: 'applied',
        reason_code: null,
        applications: [
          {
            operation_id: 'op',
            decision_id: 'applied-decision',
            verification_execution_id: executionId,
            operation_kind: 'update',
            requirement_id: 'r',
            change_id: 'c',
            resulting_state: { id: 's2', version: 2, as_of_order: 1 },
            superseded_review_decision_ids: ['blocker-1'],
          },
        ],
      },
      {
        verification_execution_id: executionId,
        status: 'blocked',
        blocking_decision_ids: ['blocker-1', 'blocker-2'],
        blocking_decisions: ['blocker-1', 'blocker-2'].map((id) => ({
          id,
          tender_id: tender,
          source_document_id: sourceId,
          verification_execution_id: executionId,
          decision: {
            decision: 'defer',
            rationale: 'Recorded',
            decided_at: '2026-01-01T00:00:00Z',
          },
        })),
      },
    );
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(await screen.findByText('Already applied in state version 2.')).toBeInTheDocument();
    expect(await screen.findByText('Superseded by the applied decision.')).toBeInTheDocument();
    expect(
      screen.getByText('Recorded review decision; not superseded by the applied decision.'),
    ).toBeInTheDocument();
  });

  it('U4 clears a pending body only when B3 identifies that decision as applied', async () => {
    const pending = JSON.stringify({ decisions: [{ id: 'pending-decision' }] });
    window.sessionStorage.setItem(
      `tenderdiff:pending-amendment-apply:${tender}:${executionId}`,
      pending,
    );
    standard(resolvedPreview, {
      verification_execution_id: executionId,
      status: 'applied',
      reason_code: null,
      applications: [
        {
          operation_id: 'op',
          decision_id: 'pending-decision',
          verification_execution_id: executionId,
          operation_kind: 'update',
          requirement_id: 'r',
          change_id: 'c',
          resulting_state: { id: 's2', version: 2, as_of_order: 1 },
          superseded_review_decision_ids: [],
        },
      ],
    });
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(await screen.findByText('Already applied in state version 2.')).toBeInTheDocument();
    await waitFor(() =>
      expect(
        window.sessionStorage.getItem(
          `tenderdiff:pending-amendment-apply:${tender}:${executionId}`,
        ),
      ).toBeNull(),
    );
    expect(screen.queryByText(/The application outcome is unknown/)).not.toBeInTheDocument();
  });

  it('keeps pending recovery when B3 reports another decision as applied', async () => {
    const body = JSON.stringify({ decisions: [{ id: 'pending-decision' }] });
    const key = `tenderdiff:pending-amendment-apply:${tender}:${executionId}`;
    window.sessionStorage.setItem(key, body);
    standard(resolvedPreview, {
      verification_execution_id: executionId,
      status: 'applied',
      reason_code: null,
      applications: [
        {
          operation_id: 'op',
          decision_id: 'other-decision',
          verification_execution_id: executionId,
          operation_kind: 'update',
          requirement_id: 'r',
          change_id: 'c',
          resulting_state: { id: 's2', version: 2, as_of_order: 1 },
          superseded_review_decision_ids: [],
        },
      ],
    });
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(await screen.findByText('Already applied in state version 2.')).toBeInTheDocument();
    expect(
      await screen.findByRole('button', { name: 'Resend the identical request' }),
    ).toBeInTheDocument();
    expect(window.sessionStorage.getItem(key)).toBe(body);
    expect(screen.queryByRole('button', { name: 'Preview amendment' })).not.toBeInTheDocument();
  });

  it('U5 preserves a pending body when B3 says not applied and resends it byte-for-byte', async () => {
    const body = JSON.stringify({ exact: 'stored bytes', decisions: [{ id: 'pending' }] });
    window.sessionStorage.setItem(
      `tenderdiff:pending-amendment-apply:${tender}:${executionId}`,
      body,
    );
    const calls = standard();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    const resend = await screen.findByRole('button', { name: 'Resend the identical request' });
    await waitFor(() =>
      expect(
        window.sessionStorage.getItem(
          `tenderdiff:pending-amendment-apply:${tender}:${executionId}`,
        ),
      ).toBe(body),
    );
    await userEvent.setup().click(resend);
    await waitFor(() =>
      expect(
        calls.mock.calls.some(
          ([url, init]) => String(url).endsWith('/amendments/apply') && init?.body === body,
        ),
      ).toBe(true),
    );
  });

  it('U6 retains pending recovery after a resend returns a 4xx error envelope', async () => {
    const body = JSON.stringify({ decisions: [{ id: 'pending' }] });
    const key = `tenderdiff:pending-amendment-apply:${tender}:${executionId}`;
    window.sessionStorage.setItem(key, body);
    apiFetchMock((url) => {
      if (url.endsWith('/amendment-proposal')) return json(proposal);
      if (url.endsWith('/amendment-blockers'))
        return json({
          verification_execution_id: executionId,
          status: 'clear',
          blocking_decision_ids: [],
          blocking_decisions: [],
        });
      if (url.endsWith('/amendment-application'))
        return json({
          verification_execution_id: executionId,
          status: 'not_applied',
          reason_code: null,
          applications: [],
        });
      if (url.includes('/documents?')) return json([doc]);
      if (url.endsWith('/state')) return json(state);
      if (url.endsWith('/amendments/apply'))
        return json({ error: { code: 'expected_state_mismatch', message: 'Rejected' } }, 409);
      throw new Error(`Unexpected ${url}`);
    });
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await userEvent
      .setup()
      .click(await screen.findByRole('button', { name: 'Resend the identical request' }));
    await waitFor(() => expect(window.sessionStorage.getItem(key)).toBe(body));
    expect(await screen.findByText(/The application outcome is unknown/)).toBeInTheDocument();
  });

  it('U7 shows proposal_already_applied as not applied and refetches B3', async () => {
    let applicationReads = 0;
    const calls = apiFetchMock((url) => {
      if (url.endsWith('/amendment-proposal')) return json(proposal);
      if (url.endsWith('/amendment-blockers'))
        return json({
          verification_execution_id: executionId,
          status: 'clear',
          blocking_decision_ids: [],
          blocking_decisions: [],
        });
      if (url.endsWith('/amendment-application')) {
        applicationReads += 1;
        return json({
          verification_execution_id: executionId,
          status: 'not_applied',
          reason_code: null,
          applications: [],
        });
      }
      if (url.includes('/documents?')) return json([doc]);
      if (url.endsWith('/state')) return json(state);
      if (url.endsWith('/amendments/resolve')) return json(resolvedPreview);
      if (url.endsWith('/amendments/apply'))
        return json(
          {
            status: 'conflict',
            reason_code: 'proposal_already_applied',
            operation_ids: [],
            prior_state: { id: state.id, version: 1, as_of_order: 0 },
          },
          409,
        );
      if (url.endsWith('/history')) return json([state]);
      throw new Error(`Unexpected ${url}`);
    });
    const user = userEvent.setup();
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    await user.click(await screen.findByRole('button', { name: 'Find server-matched targets' }));
    await user.click(await screen.findByRole('radio', { name: /Bond requirement-1/ }));
    await user.type(screen.getByLabelText('Rationale'), 'Reviewed');
    await user.click(screen.getByRole('button', { name: 'Preview amendment' }));
    await user.click(await screen.findByRole('button', { name: 'Apply amendment' }));
    await user.click(screen.getByRole('button', { name: 'Confirm apply' }));
    expect(await screen.findByText(/conflict — proposal_already_applied/)).toBeInTheDocument();
    await waitFor(() => expect(applicationReads).toBeGreaterThan(1));
    expect(calls.mock.calls.some(([url]) => String(url).endsWith('/amendments/apply'))).toBe(true);
  });

  it('W1 shows an applied accepted-fact update and rejects an untargeted application', async () => {
    const fact = {
      operation_id: 'op-fact',
      decision_id: 'decision-fact',
      verification_execution_id: executionId,
      operation_kind: 'update',
      requirement_id: null,
      accepted_fact_id: 'fact-1',
      change_id: 'change-fact',
      resulting_state: { id: 'state-2', version: 2, as_of_order: 1 },
      superseded_review_decision_ids: [],
    };
    const body = {
      verification_execution_id: executionId,
      status: 'applied',
      reason_code: null,
      applications: [fact],
    };
    standard(resolvedPreview, body);
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(await screen.findByText('Already applied in state version 2.')).toBeInTheDocument();
    cleanup();
    standard(resolvedPreview, {
      ...body,
      applications: [{ ...fact, accepted_fact_id: null }],
    });
    harness(<DecisionForm tenderId={tender} execution={execution()} />);
    expect(
      await screen.findByText('Application status is unavailable. Preview is unavailable.'),
    ).toBeInTheDocument();
  });
});
