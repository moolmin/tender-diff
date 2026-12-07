import { createMemoryHistory, createRouter, RouterProvider } from '@tanstack/react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { routeTree } from '@/routeTree.gen';

const tenderId = '11111111-1111-4111-8111-111111111111';
const docId = '22222222-2222-4222-8222-222222222222';
const runId = '33333333-3333-4333-8333-333333333333';
const parseId = '44444444-4444-4444-8444-444444444444';
const executionId = '55555555-5555-4555-8555-555555555555';
const sha = 'a'.repeat(64);
const document = {
  id: docId,
  tender_id: tenderId,
  kind: 'original',
  amendment_order: null,
  filename: 'source.pdf',
  content_sha256: sha,
  published_at: null,
};
const run = {
  id: runId,
  source_document_id: docId,
  source_sha256: sha,
  document_kind: 'original',
  strategy: 'native_pdf',
  outcome: 'success',
  started_at: '2026-01-01T00:00:00Z',
  finished_at: '2026-01-01T00:00:01Z',
  artifact_available: true,
  artifact_sha256: sha,
};
const parseRun = {
  id: parseId,
  source_document_id: docId,
  source_sha256: sha,
  outcome: 'success',
  parser: 'test',
  configuration_fingerprint: sha,
  artifact_sha256: sha,
  artifact_size_bytes: 1,
  started_at: '2026-01-01T00:00:00Z',
  finished_at: '2026-01-01T00:00:01Z',
  failure_code: null,
};
const artifact = {
  schema_version: '1',
  output: {
    document_kind: 'original',
    metadata: [],
    requirements: [
      {
        category: 'mandatory_requirement',
        name: 'Bid amount',
        status: 'extracted',
        extracted_value: '1,250,000.00',
        issue: null,
        evidence: [{ page_number: 1, quote: 'Bid amount: 1,250,000.00' }],
      },
    ],
  },
  normalization: {},
};
const loc = {
  source_document_id: docId,
  parse_run_id: parseId,
  parse_artifact_sha256: sha,
  location: { page: 1, section: null, paragraph: null, start_offset: 1, end_offset: 6 },
  geometry_mapping: 'unavailable',
  bounding_boxes: [],
};
function execution(overrides: Record<string, unknown> = {}) {
  return {
    id: executionId,
    tender_id: tenderId,
    verification: {
      policy_version: 'source-match-and-bounded-semantics-v2',
      implementation_version: 'trusted-local-verification-v2',
      inputs: {
        extraction_run_id: runId,
        extraction_artifact_sha256: sha,
        document_kind: 'original',
        candidate: { collection: 'requirements', candidate_index: 0, evidence_index: 0 },
        source_document_id: docId,
        source_sha256: sha,
        parse_artifact: { run_id: parseId, artifact_sha256: sha },
      },
      resolution: { status: 'resolved', diagnostic: null },
      source_match: { status: 'unique', diagnostic: null, locations: [loc] },
      semantic: { status: 'unsupported', rule_id: null, diagnostic: 'Unsupported diagnostic' },
    },
    policy: {
      status: 'review_required',
      reason: 'policy reason',
      verification_policy_version: 'policy-v1',
    },
    ...overrides,
  };
}

function setup(
  path = `/tenders/${tenderId}/review`,
  options: {
    executions?: unknown[];
    executionsByRun?: Record<string, unknown[]>;
    runs?: unknown[];
    historyPage?: (offset: number) => unknown[];
    artifactResponse?: Response;
    artifact?: unknown;
    decisionsResponse?: Response;
    baselineResponse?: (body: unknown) => Response | Promise<Response>;
    executionResponse?: Response;
    post?: (body: unknown) => Response | Promise<Response>;
  } = {},
) {
  const calls: { path: string; init?: RequestInit }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    calls.push({ path, init });
    if (path === `/api/tenders/${tenderId}`)
      return Response.json({
        id: tenderId,
        title: 'Tender',
        buyer: null,
        created_at: '2026-01-01T00:00:00Z',
      });
    if (path.includes('/documents?')) return Response.json([document]);
    if (path.includes('/extraction-runs?limit=100&offset=0'))
      return Response.json(options.runs ?? [run]);
    if (path.includes('/parse-runs?limit=100&offset=0')) return Response.json([parseRun]);
    if (/\/extraction-runs\/[^/]+\/artifact$/.test(path))
      if (options.artifactResponse) return options.artifactResponse;
    if (/\/extraction-runs\/[^/]+\/artifact$/.test(path))
      return Response.json(options.artifact ?? artifact);
    if (path.endsWith('/verification-executions') && init?.method === 'POST')
      return (
        options.post?.(JSON.parse(String(init.body))) ?? Response.json(execution(), { status: 201 })
      );
    if (path.includes('/verification-executions?')) {
      const url = new URL(path, 'http://localhost');
      const offset = Number(url.searchParams.get('offset') ?? 0);
      const runFilter = url.searchParams.get('extraction_run_id') ?? runId;
      return Response.json(
        options.historyPage?.(offset) ??
          options.executionsByRun?.[runFilter] ??
          options.executions ??
          [],
      );
    }
    if (path.match(/\/verification-executions\/[^/?]+$/) && !path.includes('?'))
      if (options.executionResponse) return options.executionResponse;
    if (path.match(/\/verification-executions\/[^/?]+$/) && !path.includes('?'))
      return Response.json(
        options.executions?.find(
          (item) => (item as { id: string }).id === path.split('/').at(-1),
        ) ??
          options.executions?.[0] ??
          execution(),
      );
    if (path.endsWith('/state'))
      return Response.json(
        { error: { code: 'baseline_missing', message: 'Tender has no initialized baseline' } },
        { status: 404 },
      );
    if (path.endsWith('/baseline') && init?.method === 'POST')
      return (
        options.baselineResponse?.(JSON.parse(String(init.body))) ??
        Response.json({ status: 'initialized' }, { status: 201 })
      );
    if (path.endsWith('/conflicts') || path.endsWith('/issues') || path.endsWith('/coverage'))
      return Response.json([]);
    if (path.endsWith('/decisions')) return options.decisionsResponse ?? Response.json([]);
    return Response.json({ error: { code: 'http_error', message: 'Rejected' } }, { status: 404 });
  });
  vi.stubGlobal('fetch', fetchMock);
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { calls, fetchMock, router };
}

async function choose(label: string, option: RegExp) {
  const user = userEvent.setup();
  const trigger = await screen.findByRole('combobox', { name: label });
  await waitFor(() => expect(trigger).not.toBeDisabled());
  await user.click(trigger);
  await user.click(await screen.findByRole('option', { name: option }));
}

async function chooseFlow(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByRole('heading', { name: 'Tender' });
  await choose('Source document', /source\.pdf/);
  await choose('Extraction run', new RegExp(runId));
  await choose('Parse run', new RegExp(parseId));
  await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
  await screen.findByText(
    'Model-suggested clue (not observed source text): Bid amount: 1,250,000.00',
  );
}

afterEach(() => vi.unstubAllGlobals());

describe('Review verification (V1–V18)', () => {
  it('V1/V5 keeps source, semantic, and policy dimensions separate and says eligible is not accepted', async () => {
    const user = userEvent.setup();
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}`, {
      executions: [
        execution({
          policy: {
            status: 'eligible_for_human_decision',
            reason: 'eligible reason',
            verification_policy_version: 'policy-v1',
          },
        }),
      ],
    });
    expect((await screen.findAllByText('Found one source match')).length).toBeGreaterThan(0);
    expect((await screen.findAllByText('Outside bounded rule scope')).length).toBeGreaterThan(0);
    expect(
      (await screen.findAllByText('Eligible for human decision — not accepted')).length,
    ).toBeGreaterThan(0);
    expect(
      screen.getByText(/does not accept the candidate or change tender state/),
    ).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'accept' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Establish baseline' })).toBeDisabled();
    void user;
  });

  it('V4 restores a deep-linked execution from G4 history without posting', async () => {
    const { calls } = setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}`,
      { executions: [execution()] },
    );
    expect(
      await screen.findByRole('heading', { name: 'Verification outcome' }),
    ).toBeInTheDocument();
    expect(calls.some((call) => call.init?.method === 'POST')).toBe(false);
    await waitFor(() =>
      expect(
        calls.some((call) =>
          call.path.includes('/verification-executions?extraction_run_id=' + runId),
        ),
      ).toBe(true),
    );
  });

  it('V1 labels textual eligibility as requiring human judgment', async () => {
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}`, {
      executions: [
        execution({
          verification: {
            ...execution().verification,
            source_match: {
              ...execution().verification.source_match,
              method: 'whitespace_normalized',
            },
          },
          policy: {
            status: 'eligible_for_human_decision',
            reason: 'source_matched_text_requires_human_judgment',
            verification_policy_version: 'human-review-readiness-v2',
          },
        }),
      ],
    });
    expect(
      await screen.findAllByText('Source text found — correctness needs your judgment'),
    ).toHaveLength(1);
    expect(screen.getByText('Unsupported diagnostic')).toBeInTheDocument();
    expect(screen.getByText('Matched after whitespace normalization')).toBeInTheDocument();
  });

  it('V2 labels a candidate with no executions as not verified', async () => {
    const user = userEvent.setup();
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}`, {
      executions: [],
    });
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
    expect(await screen.findByText('Not verified')).toBeInTheDocument();
    expect(screen.queryByText('Verified')).not.toBeInTheDocument();
  });

  it.each([
    {
      label: 'exact matches',
      method: 'exact',
      message: 'The clue text was found exactly once on page 1 at code-point offsets 1–6.',
    },
    {
      label: 'whitespace-normalized matches',
      method: 'whitespace_normalized',
      message:
        'The clue text was found once on page 1 after whitespace normalization (line breaks and repeated spaces only) at code-point offsets 1–6.',
    },
    {
      label: 'legacy matches without a method',
      method: undefined,
      message:
        'The clue text was found exactly (exact-v1) once on page 1 at code-point offsets 1–6.',
    },
  ])('F1 presents the source-match wording for $label', async ({ method, message }) => {
    const user = userEvent.setup();
    const verified = execution({
      verification: {
        ...execution().verification,
        source_match: {
          ...execution().verification.source_match,
          ...(method ? { method } : {}),
        },
      },
    });
    setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}&execution=${executionId}`,
      { executions: [verified] },
    );
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
    await user.click(
      within(
        screen
          .getAllByText(executionId)
          .find((node) => node.closest('tr'))!
          .closest('tr')!,
      ).getByRole('button', { name: 'Inspect evidence' }),
    );
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(
      (await screen.findAllByText(/Model-suggested clue \(not observed source text\)/))[0],
    ).toBeInTheDocument();
    void user;
  });

  it('F2 inspects not_matched executions without a location and links to the page-less PDF', async () => {
    setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}&inspect=true`,
      {
        executions: [
          execution({
            verification: {
              ...execution().verification,
              source_match: { status: 'not_matched', diagnostic: null, locations: [] },
            },
          }),
        ],
      },
    );
    expect(
      (await screen.findAllByText('Location unknown — no verified page or offsets')).length,
    ).toBeGreaterThan(0);
    expect(
      (await screen.findAllByRole('link', { name: 'Open source PDF (opens in a new tab)' }))[0],
    ).toHaveAttribute('href', `/api/documents/${docId}/content`);
  });

  it('F3 shows history without loading an artifact or selecting a parse run', async () => {
    const { calls } = setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}`,
      { executions: [execution()] },
    );
    expect(
      await screen.findByRole('heading', { name: 'Verification history' }),
    ).toBeInTheDocument();
    expect(
      (await screen.findAllByRole('button', { name: 'Inspect evidence' })).length,
    ).toBeGreaterThan(0);
    expect(calls.some((call) => call.path.includes('/artifact'))).toBe(false);
    expect(calls.some((call) => call.init?.method === 'POST')).toBe(false);
  });

  it('F4 hides the clue for an artifact digest mismatch', async () => {
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}`, {
      executions: [
        execution({
          verification: {
            ...execution().verification,
            inputs: {
              ...execution().verification.inputs,
              extraction_artifact_sha256: 'b'.repeat(64),
            },
          },
        }),
      ],
    });
    expect(await screen.findByText(/Model clue not shown for this execution/)).toBeInTheDocument();
  });

  it('F3 keeps executions from a different parse run in history', async () => {
    const other = '99999999-9999-4999-8999-999999999999';
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}`, {
      executions: [
        execution({
          verification: {
            ...execution().verification,
            inputs: {
              ...execution().verification.inputs,
              parse_artifact: { run_id: other, artifact_sha256: sha },
            },
          },
        }),
      ],
    });
    expect(await screen.findByText(other)).toBeInTheDocument();
  });

  it('V15 posts complete per-collection inputs including explicit parse identity', async () => {
    const user = userEvent.setup();
    const { calls } = setup();
    await chooseFlow(user);
    await user.click(screen.getByRole('button', { name: 'Verify this clue' }));
    await waitFor(() => expect(calls.some((call) => call.init?.method === 'POST')).toBe(true));
    const post = calls.find((call) => call.init?.method === 'POST')!;
    expect(JSON.parse(String(post.init?.body)).inputs).toEqual({
      extraction_run_id: runId,
      extraction_artifact_sha256: sha,
      document_kind: 'original',
      candidate: { collection: 'requirements', candidate_index: 0, evidence_index: 0 },
      source_document_id: docId,
      source_sha256: sha,
      parse_artifact: { run_id: parseId, artifact_sha256: sha },
    });
  });

  it('R5 posts distinct candidate identities for metadata and requirements', async () => {
    const user = userEvent.setup();
    const metadataCandidate = {
      category: 'tender_metadata',
      name: 'Closing date',
      status: 'extracted',
      extracted_value: '2026-02-01',
      issue: null,
      evidence: [{ page_number: 1, quote: 'Closing date: 2026-02-01' }],
    };
    const { calls } = setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}`,
      {
        artifact: {
          ...artifact,
          output: { ...artifact.output, metadata: [metadataCandidate] },
        },
      },
    );
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));

    for (const collection of ['metadata', 'requirements']) {
      const section = screen.getByRole('heading', { name: collection }).closest('section')!;
      await user.click(within(section).getByRole('button', { name: 'Verify this clue' }));
      await waitFor(() =>
        expect(calls.filter((call) => call.init?.method === 'POST')).toHaveLength(
          collection === 'metadata' ? 1 : 2,
        ),
      );
      if (collection === 'metadata') await user.keyboard('{Escape}');
    }
    const inputs = calls
      .filter((call) => call.init?.method === 'POST')
      .map((call) => JSON.parse(String(call.init?.body)).inputs.candidate);
    expect(inputs).toEqual([
      { collection: 'metadata', candidate_index: 0, evidence_index: 0 },
      { collection: 'requirements', candidate_index: 0, evidence_index: 0 },
    ]);
  });

  it('verifies every unverified clue in sequence without opening the inspector', async () => {
    const user = userEvent.setup();
    const metadataCandidate = {
      category: 'tender_metadata',
      name: 'Closing date',
      status: 'extracted',
      extracted_value: '2026-02-01',
      issue: null,
      evidence: [{ page_number: 1, quote: 'Closing date: 2026-02-01' }],
    };
    const { calls } = setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}`,
      { artifact: { ...artifact, output: { ...artifact.output, metadata: [metadataCandidate] } } },
    );
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
    await user.click(
      screen.getByRole('button', { name: 'Verify 2 clues (unverified or earlier policy)' }),
    );
    expect(await screen.findByText(/2 verifications recorded/)).toBeInTheDocument();
    expect(
      calls
        .filter((call) => call.init?.method === 'POST')
        .map((call) => JSON.parse(String(call.init?.body)).inputs.candidate.collection),
    ).toEqual(['metadata', 'requirements']);
    expect(screen.queryByRole('heading', { name: 'Evidence inspector' })).not.toBeInTheDocument();
  });

  it('R3 excludes executions with a mismatched extraction artifact digest', async () => {
    const mismatchId = '88888888-8888-4888-8888-888888888888';
    const mismatch = execution({
      id: mismatchId,
      verification: {
        ...execution().verification,
        inputs: {
          ...execution().verification.inputs,
          extraction_artifact_sha256: 'b'.repeat(64),
        },
      },
    });
    const user = userEvent.setup();
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}`, {
      executions: [mismatch],
    });
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
    const row = (await screen.findByText(mismatchId)).closest('tr')!;
    expect(within(row).queryByText('Bid amount')).not.toBeInTheDocument();
    expect(within(row).getByText('Model clue not shown for this execution.')).toBeInTheDocument();
    expect(
      within(screen.getByRole('heading', { name: 'requirements' }).closest('section')!).getByText(
        'Not verified',
      ),
    ).toBeInTheDocument();
    await user.click(within(row).getByRole('button', { name: 'Inspect evidence' }));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText('Model clue is not shown for this execution.'),
    ).toBeInTheDocument();
    expect(within(dialog).queryByText('Bid amount: 1,250,000.00')).not.toBeInTheDocument();
  });

  it('R3 shows candidate clues for a matching extraction artifact digest', async () => {
    const matching = execution();
    const user = userEvent.setup();
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}`, {
      executions: [matching],
    });
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
    const row = (await screen.findAllByText(executionId))
      .find((item) => item.closest('tr'))!
      .closest('tr')!;
    expect(within(row).getByText('Bid amount')).toBeInTheDocument();
    await user.click(within(row).getByRole('button', { name: 'Inspect evidence' }));
    expect(
      await within(await screen.findByRole('dialog')).findByText('Bid amount: 1,250,000.00'),
    ).toBeInTheDocument();
  });

  it('R2 does not attach an execution from another run to the selected run candidate', async () => {
    const runA = { ...run, id: '66666666-6666-4666-8666-666666666666' };
    const runB = { ...run, id: '77777777-7777-4777-8777-777777777777' };
    const misassociated = execution({
      id: '88888888-8888-4888-8888-888888888888',
      verification: {
        ...execution().verification,
        inputs: { ...execution().verification.inputs, extraction_run_id: runA.id },
      },
    });
    const user = userEvent.setup();
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runB.id}&parse=${parseId}`, {
      runs: [runA, runB],
      executions: [misassociated],
      executionsByRun: { [runB.id]: [misassociated] },
    });
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
    const candidateSection = screen
      .getByRole('heading', { name: 'requirements' })
      .closest('section')!;
    expect(within(candidateSection).getByText('Not verified')).toBeInTheDocument();
    const row = (await screen.findByText(misassociated.id)).closest('tr')!;
    expect(within(row).queryByText('Bid amount')).not.toBeInTheDocument();
    await user.click(within(row).getByRole('button', { name: 'Inspect evidence' }));
    expect(
      await screen.findByText('This execution is not part of the selected extraction run.'),
    ).toBeInTheDocument();
  });

  it('V17 renders unknown enum values as unrecognized, never success', async () => {
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}`, {
      executions: [
        execution({
          verification: {
            ...execution().verification,
            source_match: { status: 'future_match', diagnostic: null, locations: [] },
          },
        }),
      ],
    });
    expect((await screen.findAllByText('Unrecognized: future_match')).length).toBeGreaterThan(0);
  });

  it('V17 safely drops malformed and unknown URL selection values', async () => {
    const { calls } = setup(
      `/tenders/${tenderId}/review?document=bad&run=unknown&parse=bad&execution=bad&location=-1&inspect=true`,
    );
    expect(await screen.findByLabelText('Source document')).toHaveTextContent('Choose a document');
    expect(screen.queryByRole('heading', { name: 'Verification outcome' })).not.toBeInTheDocument();
    expect(calls.some((call) => call.init?.method === 'POST')).toBe(false);
  });

  it('V2 shows every ambiguous location without presenting it as a supported match', async () => {
    const second = { ...loc, location: { ...loc.location, start_offset: 8, end_offset: 12 } };
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}`, {
      executions: [
        execution({
          verification: {
            ...execution().verification,
            source_match: {
              status: 'ambiguous',
              diagnostic: 'Two exact matches',
              locations: [loc, second],
            },
          },
        }),
      ],
    });
    expect((await screen.findAllByText('Ambiguous source matches')).length).toBeGreaterThan(0);
    expect(screen.getByText(/Location 1:/)).toBeInTheDocument();
    expect(screen.getByText(/Location 2:/)).toBeInTheDocument();
    expect(screen.queryByText('Found one source match')).not.toBeInTheDocument();
  });

  it('V3 leaves unsupported-source location unknown and omits the PDF page link', async () => {
    setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}&inspect=true`,
      {
        executions: [
          execution({
            verification: {
              ...execution().verification,
              resolution: { status: 'unsupported_source', diagnostic: 'No source artifact' },
              source_match: { status: 'unassessed', diagnostic: null, locations: [] },
            },
          }),
        ],
      },
    );
    expect(
      (await screen.findAllByText('Location unknown — no verified page or offsets')).length,
    ).toBeGreaterThan(0);
    expect(
      (await screen.findAllByRole('link', { name: 'Open source PDF (opens in a new tab)' }))[0],
    ).toHaveAttribute('href', `/api/documents/${docId}/content`);
  });

  it('V7 filters execution history to the selected extraction run', async () => {
    const runB = { ...run, id: '66666666-6666-4666-8666-666666666666' };
    const executionB = {
      ...execution(),
      id: '77777777-7777-4777-8777-777777777777',
      verification: {
        ...execution().verification,
        inputs: { ...execution().verification.inputs, extraction_run_id: runB.id },
      },
    };
    const { calls } = setup(`/tenders/${tenderId}/review?document=${docId}`, {
      runs: [run, runB],
      executionsByRun: { [runId]: [execution()], [runB.id]: [executionB] },
    });
    await choose('Source document', /source\.pdf/);
    await choose('Extraction run', new RegExp(runId));
    await waitFor(() =>
      expect(calls.some((call) => call.path.includes(`extraction_run_id=${runId}`))).toBe(true),
    );
    await choose('Extraction run', new RegExp(runB.id));
    await waitFor(() => expect(screen.getByLabelText('Extraction run')).toHaveTextContent(runB.id));
  });

  it('V18 fetches the next page after a full G4 page', async () => {
    const pageIds = Array.from({ length: 101 }, (_, index) => ({
      ...execution(),
      id: `${String(index + 1).padStart(8, '0')}-aaaa-4aaa-8aaa-aaaaaaaaaaaa`,
    }));
    const { calls } = setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}`,
      {
        historyPage: (offset) => pageIds.slice(offset, offset + 100),
      },
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
    await screen.findByText(/Ordered by execution ID/);
    expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(101);
    expect(screen.getAllByText(pageIds[99].id).some((node) => node.closest('td'))).toBe(true);
    expect(screen.getByText('More executions may exist.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Load more' })).toBeInTheDocument();
    await user.click(await screen.findByRole('button', { name: 'Load more' }));
    await waitFor(() =>
      expect(calls.some((call) => call.path.endsWith('&limit=100&offset=100'))).toBe(true),
    );
    expect((await screen.findAllByText(pageIds[100].id)).some((node) => node.closest('td'))).toBe(
      true,
    );
    expect(screen.queryByText('More executions may exist.')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('G1 renders and inspects executions with nullable parse and evidence references', async () => {
    const invalid = execution({
      id: executionId,
      verification: {
        ...execution().verification,
        inputs: {
          ...execution().verification.inputs,
          candidate: { collection: 'requirements', candidate_index: 0, evidence_index: null },
          parse_artifact: null,
        },
        source_match: { status: 'not_matched', diagnostic: null, locations: [] },
      },
    });
    const user = userEvent.setup();
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${invalid.id}`, {
      executions: [invalid],
    });
    const inspect = await screen.findByRole('button', { name: 'Inspect evidence' });
    const row = inspect.closest('tr')!;
    expect(within(row).getByText(/evidence\[no evidence index\]/)).toBeInTheDocument();
    expect(within(row).getByText('No parse run')).toBeInTheDocument();
    await user.click(within(row).getByRole('button', { name: 'Inspect evidence' }));
    expect((await screen.findAllByText('No parse run')).length).toBeGreaterThan(1);
  });

  it('G2 history inspection lists verified locations without calling them unknown', async () => {
    const user = userEvent.setup();
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}`, {
      executions: [execution()],
    });
    const row = (await screen.findByText(executionId)).closest('tr')!;
    await user.click(within(row).getByRole('button', { name: 'Inspect evidence' }));
    expect(
      await screen.findByText(/Matched location 1: page 1, offsets \[1, 6\)/),
    ).toBeInTheDocument();
    expect(
      screen.queryByText('Location unknown — no verified page or offsets'),
    ).not.toBeInTheDocument();
  });

  it('G3 distinguishes decision load errors from an empty decision list and retries', async () => {
    const user = userEvent.setup();
    setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}&inspect=true`,
      {
        executions: [execution()],
        decisionsResponse: Response.json(
          { error: { code: 'http_error', message: 'Rejected' } },
          { status: 500 },
        ),
      },
    );
    expect(await screen.findByRole('alert')).toHaveTextContent('Retry decisions');
    expect(screen.queryByText('No review decisions recorded')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Retry decisions' }));
  });

  it('G4 loads decisions for the selected execution after closing the inspector', async () => {
    const user = userEvent.setup();
    setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}&inspect=true`,
      {
        executions: [execution()],
      },
    );
    await screen.findByRole('heading', { name: 'Evidence inspector' });
    await user.keyboard('{Escape}');
    expect(await screen.findByText('No review decisions recorded')).toBeInTheDocument();
  });

  it('G3 shows amendment decision history once in the Review workspace', async () => {
    const amendmentExecution = execution({
      verification: {
        ...execution().verification,
        inputs: {
          ...execution().verification.inputs,
          document_kind: 'amendment',
          candidate: { collection: 'proposals', candidate_index: 0, evidence_index: null },
        },
      },
    });
    setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}&inspect=true`,
      {
        executions: [amendmentExecution],
        decisionsResponse: Response.json([
          {
            id: 'amendment-decision',
            decision: {
              decision: 'defer',
              rationale: 'Wait for clarification',
              decided_at: '2026-01-01T00:00:00Z',
              reviewer: 'reviewer',
            },
          },
        ]),
      },
    );
    await screen.findByRole('heading', { name: 'Evidence inspector' });
    expect(screen.getAllByRole('heading', { name: 'Recorded review decisions' })).toHaveLength(1);
  });

  it('G6 labels executions outside the selected run', async () => {
    const otherRunId = '99999999-9999-4999-8999-999999999999';
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}`, {
      executions: [
        execution({
          verification: {
            ...execution().verification,
            inputs: { ...execution().verification.inputs, extraction_run_id: otherRunId },
          },
        }),
      ],
    });
    expect(
      await screen.findByText('This execution is not part of the selected extraction run.'),
    ).toBeInTheDocument();
  });

  it('H1 loads a deep-linked execution in the inspector without a selected run', async () => {
    const { calls } = setup(`/tenders/${tenderId}/review?execution=${executionId}&inspect=true`, {
      executions: [execution()],
    });
    const dialog = await screen.findByRole('dialog');
    expect(
      await within(dialog).findByText('Extraction run: ' + runId + ' · artifact ' + sha),
    ).toBeInTheDocument();
    expect(
      calls.some((call) => call.path.endsWith(`/verification-executions/${executionId}`)),
    ).toBe(true);
  });

  it('H1 shows a scoped not-found state for a missing deep-linked execution', async () => {
    setup(`/tenders/${tenderId}/review?execution=${executionId}&inspect=true`, {
      executionResponse: Response.json(
        { error: { code: 'verification_not_found', message: 'Missing' } },
        { status: 404 },
      ),
    });
    expect(
      await within(await screen.findByRole('dialog')).findByText(
        'This execution was not found in this tender.',
      ),
    ).toBeInTheDocument();
  });

  it('V8 switches between same-clue execution outcomes without keeping stale details', async () => {
    const secondId = '88888888-8888-4888-8888-888888888888';
    const second = execution({
      id: secondId,
      verification: {
        ...execution().verification,
        semantic: {
          status: 'insufficient_context',
          rule_id: null,
          diagnostic: 'Context is incomplete',
        },
      },
    });
    const user = userEvent.setup();
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}`, {
      executions: [execution(), second],
    });
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
    await user.click(
      within(
        screen
          .getAllByText(executionId)
          .find((node) => node.closest('tr'))!
          .closest('tr')!,
      ).getByRole('button', {
        name: 'Inspect evidence',
      }),
    );
    expect((await screen.findAllByText('Outside bounded rule scope')).length).toBeGreaterThan(0);
    await user.keyboard('{Escape}');
    await user.click(
      within(
        screen
          .getAllByText(secondId)
          .find((node) => node.closest('tr'))!
          .closest('tr')!,
      ).getByRole('button', {
        name: 'Inspect evidence',
      }),
    );
    expect((await screen.findAllByText('Insufficient context')).length).toBeGreaterThan(0);
    expect(screen.getByText('Context is incomplete')).toBeInTheDocument();
  });

  it('V9 shows the selected execution status in the inspector for a shared location', async () => {
    const secondId = '88888888-8888-4888-8888-888888888888';
    const second = execution({
      id: secondId,
      verification: {
        ...execution().verification,
        semantic: { status: 'supported', rule_id: 'rule-exact-7', diagnostic: null },
      },
    });
    const user = userEvent.setup();
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}`, {
      executions: [execution(), second],
    });
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
    await user.click(
      within(
        screen
          .getAllByText(secondId)
          .find((node) => node.closest('tr'))!
          .closest('tr')!,
      ).getByRole('button', {
        name: 'Inspect evidence',
      }),
    );
    expect((await screen.findAllByText('Supported by the bounded rule')).length).toBeGreaterThan(1);
    expect(screen.getByText('Rule ID: rule-exact-7')).toBeInTheDocument();
  });

  it('V10/V16 prevents duplicate verification and makes no tender-state requests', async () => {
    let finish!: (response: Response) => void;
    const user = userEvent.setup();
    const { calls } = setup(undefined, {
      post: () =>
        new Promise<Response>((resolve) => {
          finish = resolve;
        }),
    });
    await chooseFlow(user);
    const button = screen.getByRole('button', { name: 'Verify this clue' });
    await user.dblClick(button);
    expect(button).toBeDisabled();
    expect(calls.filter((call) => call.init?.method === 'POST')).toHaveLength(1);
    finish(Response.json(execution(), { status: 201 }));
    expect(
      await screen.findByText(/Verification recorded.*does not change tender state/),
    ).toBeInTheDocument();
    expect(
      calls.some(
        ({ path, init }) =>
          (/\/(?:state|baseline|amendments)(?:\/|\?|$)/.test(path) && init?.method !== undefined) ||
          (/\/decisions(?:\/|\?|$)/.test(path) && init?.method === 'POST'),
      ),
    ).toBe(false);
  });

  it('V11 shows capacity exhaustion and permits a manual retry', async () => {
    let posts = 0;
    const user = userEvent.setup();
    setup(undefined, {
      post: () => {
        posts += 1;
        return posts === 1
          ? Response.json(
              { error: { code: 'processing_capacity_exhausted', message: 'Busy' } },
              { status: 503 },
            )
          : Response.json(execution(), { status: 201 });
      },
    });
    await chooseFlow(user);
    await user.click(screen.getByRole('button', { name: 'Verify this clue' }));
    expect(await screen.findByRole('status')).toHaveTextContent(/server is busy/);
    expect(posts).toBe(1);
    await user.click(screen.getByRole('button', { name: 'Retry verification' }));
    await waitFor(() => expect(posts).toBe(2));
  });

  it('V12 reports unknown outcome and waits for history refetch before re-enabling', async () => {
    let historyCalls = 0;
    const user = userEvent.setup();
    const { calls } = setup(undefined, {
      post: () => Promise.reject(new Error('offline')) as unknown as Response,
    });
    const original = globalThis.fetch;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.includes('/verification-executions?')) historyCalls += 1;
        return original(input, init);
      }),
    );
    await chooseFlow(user);
    await user.click(screen.getByRole('button', { name: 'Verify this clue' }));
    expect(await screen.findByText(/outcome is unknown/)).toBeInTheDocument();
    await waitFor(() => expect(historyCalls).toBeGreaterThan(1));
    expect(screen.getByRole('button', { name: 'Verify this clue' })).toBeEnabled();
    expect(calls.some((call) => call.init?.method === 'POST')).toBe(true);
  });

  it('A4 treats an unreadable verification response as unknown and refreshes execution history', async () => {
    const user = userEvent.setup();
    let historyReads = 0;
    const { calls } = setup(undefined, {
      post: () => new Response('{', { status: 201 }),
    });
    const original = globalThis.fetch;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input).includes('/verification-executions?')) historyReads++;
        return original(input, init);
      }),
    );
    await chooseFlow(user);
    await user.click(screen.getByRole('button', { name: 'Verify this clue' }));
    expect(await screen.findByText(/outcome is unknown/)).toBeInTheDocument();
    await waitFor(() => expect(historyReads).toBeGreaterThan(1));
    expect(calls.filter((call) => call.init?.method === 'POST')).toHaveLength(1);
  });

  it('V13 closes the inspector with Escape and returns focus to its trigger', async () => {
    const user = userEvent.setup();
    setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}&execution=${executionId}`,
      { executions: [execution()] },
    );
    const trigger = (await screen.findAllByRole('button', { name: 'Inspect evidence' }))[0];
    await user.click(trigger);
    expect(await screen.findByRole('heading', { name: 'Evidence inspector' })).toBeInTheDocument();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it('keeps the scroll position when opening and closing the inspector', async () => {
    const user = userEvent.setup();
    setup(
      `/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}&execution=${executionId}`,
      { executions: [execution()] },
    );
    const trigger = (await screen.findAllByRole('button', { name: 'Inspect evidence' }))[0];
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {});
    await user.click(trigger);
    expect(await screen.findByRole('heading', { name: 'Evidence inspector' })).toBeInTheDocument();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(trigger).toHaveFocus());
    expect(scrollTo).not.toHaveBeenCalled();
  });

  it('V14 preserves backend diagnostics, identifiers, rules, and extracted values verbatim', async () => {
    const user = userEvent.setup();
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&execution=${executionId}`, {
      executions: [execution()],
    });
    expect(await screen.findByText('Unsupported diagnostic')).toBeInTheDocument();
    expect(screen.getByText('policy reason')).toBeInTheDocument();
    expect(screen.getAllByText(executionId).length).toBeGreaterThan(0);
    await choose('Parse run', new RegExp(parseId));
    await user.click(await screen.findByRole('button', { name: 'Load candidates' }));
    expect((await screen.findAllByText(/1,250,000\.00/)).length).toBeGreaterThan(0);
  });

  it('K5 clears pending conflicts when the selected extraction run changes', async () => {
    const user = userEvent.setup();
    const secondRunId = '66666666-6666-4666-8666-666666666666';
    const secondRun = { ...run, id: secondRunId };
    const accepted = {
      id: 'decision-accept',
      decision: {
        decision: 'accept',
        rationale: 'approved',
        decided_at: '2026-01-01T00:00:00Z',
        reviewer: 'reviewer',
      },
    };
    setup(`/tenders/${tenderId}/review?document=${docId}&run=${runId}&parse=${parseId}`, {
      runs: [run, secondRun],
      executionsByRun: {
        [runId]: [execution()],
        [secondRunId]: [],
      },
      decisionsResponse: Response.json([accepted]),
      baselineResponse: () =>
        Response.json(
          {
            status: 'conflict',
            conflicts: [
              { identity: 'c'.repeat(64), field_key: 'requirements.bid_amount', inputs: [] },
            ],
          },
          { status: 201 },
        ),
    });
    await user.click(await screen.findByLabelText('Select decision-accept'));
    await user.click(screen.getByRole('button', { name: 'Establish baseline' }));
    await user.click(screen.getByRole('button', { name: 'Confirm baseline' }));
    expect(await screen.findByRole('heading', { name: 'Baseline conflicts' })).toBeInTheDocument();
    await choose('Extraction run', new RegExp(secondRunId));
    await waitFor(() =>
      expect(screen.getByLabelText('Extraction run')).toHaveTextContent(secondRunId),
    );
    await waitFor(() =>
      expect(screen.queryByRole('heading', { name: 'Baseline conflicts' })).not.toBeInTheDocument(),
    );
  });
});
