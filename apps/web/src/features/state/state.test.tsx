import { createMemoryHistory, createRouter, RouterProvider } from '@tanstack/react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { routeTree } from '@/routeTree.gen';
import { ReviewSections } from '@/features/review/ReviewSections';
import { reviewKeys } from '@/features/review/api';

const tender = '11111111-1111-4111-8111-111111111111';
const rid = '22222222-2222-4222-8222-222222222222';
const factId = '33333333-3333-4333-8333-333333333333';
const evidenceId = '44444444-4444-4444-8444-444444444444';
const docId = '55555555-5555-4555-8555-555555555555';
const tenderBody = { id: tender, title: 'Bridge', buyer: null, created_at: '2026-01-01T00:00:00Z' };
const req = (id = rid, val = '0.10', evidence_ids = [evidenceId]) => ({
  id,
  tender_id: tender,
  name: 'Bid bond',
  value: { kind: 'decimal', value: val },
  evidence_ids,
});
const fact = (id = factId) => ({
  id,
  tender_id: tender,
  field_name: 'Currency',
  value: { kind: 'text', value: 'EUR 10,000.00' },
  evidence_ids: [evidenceId],
});
const state = (id: string, version: number, requirements = [req()], accepted_facts = [fact()]) => ({
  id,
  tender_id: tender,
  version,
  as_of_order: version - 1,
  requirements,
  accepted_facts,
  applied_change_ids: [],
});
const current = state('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 2);
const prior = state('bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 1, [req(rid, '1.00')]);
const evidence = (id = evidenceId, quote = '  exact quote\n ') => ({
  id,
  tender_id: tender,
  source_document_id: docId,
  quote,
  location: { page: 3, section: null, paragraph: 2, start_offset: 5, end_offset: 15 },
});

function app(
  path = `/tenders/${tender}/current-state`,
  responder: (path: string, init?: RequestInit) => Response | Promise<Response> = defaults,
) {
  const calls: string[] = [];
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const p = String(url);
      calls.push(p);
      return responder(p, init);
    }),
  );
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { calls, client, router };
}
function defaults(path: string) {
  if (path === `/api/tenders/${tender}`) return Response.json(tenderBody);
  if (path.endsWith('/state')) return Response.json(current);
  if (path.endsWith('/history')) return Response.json([prior, current]);
  if (path.includes('/evidence?'))
    return Response.json({ evidence: [evidence()], missing_ids: [] });
  if (path === `/api/documents/${docId}`)
    return Response.json({
      id: docId,
      tender_id: tender,
      kind: 'original',
      amendment_order: null,
      filename: 'source.pdf',
      content_sha256: 'a'.repeat(64),
      published_at: null,
    });
  throw new Error(`Unexpected request ${path}`);
}
afterEach(() => vi.unstubAllGlobals());

describe('current state and revision history', () => {
  it('CS1 distinguishes missing baseline, disabled API, unavailable service, and invalid 2xx', async () => {
    const cases = [
      {
        body: { error: { code: 'baseline_missing', message: 'missing' } },
        status: 404,
        text: 'No baseline yet',
      },
      {
        body: { error: { code: 'http_error', message: 'not found' } },
        status: 404,
        text: 'Current state API unavailable',
      },
      {
        body: { error: { code: 'persistence_unavailable', message: 'offline' } },
        status: 503,
        text: 'Current state unavailable',
      },
      { body: { nonsense: true }, status: 200, text: 'Current state unavailable' },
    ];
    for (const c of cases) {
      app(undefined, (path) =>
        path.endsWith('/state') ? Response.json(c.body, { status: c.status }) : defaults(path),
      );
      expect(await screen.findByText(c.text)).toBeInTheDocument();
      cleanup();
    }
  });
  it('CS2 shows snapshot values verbatim, type, identity, order, and both sections', async () => {
    const body = state(
      current.id,
      7,
      [req(rid, '1234.50')],
      [
        { ...fact(), value: { kind: 'decimal', value: '0.10' } },
        {
          ...fact('66666666-6666-4666-8666-666666666666'),
          field_name: 'Deadline',
          value: { kind: 'date', value: '2027-03-15' },
        },
        {
          ...fact('77777777-7777-4777-8777-777777777777'),
          field_name: 'Mandatory',
          value: { kind: 'boolean' as const, value: false },
        } as never,
        fact('88888888-8888-4888-8888-888888888888'),
      ],
    );
    app(undefined, (path) =>
      path.endsWith('/state')
        ? Response.json(body)
        : path.endsWith('/history')
          ? Response.json([body])
          : defaults(path),
    );
    expect(await screen.findByText('1234.50')).toBeInTheDocument();
    expect(screen.getByText('0.10')).toBeInTheDocument();
    expect(screen.getByText('2027-03-15')).toBeInTheDocument();
    expect(screen.getByText('false')).toBeInTheDocument();
    expect(screen.getByText('EUR 10,000.00')).toBeInTheDocument();
    expect(screen.getAllByText(/As-of order 6/)).toHaveLength(2);
    expect(screen.getByText(rid)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Procurement information' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Requirements' })).toBeInTheDocument();
  });
  it('CS3 marks current by id only and handles missing or invalid history explicitly', async () => {
    const higherVersion = { ...prior, version: 9 };
    app(undefined, (path) =>
      path.endsWith('/history') ? Response.json([current, higherVersion]) : defaults(path),
    );
    await screen.findByText('Current', { selector: 'strong' });
    expect(screen.getAllByText('Current', { selector: 'strong' })).toHaveLength(1);
    expect(screen.getByText('Current', { selector: 'strong' }).closest('li')).toHaveTextContent(
      current.id,
    );
    cleanup();
    app(undefined, (path) => (path.endsWith('/history') ? Response.json([prior]) : defaults(path)));
    expect(await screen.findByText(/could not be matched to a history entry/)).toBeInTheDocument();
    cleanup();
    app(`/tenders/${tender}/current-state?revision=${prior.id}`, (path) =>
      path.endsWith('/history') ? Response.json([prior]) : defaults(path),
    );
    expect(await screen.findByText(/could not be matched to a history entry/)).toBeInTheDocument();
    cleanup();
    app(undefined, (path) =>
      path.endsWith('/history')
        ? Response.json({ error: { code: 'history_invalid', message: 'gap' } }, { status: 503 })
        : defaults(path),
    );
    expect(await screen.findByText(/History unavailable/)).toBeInTheDocument();
  });
  it('CS4 selects a historical snapshot and return link clears revision', async () => {
    const { router } = app(`/tenders/${tender}/current-state?revision=${prior.id}`);
    expect(await screen.findByText(/Historical revision v1/)).toBeInTheDocument();
    expect(screen.getByText('1.00')).toBeInTheDocument();
    expect(screen.queryByText('0.10')).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole('link', { name: 'Return to current state' }));
    await waitFor(() => expect(router.state.location.search).toEqual({}));
    expect(await screen.findByText('0.10')).toBeInTheDocument();
  });
  it('CS4 switches revisions from the history while viewing a historical snapshot', async () => {
    const user = userEvent.setup();
    const middle = state('cccccccc-cccc-4ccc-8ccc-cccccccccccc', 2, [req(rid, '1.50')]);
    const latest = state('dddddddd-dddd-4ddd-8ddd-dddddddddddd', 3, [req(rid, '0.10')]);
    app(`/tenders/${tender}/current-state?revision=${prior.id}`, (path) =>
      path.endsWith('/state')
        ? Response.json(latest)
        : path.endsWith('/history')
          ? Response.json([prior, middle, latest])
          : defaults(path),
    );
    expect(await screen.findByText('1.00')).toBeInTheDocument();
    const priorRow = screen.getByRole('link', { name: 'View revision 1' }).closest('li');
    expect(priorRow).toHaveAttribute('aria-current', 'page');
    expect(priorRow).toHaveTextContent('Viewing');
    await user.click(screen.getByRole('link', { name: 'View revision 2' }));
    expect(await screen.findByRole('status')).toHaveTextContent(/Historical revision v2/);
    expect(screen.getByText('1.50')).toBeInTheDocument();
    expect(screen.queryByText('0.10')).not.toBeInTheDocument();
    expect(screen.queryByText('1.00')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View revision 2' }).closest('li')).toHaveAttribute(
      'aria-current',
      'page',
    );
  });
  it('CS5 rejects unknown and malformed revisions and holds facts while history loads', async () => {
    app(`/tenders/${tender}/current-state?revision=bad`);
    expect(await screen.findByText(/Revision not found in this tender/)).toBeInTheDocument();
    cleanup();
    app(`/tenders/${tender}/current-state?revision=${rid}`);
    expect(await screen.findByText(/Revision not found in this tender/)).toBeInTheDocument();
    cleanup();
    let resolve!: (response: Response) => void;
    app(`/tenders/${tender}/current-state?revision=${prior.id}`, (path) =>
      path.endsWith('/history')
        ? new Promise<Response>((r) => {
            resolve = r;
          })
        : defaults(path),
    );
    expect(screen.queryByText('EUR 10,000.00')).not.toBeInTheDocument();
    await waitFor(() => expect(resolve).toBeTypeOf('function'));
    resolve(Response.json([prior]));
    expect(await screen.findByText('1.00')).toBeInTheDocument();
  });
  it('CS6 requests evidence ids in order, reports missing spans, and chunks over 100', async () => {
    const ids = Array.from({ length: 101 }, (_, i) => `id-${i}`);
    const large = { ...req(), evidence_ids: ids };
    let evidenceRequests = 0;
    app(`/tenders/${tender}/current-state?item=${rid}`, (path) =>
      path.endsWith('/state')
        ? Response.json(state(current.id, 2, [large], []))
        : path.endsWith('/history')
          ? Response.json([state(current.id, 2, [large], [])])
          : path.includes('/evidence?')
            ? Response.json({
                evidence: [],
                missing_ids: ++evidenceRequests === 2 ? ['id-100'] : [],
              })
            : defaults(path),
    );
    expect((await screen.findAllByText(/Evidence not found for this tender/)).length).toBe(1);
    const requests = (fetch as ReturnType<typeof vi.fn>).mock.calls
      .map(([u]) => String(u))
      .filter((x) => x.includes('/evidence?'));
    expect(requests).toHaveLength(2);
    expect(requests[0]).toContain('ids=id-0&ids=id-1');
  });
  it('CS6 requests exact persisted ids in order and displays stored quote whitespace and missing ids', async () => {
    const secondId = '66666666-6666-4666-8666-666666666666';
    const item = req(rid, '0.10', [evidenceId, secondId]);
    const { calls } = app(`/tenders/${tender}/current-state?item=${rid}`, (path) =>
      path.endsWith('/state')
        ? Response.json(state(current.id, 2, [item], []))
        : path.endsWith('/history')
          ? Response.json([state(current.id, 2, [item], [])])
          : path.includes('/evidence?')
            ? Response.json({ evidence: [evidence()], missing_ids: [secondId] })
            : defaults(path),
    );
    expect(
      await screen.findByText(
        (_, element) =>
          element?.tagName === 'BLOCKQUOTE' && element.textContent === '  exact quote\n ',
      ),
    ).toBeInTheDocument();
    expect(await screen.findByText(/Evidence not found for this tender/)).toBeInTheDocument();
    expect(screen.getByText(secondId)).toBeInTheDocument();
    expect(calls).toContain(`/api/tenders/${tender}/evidence?ids=${evidenceId}&ids=${secondId}`);
  });
  it('CS7 uses native PDF page links and labels unknown locations', async () => {
    app(`/tenders/${tender}/current-state?item=${rid}`);
    expect(await screen.findByRole('link', { name: 'Open source PDF, page 3' })).toHaveAttribute(
      'href',
      `/api/documents/${docId}/content#page=3`,
    );
  });
  it('CS7 omits the PDF page fragment when the stored page is unknown', async () => {
    app(`/tenders/${tender}/current-state?item=${rid}`, (path) =>
      path.includes('/evidence?')
        ? Response.json({
            evidence: [{ ...evidence(), location: { ...evidence().location, page: null } }],
            missing_ids: [],
          })
        : defaults(path),
    );
    expect(await screen.findByText(/Page unknown/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open source PDF' })).toHaveAttribute(
      'href',
      `/api/documents/${docId}/content`,
    );
  });
  it('CS7 shows a loaded parsed cell excerpt beside the persisted location', async () => {
    app(`/tenders/${tender}/current-state?item=${rid}`, (path) =>
      path.includes('/evidence/excerpts?')
        ? Response.json({
            items: [
              {
                evidence: evidence(),
                filename: 'source.pdf',
                document_kind: 'original',
                amendment_order: null,
                parse_run_id: 'run',
                excerpt: {
                  status: 'table_cell_match',
                  text: 'parsed quote in a cell',
                  quote_start: 7,
                  quote_end: 12,
                  truncated_before: false,
                  truncated_after: false,
                  table_cell: {
                    table_index: 0,
                    row_index: 0,
                    column_index: 1,
                    basis: 'relocated',
                  },
                },
              },
            ],
            missing_ids: [],
          })
        : defaults(path),
    );
    expect(await screen.findByText(/Table 1, row 1, column 2/)).toBeInTheDocument();
    expect(
      screen.getByText(/located again in the current parse; not the verified location/),
    ).toBeInTheDocument();
    expect(screen.getByText('Stored evidence quote')).toBeInTheDocument();
    expect(
      screen.getByText(
        (_, element) =>
          element?.tagName === 'BLOCKQUOTE' && element.textContent === '  exact quote\n ',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('Parsed source excerpt')).toBeInTheDocument();
    expect(screen.getByText('quote', { selector: 'mark' })).toBeInTheDocument();
  });
  it('CS7 silently keeps the stored quote when the excerpt request fails', async () => {
    app(`/tenders/${tender}/current-state?item=${rid}`, (path) =>
      path.includes('/evidence/excerpts?')
        ? Response.json(
            { error: { code: 'persistence_unavailable', message: 'offline' } },
            { status: 503 },
          )
        : defaults(path),
    );
    expect(
      await screen.findByText(
        (_, element) =>
          element?.tagName === 'BLOCKQUOTE' && element.textContent === '  exact quote\n ',
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
  it('CS8 keeps evidence tied to the displayed revision and never fetches another revision item', async () => {
    const second = state(current.id, 2, [req(rid, '0.10', [evidenceId])], []);
    app(`/tenders/${tender}/current-state?revision=${current.id}&item=${factId}`, (path) =>
      path.endsWith('/state')
        ? Response.json(current)
        : path.endsWith('/history')
          ? Response.json([prior, second])
          : path.includes('/evidence?')
            ? Response.json({ evidence: [], missing_ids: [] })
            : defaults(path),
    );
    expect(
      await screen.findByText('This item is not in the displayed revision.'),
    ).toBeInTheDocument();
    expect(
      (fetch as ReturnType<typeof vi.fn>).mock.calls.some(([u]) =>
        String(u).includes('/evidence?'),
      ),
    ).toBe(false);
  });
  it('CS8 ignores evidence spans with an unrequested id or another tender id', async () => {
    const foreign = {
      ...evidence('foreign-evidence', 'must not render'),
      tender_id: 'other-tender',
    };
    const { client } = app(`/tenders/${tender}/current-state?item=${rid}`, (path) =>
      path.includes('/evidence?')
        ? Response.json({ evidence: [foreign], missing_ids: [] })
        : defaults(path),
    );
    await screen.findByRole('heading', { name: 'Evidence for Bid bond' });
    await waitFor(() =>
      expect(client.getQueryState(['tenders', tender, 'evidence', [evidenceId]])?.status).toBe(
        'success',
      ),
    );
    expect(screen.queryByText('must not render')).not.toBeInTheDocument();
  });
  it('CS8 never shows a late evidence response from the previous revision', async () => {
    const evidenceA = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
    const evidenceB = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';
    const v1 = state(prior.id, 1, [req(rid, '1.00', [evidenceA])], []);
    const v2 = state(current.id, 2, [req(rid, '2.00', [evidenceB])], []);
    let resolveOld!: (response: Response) => void;
    const { router } = app(
      `/tenders/${tender}/current-state?revision=${v1.id}&item=${rid}`,
      (path) => {
        if (path.endsWith('/state')) return Response.json(v2);
        if (path.endsWith('/history')) return Response.json([v1, v2]);
        if (path.includes(`/evidence?ids=${evidenceA}`))
          return new Promise<Response>((resolve) => {
            resolveOld = resolve;
          });
        if (path.includes(`/evidence?ids=${evidenceB}`))
          return Response.json({
            evidence: [evidence(evidenceB, 'revision two quote')],
            missing_ids: [],
          });
        return defaults(path);
      },
    );
    await waitFor(() => expect(resolveOld).toBeTypeOf('function'));
    await router.navigate({ to: '.', search: { revision: v2.id, item: rid } as never });
    expect(await screen.findByText('revision two quote')).toBeInTheDocument();
    resolveOld(
      Response.json({
        evidence: [evidence(evidenceA, 'stale revision one quote')],
        missing_ids: [],
      }),
    );
    await waitFor(() =>
      expect(screen.queryByText('stale revision one quote')).not.toBeInTheDocument(),
    );
    expect(screen.getByText('revision two quote')).toBeInTheDocument();
  });
  it('CS9 gives inspector controls accessible names and restores focus when the sheet closes', async () => {
    const user = userEvent.setup();
    app();
    const trigger = await screen.findByRole('button', { name: 'Inspect evidence for Bid bond' });
    await user.click(trigger);
    expect(
      await screen.findByRole('heading', { name: 'Evidence for Bid bond' }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Close' }));
    await waitFor(() => expect(trigger).toHaveFocus());
  });
  it('CS9 restores focus after closing a deep-linked inspector to its item trigger', async () => {
    const user = userEvent.setup();
    app(`/tenders/${tender}/current-state?item=${rid}`);
    await screen.findByRole('heading', { name: 'Evidence for Bid bond' });
    await user.keyboard('{Escape}');
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Inspect evidence for Bid bond' })).toHaveFocus(),
    );
  });
  it('CS9 focuses the view heading after closing an inspector for an unknown item', async () => {
    const user = userEvent.setup();
    app(`/tenders/${tender}/current-state?item=unknown`);
    await screen.findByText('This item is not in the displayed revision.');
    await user.keyboard('{Escape}');
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Current state' })).toHaveFocus(),
    );
  });
  it('CS10 keeps baseline history invalidation keyed to the shared history key', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(reviewKeys.history(tender), []);
    let stateReads = 0;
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
                id: 'ready',
                tender_id: tender,
                version: 1,
                as_of_order: 0,
                requirements: [],
                accepted_facts: [],
                applied_change_ids: [],
              });
        }
        if (
          path.endsWith('/verification-executions/66666666-6666-4666-8666-666666666666/decisions')
        )
          return Response.json([
            {
              id: 'decision-1',
              decision: {
                decision: 'accept',
                rationale: 'accepted',
                decided_at: '2026-01-01T00:00:00Z',
                reviewer: 'reviewer',
              },
            },
          ]);
        if (path.endsWith('/baseline') && init?.method === 'POST')
          return Response.json(
            { status: 'initialized', result: { state: { id: 'ready', version: 1 } } },
            { status: 201 },
          );
        if (path.endsWith('/conflicts') || path.endsWith('/issues') || path.endsWith('/coverage'))
          return Response.json([]);
        throw new Error(`Unexpected request ${path}`);
      }),
    );
    render(
      <QueryClientProvider client={client}>
        <ReviewSections
          tenderId={tender}
          document={{
            id: docId,
            tender_id: tender,
            kind: 'original',
            amendment_order: null,
            filename: 'source.pdf',
            content_sha256: 'a'.repeat(64),
            published_at: null,
          }}
          run={{
            id: '55555555-5555-4555-8555-555555555555',
            source_document_id: docId,
            source_sha256: 'a'.repeat(64),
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
            artifact_sha256: 'b'.repeat(64),
            artifact_size_bytes: 1,
            failure_code: null,
            failure_stage: null,
            failure_validation_errors: null,
          }}
          executions={[
            {
              id: '66666666-6666-4666-8666-666666666666',
              tender_id: tender,
              verification: {
                policy_version: 'v',
                inputs: {
                  extraction_run_id: '55555555-5555-4555-8555-555555555555',
                  extraction_artifact_sha256: 'b'.repeat(64),
                  document_kind: 'original',
                  candidate: { collection: 'requirements', candidate_index: 0, evidence_index: 0 },
                  source_document_id: docId,
                  source_sha256: 'a'.repeat(64),
                  parse_artifact: null,
                },
                resolution: { status: 'resolved', diagnostic: null },
                source_match: { status: 'unique', diagnostic: null, locations: [] },
                semantic: { status: 'supported', rule_id: 'r', diagnostic: null },
              },
              policy: {
                status: 'eligible_for_human_decision',
                reason: 'eligible',
                verification_policy_version: 'v',
              },
            } as never,
          ]}
        />
      </QueryClientProvider>,
    );
    const user = userEvent.setup();
    await user.click(await screen.findByLabelText('Select decision-1'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(await screen.findByRole('button', { name: 'Confirm baseline' }));
    expect(
      await screen.findByText('Baseline established. Current state version 1.'),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(client.getQueryState(reviewKeys.history(tender))?.isInvalidated).toBe(true),
    );
  });
});
