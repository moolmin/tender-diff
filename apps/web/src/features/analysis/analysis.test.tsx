import { createMemoryHistory, createRouter, RouterProvider } from '@tanstack/react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { routeTree } from '@/routeTree.gen';
import { analysisKeys, analyze } from './api';
import { diffWords } from './ChangesView';

const tender = '11111111-1111-4111-8111-111111111111';
const s1 = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1';
const s2 = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2';
const s3 = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3';
const req = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';
const undeterminedReq = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbc';
const secondUndeterminedReq = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbd';
const change = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc';
const evidenceId = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd';
const issueEvidenceId = 'dddddddd-dddd-4ddd-8ddd-ddddddddddde';
const runId = 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee';
const docId = 'ffffffff-ffff-4fff-8fff-ffffffffffff';
const issueId = '99999999-9999-4999-8999-999999999999';
const undeterminedFindingId = 'cccccccc-cccc-4ccc-8ccc-cccccccccccd';
const secondUndeterminedFindingId = 'cccccccc-cccc-4ccc-8ccc-ccccccccccce';
const state = (id: string, version: number, value: string) => ({
  id,
  tender_id: tender,
  version,
  as_of_order: version,
  accepted_facts: [],
  requirements: [
    {
      id: req,
      tender_id: tender,
      name: 'Bid bond',
      value: { kind: value.startsWith('2026-') ? 'date' : 'decimal', value },
      evidence_ids: [evidenceId],
    },
  ],
  applied_change_ids: [],
});
const states = [state(s1, 1, '1000000.00'), state(s2, 2, '1250000.00'), state(s3, 3, '2026-12-31')];
const event = {
  change_id: change,
  operation_id: change,
  source_document_id: docId,
  requirement_id: req,
  from_state_id: s1,
  to_state_id: s2,
  operation: 'update',
  previous_revision_id: null,
  revision_id: change,
  evidence_ids: [evidenceId],
  comparison_reason: 'normalization_unknown',
};
const finding = {
  finding_id: change,
  operation_id: change,
  source_document_id: docId,
  requirement_id: req,
  from_state_id: s1,
  to_state_id: s2,
  operation: 'update',
  category: 'financial_requirement',
  application_status: 'applied',
  semantic_status: 'undetermined',
  comparison_reason: 'normalization_unknown',
  materiality: 'undetermined',
  materiality_reason: 'prerequisite_unknown',
  evidence_ids: [evidenceId],
  revision_ids: [change],
  superseded_by_finding_id: null,
};
const issue = {
  id: issueId,
  tender_id: tender,
  kind: 'ambiguity',
  description: 'The site visit date is unclear.',
  source_document_ids: [docId],
  evidence_ids: [issueEvidenceId],
  operation_id: '99999999-9999-4999-8999-999999999998',
  resolved_at: null,
};
const issueEvidence = {
  id: issueEvidenceId,
  tender_id: tender,
  source_document_id: docId,
  quote: 'The site visit date will be confirmed later.',
  location: {
    page: null,
    section: null,
    paragraph: null,
    start_offset: null,
    end_offset: null,
  },
};
const emptyCoverage = { status: 'unknown', reasons: ['source coverage is unknown'] };
const analysis = (from = s1, to = s2, overrides: Record<string, unknown> = {}) => ({
  tender_id: tender,
  baseline_state_id: from,
  baseline_version: states.find((x) => x.id === from)?.version ?? 1,
  target_state_id: to,
  target_version: states.find((x) => x.id === to)?.version ?? 2,
  finding_scope: 'historical',
  applied_revision_events: [event],
  findings: [finding],
  summary: {
    reference: { summary_id: change, findings: { finding_ids: [change] } },
    finding_count: 1,
    material_count: 0,
    non_material_count: 0,
    undetermined_count: 1,
    text: 'Generated summary',
    coverage: emptyCoverage,
    review_issue_ids: [],
    descriptions: [
      { finding_id: change, text: 'Generated description', evidence_ids: [evidenceId] },
    ],
  },
  actions: [
    {
      reference: { action_id: change, findings: { finding_ids: [change] }, issue_ids: [] },
      scope: 'historical',
      text: 'Review the change',
    },
  ],
  current_issues: [],
  current_coverage: [],
  historical_issue_coverage: emptyCoverage,
  historical_document_coverage: emptyCoverage,
  proposal_selection: { status: 'not_requested', items: [] },
  ...overrides,
});
const issueAnalysis = (from = s1, to = s2, overrides: Record<string, unknown> = {}) => {
  const undetermined = {
    ...finding,
    finding_id: undeterminedFindingId,
    operation_id: undeterminedFindingId,
    requirement_id: undeterminedReq,
    category: 'other_requirement',
    materiality: 'undetermined',
    materiality_reason: 'prerequisite_unknown',
  };
  const secondUndetermined = {
    ...undetermined,
    finding_id: secondUndeterminedFindingId,
    operation_id: secondUndeterminedFindingId,
    requirement_id: secondUndeterminedReq,
  };
  return analysis(from, to, {
    findings: [
      {
        ...finding,
        category: 'mandatory_requirement',
        semantic_status: 'different',
        comparison_reason: 'typed_value_changed',
        materiality: 'material',
        materiality_reason: 'mandatory_requirement_value_changed',
      },
      undetermined,
      secondUndetermined,
    ],
    summary: {
      ...analysis(from, to).summary,
      reference: {
        summary_id: change,
        findings: { finding_ids: [change, undeterminedFindingId, secondUndeterminedFindingId] },
      },
      finding_count: 3,
      material_count: 1,
      non_material_count: 0,
      undetermined_count: 2,
      review_issue_ids: [issueId],
      descriptions: [
        { finding_id: change, text: 'Generated material description', evidence_ids: [evidenceId] },
        {
          finding_id: undeterminedFindingId,
          text: 'Generated undetermined description',
          evidence_ids: [evidenceId],
        },
        {
          finding_id: secondUndeterminedFindingId,
          text: 'Generated second undetermined description',
          evidence_ids: [evidenceId],
        },
      ],
    },
    actions: [
      {
        reference: {
          action_id: '88888888-8888-4888-8888-888888888881',
          findings: { finding_ids: [change] },
          issue_ids: [],
        },
        scope: 'historical',
        text: 'Review the recorded procurement change and its cited evidence.',
      },
      {
        reference: {
          action_id: '88888888-8888-4888-8888-888888888882',
          findings: { finding_ids: [undeterminedFindingId] },
          issue_ids: [],
        },
        scope: 'historical',
        text: 'Review the finding because its materiality remains undetermined.',
      },
      {
        reference: {
          action_id: '88888888-8888-4888-8888-888888888883',
          findings: { finding_ids: [secondUndeterminedFindingId] },
          issue_ids: [],
        },
        scope: 'historical',
        text: 'Review the finding because its materiality remains undetermined.',
      },
      {
        reference: {
          action_id: '88888888-8888-4888-8888-888888888884',
          findings: null,
          issue_ids: [issueId],
        },
        scope: 'current',
        text: 'Review the explicitly supplied unresolved review issue.',
      },
    ],
    current_issues: [issue],
    ...overrides,
  });
};
const tenderBody = {
  id: tender,
  title: 'Bridge',
  buyer: 'City',
  created_at: '2026-01-01T00:00:00Z',
};
const evidenceBody = {
  evidence: [
    {
      id: evidenceId,
      tender_id: tender,
      source_document_id: docId,
      quote: 'The mandatory bid bond is set at 1,250,000.',
      location: {
        page: null,
        section: null,
        paragraph: null,
        start_offset: null,
        end_offset: null,
      },
    },
  ],
  missing_ids: [],
};

const excerptText = 'Section 4.2 Securities\nThe mandatory bid bond is set at 1,250,000.';
const excerptItem = {
  evidence: evidenceBody.evidence[0],
  filename: 'amendment.pdf',
  document_kind: 'amendment',
  amendment_order: 1,
  parse_run_id: runId,
  excerpt: {
    status: 'unique_text_match',
    text: excerptText,
    quote_start: excerptText.indexOf('The mandatory'),
    quote_end: excerptText.length,
    truncated_before: false,
    truncated_after: true,
  },
};
// Diffed values are split across inline elements; match the whole value paragraph.
const valueText = (text: string) => (_: string, el: Element | null) =>
  el?.tagName === 'P' && el.textContent === text;
function setup(
  path: string,
  respond?: (url: string, init?: RequestInit) => Promise<Response> | Response,
) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, init });
      return respond ? respond(url, init) : defaults(url, init);
    }),
  );
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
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
function defaults(url: string, init?: RequestInit) {
  if (url === `/api/tenders/${tender}`) return Response.json(tenderBody);
  if (url.endsWith('/state')) return Response.json(states[2]);
  if (url.endsWith('/history')) return Response.json(states);
  if (url.includes('/analysis')) {
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    const selected =
      Array.isArray(body.proposal_artifact_run_ids) && body.proposal_artifact_run_ids.length > 0;
    return Response.json(
      analysis(
        body.baseline_state_id,
        body.target_state_id,
        selected
          ? {
              proposal_selection: {
                status: 'selected',
                items: [
                  {
                    identity: `${runId}:${docId}:0`,
                    run_id: runId,
                    source_document_id: docId,
                    proposal_index: 0,
                    application_status: 'unknown',
                    review_status: 'unknown',
                    proposal: {
                      intent: 'add',
                      category: 'other_requirement',
                      target_description: null,
                      section_hint: null,
                      target_quote: 'unverified clue',
                      previous_value: null,
                      proposed_value: 'Requirement',
                      evidence: [{ page_number: 1, quote: 'unverified clue' }],
                      issue: null,
                    },
                  },
                ],
              },
            }
          : {},
      ),
    );
  }
  if (url.includes('/documents?'))
    return Response.json([
      {
        id: docId,
        tender_id: tender,
        kind: 'amendment',
        amendment_order: 1,
        filename: 'amendment.pdf',
        content_sha256: 'a'.repeat(64),
        published_at: null,
      },
    ]);
  if (url.includes('/extraction-runs?'))
    return Response.json([
      {
        id: runId,
        source_document_id: docId,
        source_sha256: 'a'.repeat(64),
        document_kind: 'amendment',
        strategy: 'native_pdf',
        outcome: 'success',
        prompt_version: '1',
        normalization_version: '1',
        requested_model: null,
        returned_model: null,
        started_at: '2026-01-01',
        finished_at: '2026-01-01',
        duration_seconds: 1,
        input_tokens: null,
        output_tokens: null,
        cached_input_tokens: null,
        reasoning_tokens: null,
        total_tokens: null,
        artifact_available: true,
        artifact_sha256: 'a'.repeat(64),
        artifact_size_bytes: 1,
        failure_code: null,
        failure_stage: null,
        failure_validation_errors: null,
      },
    ]);
  if (url.includes('/evidence/excerpts?')) {
    const requested = new URL(url, 'http://localhost').searchParams.getAll('ids');
    return Response.json({
      items: requested.includes(evidenceId) ? [excerptItem] : [],
      missing_ids: requested.filter((id) => id !== evidenceId),
    });
  }
  if (url.includes('/evidence?')) {
    const requested = new URL(url, 'http://localhost').searchParams.getAll('ids');
    return Response.json({
      evidence: [evidenceBody.evidence[0], issueEvidence].filter((span) =>
        requested.includes(span.id),
      ),
      missing_ids: [],
    });
  }
  if (url === `/api/documents/${docId}`)
    return Response.json({
      id: docId,
      tender_id: tender,
      kind: 'amendment',
      amendment_order: 1,
      filename: 'amendment.pdf',
      content_sha256: 'a'.repeat(64),
      published_at: null,
    });
  throw new Error(`Unexpected request: ${url}`);
}
const changes = (query = '') => `/tenders/${tender}/changes${query}`;
const analyses = (query = '') => `/tenders/${tender}/analysis${query}`;
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('analysis and changes workspace', () => {
  it('accepts the complete analysis fixture contract', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json(analysis())),
    );
    await expect(analyze(tender, s1, s2, [])).resolves.toMatchObject({ tender_id: tender });
  });
  it('T1 distinguishes a missing baseline and offers Review without analysis', async () => {
    const { calls } = setup(changes(), (url) =>
      url.endsWith('/state')
        ? Response.json(
            { error: { code: 'baseline_missing', message: 'missing' } },
            { status: 404 },
          )
        : defaults(url),
    );
    expect(await screen.findByRole('heading', { name: 'No baseline yet' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open Review' })).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith('/analysis'))).toBe(false);
  });
  it('T2 shows an explicit unavailable API state for the disabled endpoint', async () => {
    setup(changes(), (url) =>
      url.endsWith('/state')
        ? Response.json({ error: { code: 'http_error', message: 'disabled' } }, { status: 404 })
        : defaults(url),
    );
    expect(await screen.findByText('API unavailable')).toBeInTheDocument();
  });
  it('T2 asks for two revisions when history contains one', async () => {
    setup(changes(), (url) =>
      url.endsWith('/history')
        ? Response.json([states[0]])
        : url.endsWith('/state')
          ? Response.json(states[0])
          : defaults(url),
    );
    expect(await screen.findByText(/Only one authoritative revision/)).toBeInTheDocument();
  });
  it('T3 shows selector and makes no analysis request without a pair', async () => {
    const { calls } = setup(changes());
    expect(await screen.findByRole('button', { name: 'Compare' })).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith('/analysis'))).toBe(false);
  });
  it('T3 reflects a URL pair change in both revision selectors', async () => {
    const { router } = setup(changes(`?from=${s1}&to=${s2}`));
    await screen.findByRole('button', { name: 'Compare' });
    await router.navigate({ to: '.', search: { from: s2, to: s3 } as never });
    await waitFor(() => {
      const selects = screen.getAllByRole('combobox');
      expect(selects[0]).toHaveTextContent(s2);
      expect(selects[1]).toHaveTextContent(s3);
    });
  });
  it.each([
    `?from=${s1}`,
    `?from=${s1}&to=${s1}`,
    `?from=${s1}&to=${'00000000-0000-4000-8000-000000000000'}`,
  ])('T4 does not POST invalid pair %s', async (q) => {
    const { calls } = setup(changes(q));
    await screen.findByRole('button', { name: 'Compare' });
    expect(calls.some((c) => c.url.endsWith('/analysis'))).toBe(false);
  });
  it('T5 sends reversed pairs unchanged and explains 422', async () => {
    let body = '';
    setup(changes(`?from=${s2}&to=${s1}`), (url, init) => {
      if (url.endsWith('/analysis')) {
        body = String(init?.body);
        return Response.json(
          { error: { code: 'invalid_snapshot_range', message: 'invalid' } },
          { status: 422 },
        );
      }
      return defaults(url);
    });
    expect(
      await screen.findByText('This comparison direction is unsupported.'),
    ).toBeInTheDocument();
    expect(JSON.parse(body)).toMatchObject({ baseline_state_id: s2, target_state_id: s1 });
  });
  it('T6 labels historical and current comparisons from the response', async () => {
    setup(changes(`?from=${s1}&to=${s2}`));
    expect(await screen.findByText(/Historical comparison — v2/)).toBeInTheDocument();
  });
  it('T6 confirms a current comparison when target and server scope match', async () => {
    setup(changes(`?from=${s1}&to=${s3}`), (url, init) => {
      if (url.endsWith('/analysis')) {
        const body = JSON.parse(String(init?.body));
        return Response.json(
          analysis(body.baseline_state_id, body.target_state_id, { finding_scope: 'current' }),
        );
      }
      return defaults(url, init);
    });
    expect(
      await screen.findByText(
        (_, el) =>
          el?.tagName === 'P' &&
          /^Comparingv1Amendment 1/.test(el.textContent ?? '') &&
          !!el.textContent?.includes('v3Amendment 3Current'),
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Historical comparison/)).not.toBeInTheDocument();
  });
  it('T7 renders a normalization-unknown update with its canonical finding', async () => {
    setup(changes(`?from=${s1}&to=${s2}`));
    expect(await screen.findByText('undetermined · normalization_unknown')).toBeInTheDocument();
    expect(screen.getByText('Updated')).toBeInTheDocument();
  });
  it('T7 labels an identical event without a finding', async () => {
    const id = 'cccccccc-cccc-4ccc-8ccc-cccccccccccf';
    setup(changes(`?from=${s1}&to=${s2}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return Response.json(
        analysis(body.baseline_state_id, body.target_state_id, {
          applied_revision_events: [{ ...event, change_id: id, comparison_reason: 'identical' }],
          findings: [],
        }),
      );
    });
    expect(
      await screen.findByText('Stored value unchanged — no canonical finding'),
    ).toBeInTheDocument();
  });
  it('T7 labels added and removed findings as not applicable and shows metadata only events', async () => {
    const addedId = 'cccccccc-cccc-4ccc-8ccc-cccccccccccd';
    const removedId = 'cccccccc-cccc-4ccc-8ccc-ccccccccccce';
    const secondReq = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbc';
    setup(changes(`?from=${s1}&to=${s3}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return Response.json(
        analysis(body.baseline_state_id, body.target_state_id, {
          applied_revision_events: [
            {
              ...event,
              change_id: addedId,
              requirement_id: secondReq,
              operation: 'add',
              comparison_reason: 'identical',
            },
            {
              ...event,
              change_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccf',
              requirement_id: secondReq,
              comparison_reason: 'metadata_only',
            },
          ],
          findings: [
            {
              ...finding,
              finding_id: addedId,
              requirement_id: secondReq,
              operation: 'add',
              semantic_status: 'not_applicable',
              comparison_reason: 'identical',
            },
            {
              ...finding,
              finding_id: removedId,
              requirement_id: secondReq,
              operation: 'remove',
              from_state_id: s2,
              to_state_id: s3,
              semantic_status: 'not_applicable',
              comparison_reason: 'identical',
            },
          ],
        }),
      );
    });
    expect(await screen.findAllByText('Not applicable (requirement added/removed)')).toHaveLength(
      2,
    );
    expect(screen.getByText('Metadata-only change — no canonical finding')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'v1 → v2' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'v2 → v3' })).toBeInTheDocument();
  });
  it('shows each side as a word diff beside located source excerpts', async () => {
    setup(changes(`?from=${s1}&to=${s2}`));
    const earlier = await screen.findByRole('group', { name: 'Earlier · v1 source excerpts' });
    expect(screen.getByText('1000000.00', { selector: 'del' })).toBeInTheDocument();
    expect(screen.getByText('1250000.00', { selector: 'ins' })).toBeInTheDocument();
    expect(within(earlier).getByText('amendment.pdf')).toBeInTheDocument();
    expect(
      within(earlier).getByText('The mandatory bid bond is set at 1,250,000.', {
        selector: 'mark',
      }),
    ).toBeInTheDocument();
    expect(within(earlier).getByText(/Section 4.2 Securities/)).toBeInTheDocument();
  });
  it('shows relocated table-cell excerpts with their location and explicit basis', async () => {
    setup(changes(`?from=${s1}&to=${s2}`), (url, init) =>
      url.includes('/evidence/excerpts?')
        ? Response.json({
            items: [
              {
                ...excerptItem,
                excerpt: {
                  status: 'table_cell_match',
                  text: 'The mandatory bid bond is set at\n1,250,000.',
                  quote_start: 0,
                  quote_end: 'The mandatory bid bond is set at\n1,250,000.'.length,
                  truncated_before: false,
                  truncated_after: false,
                  table_cell: {
                    table_index: 0,
                    row_index: 1,
                    column_index: 2,
                    basis: 'relocated',
                  },
                },
              },
            ],
            missing_ids: [],
          })
        : defaults(url, init),
    );
    expect(
      await screen.findAllByText(/Table 1, row 2, column 3 \(parsed table cell\)/),
    ).toHaveLength(2);
    expect(
      screen.getAllByText('Located again in the current parse; not the verified location.').length,
    ).toBeGreaterThan(0);
    expect(
      screen.getAllByText(
        (_, element) =>
          element?.tagName === 'MARK' &&
          element.textContent === 'The mandatory bid bond is set at\n1,250,000.',
      ).length,
    ).toBeGreaterThan(0);
    expect(screen.getAllByText('Stored quote:').length).toBeGreaterThan(0);
    expect(
      screen.getAllByText('The mandatory bid bond is set at 1,250,000.', { selector: 'span' })
        .length,
    ).toBeGreaterThan(0);
  });
  it('labels excerpts located from accepted verification lineage', async () => {
    setup(changes(`?from=${s1}&to=${s2}`), (url, init) =>
      url.includes('/evidence/excerpts?')
        ? Response.json({
            items: [
              {
                ...excerptItem,
                excerpt: {
                  status: 'table_cell_match',
                  text: 'The mandatory bid bond is set at 1,250,000.',
                  quote_start: 0,
                  quote_end: 'The mandatory bid bond is set at 1,250,000.'.length,
                  truncated_before: false,
                  truncated_after: false,
                  table_cell: {
                    table_index: 0,
                    row_index: 1,
                    column_index: 2,
                    basis: 'verification_lineage',
                  },
                },
              },
            ],
            missing_ids: [],
          })
        : defaults(url, init),
    );
    expect(await screen.findAllByText('Location from the accepted verification.')).toHaveLength(2);
  });
  it('falls back to the stored quote when the excerpt cannot be located', async () => {
    setup(changes(`?from=${s1}&to=${s2}`), (url, init) =>
      url.includes('/evidence/excerpts?')
        ? Response.json({
            items: [
              {
                ...excerptItem,
                excerpt: {
                  status: 'quote_not_found',
                  text: null,
                  quote_start: null,
                  quote_end: null,
                  truncated_before: false,
                  truncated_after: false,
                },
              },
            ],
            missing_ids: [],
          })
        : defaults(url, init),
    );
    expect(
      await screen.findAllByText(
        /The stored quote was not found in the parsed page text or table cells of this current parse\./,
      ),
    ).toHaveLength(2);
    expect(screen.queryByText(/./, { selector: 'mark' })).not.toBeInTheDocument();
  });
  it('says so when source excerpts cannot be loaded', async () => {
    setup(changes(`?from=${s1}&to=${s2}`), (url, init) =>
      url.includes('/evidence/excerpts?')
        ? Response.json(
            { code: 'processing_capacity_exhausted', message: 'Document processing is busy' },
            { status: 503 },
          )
        : defaults(url, init),
    );
    expect(
      await screen.findByText(/Earlier · v1 source excerpts could not be loaded/),
    ).toBeInTheDocument();
  });
  it('groups the change summary by category and moves focus to the selected change', async () => {
    setup(changes(`?from=${s1}&to=${s2}`));
    const summary = await screen.findByRole('complementary', { name: 'Change summary' });
    expect(within(summary).getByText('1 total')).toBeInTheDocument();
    const group = within(summary).getByRole('region', { name: 'Financial requirement' });
    await userEvent.click(within(group).getByRole('button', { name: /Updated:\s*Bid bond/ }));
    expect(screen.getByRole('article', { name: 'Bid bond' })).toHaveFocus();
  });
  it('switches to a unified single-column diff', async () => {
    setup(changes(`?from=${s1}&to=${s2}`));
    const toggle = await screen.findByRole('button', { name: 'Unified view' });
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText(valueText('1000000.00 1250000.00 (decimal)'))).toBeInTheDocument();
  });
  it('diffs words with deletions before insertions', () => {
    expect(diffWords('Due 17:00 April 12', 'Due 12:00 April 19')).toEqual([
      { kind: 'same', text: 'Due' },
      { kind: 'same', text: ' ' },
      { kind: 'removed', text: '17:00' },
      { kind: 'added', text: '12:00' },
      { kind: 'same', text: ' ' },
      { kind: 'same', text: 'April' },
      { kind: 'same', text: ' ' },
      { kind: 'removed', text: '12' },
      { kind: 'added', text: '19' },
    ]);
  });
  it('T8 preserves exact decimal and date strings from snapshots', async () => {
    setup(changes(`?from=${s1}&to=${s3}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return Response.json(
        analysis(body.baseline_state_id, body.target_state_id, {
          applied_revision_events: [{ ...event, from_state_id: s2, to_state_id: s3 }],
        }),
      );
    });
    expect(await screen.findByText(valueText('1250000.00 (decimal)'))).toBeInTheDocument();
    expect(screen.getByText(valueText('2026-12-31 (date)'))).toBeInTheDocument();
  });
  it('T9 uses values from the event own from/to snapshots', async () => {
    setup(changes(`?from=${s1}&to=${s3}`), (url, init) => {
      if (url.endsWith('/analysis')) {
        const body = JSON.parse(String(init?.body));
        const transition = { ...event, from_state_id: s2, to_state_id: s3 };
        return Response.json(
          analysis(body.baseline_state_id, body.target_state_id, {
            applied_revision_events: [transition],
            findings: [{ ...finding, from_state_id: s2, to_state_id: s3 }],
          }),
        );
      }
      return defaults(url, init);
    });
    expect(await screen.findAllByText(valueText('1250000.00 (decimal)'))).toHaveLength(1);
    expect(screen.queryByText(valueText('1000000.00 (decimal)'))).not.toBeInTheDocument();
    expect(screen.getByText(valueText('2026-12-31 (date)'))).toBeInTheDocument();
  });
  it('T10 opens grouped evidence and unknown inspect IDs make no lookup', async () => {
    const { calls } = setup(changes(`?from=${s1}&to=${s2}&inspect=unknown`));
    expect(
      await screen.findByText('This item is not in the displayed comparison.'),
    ).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes('/evidence?'))).toBe(false);
  });
  it('T10 shows recorded and transition-value evidence groups and missing requested IDs', async () => {
    const missingId = 'dddddddd-dddd-4ddd-8ddd-ddddddddddd1';
    setup(changes(`?from=${s1}&to=${s2}`), (url, init) => {
      if (url.endsWith('/analysis')) {
        const body = JSON.parse(String(init?.body));
        return Response.json(
          analysis(body.baseline_state_id, body.target_state_id, {
            applied_revision_events: [{ ...event, evidence_ids: [evidenceId, missingId] }],
          }),
        );
      }
      if (url.includes('/evidence?'))
        return Response.json({ ...evidenceBody, missing_ids: [missingId] });
      return defaults(url, init);
    });
    await userEvent.click(
      await screen.findByRole('button', { name: /Inspect evidence for Bid bond \(updated/ }),
    );
    expect(await screen.findByText('Recorded change evidence')).toBeInTheDocument();
    expect(screen.getByText('Earlier value evidence (v1)')).toBeInTheDocument();
    expect(screen.getByText('Later value evidence (v2)')).toBeInTheDocument();
    expect(await screen.findByText(new RegExp(missingId))).toBeInTheDocument();
  });
  it('T10 explains non-applicable evidence for an added requirement without an empty group', async () => {
    setup(changes(`?from=${s1}&to=${s2}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return Response.json(
        analysis(body.baseline_state_id, body.target_state_id, {
          applied_revision_events: [{ ...event, operation: 'add', evidence_ids: [] }],
          findings: [],
        }),
      );
    });
    await userEvent.click(
      await screen.findByRole('button', { name: /Inspect evidence for Bid bond \(add/ }),
    );
    expect(await screen.findByText('Not applicable: requirement added')).toBeInTheDocument();
    expect(
      screen.queryByText('No evidence spans returned for this group.'),
    ).not.toBeInTheDocument();
  });
  it('T11 drops late old-pair results when URL pair changes', async () => {
    let release!: () => void;
    const pending = new Promise<Response>((resolve) => {
      release = () =>
        resolve(
          Response.json(analysis(s1, s2, { summary: { ...analysis().summary, text: 'OLD PAIR' } })),
        );
    });
    const { client, calls } = setup(analyses(`?from=${s1}&to=${s2}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return body.target_state_id === s2
        ? pending
        : Response.json(
            analysis(body.baseline_state_id, body.target_state_id, {
              summary: { ...analysis().summary, text: 'NEW PAIR' },
            }),
          );
    });
    await waitFor(() =>
      expect(calls.filter((call) => call.url.endsWith('/analysis'))).toHaveLength(1),
    );
    await userEvent.click(screen.getAllByRole('combobox')[1]!);
    await userEvent.click(await screen.findByRole('option', { name: new RegExp(s3) }));
    await userEvent.click(screen.getByRole('button', { name: 'Compare' }));
    await waitFor(() =>
      expect(calls.filter((call) => call.url.endsWith('/analysis'))).toHaveLength(2),
    );
    expect(await screen.findByText('NEW PAIR')).toBeInTheDocument();
    expect(
      screen.getByText(
        (_, element) =>
          element?.tagName === 'P' &&
          !!element.textContent?.includes(s1) &&
          !!element.textContent.includes(s3) &&
          !!element.textContent.includes('v3'),
      ),
    ).toBeInTheDocument();
    release();
    await waitFor(() =>
      expect(client.getQueryState([...analysisKeys.prefix(tender), s1, s2, [], s3])?.status).toBe(
        'success',
      ),
    );
    expect(screen.queryByText('OLD PAIR')).not.toBeInTheDocument();
  });
  it('T12 rejects unparseable and mismatched analysis responses', async () => {
    const { calls } = setup(changes(`?from=${s1}&to=${s2}`), (url) =>
      url.endsWith('/analysis') ? new Response('no json', { status: 200 }) : defaults(url),
    );
    expect(await screen.findByText(/invalid_response/)).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith('/analysis'))).toBe(true);
  });
  it('T12 rejects a parsed response whose echoed pair does not match the request', async () => {
    setup(changes(`?from=${s1}&to=${s2}`), (url) =>
      url.endsWith('/analysis') ? Response.json(analysis(s1, s3)) : defaults(url),
    );
    expect(await screen.findByText(/invalid_response/)).toBeInTheDocument();
  });
  it('T13 displays failed analysis errors', async () => {
    setup(changes(`?from=${s1}&to=${s2}`), (url) =>
      url.endsWith('/analysis')
        ? Response.json({ error: { code: 'analysis_invalid', message: 'failed' } }, { status: 422 })
        : defaults(url),
    );
    expect(await screen.findByText(/analysis_invalid: failed/)).toBeInTheDocument();
  });
  it('T14 labels generated summary and unknown coverage', async () => {
    setup(analyses(`?from=${s1}&to=${s2}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return Response.json(
        analysis(body.baseline_state_id, body.target_state_id, {
          current_coverage: [
            {
              source_document_id: docId,
              status: 'unknown',
              reason: 'unprocessed',
              unresolved_reference_ids: [],
            },
          ],
        }),
      );
    });
    expect(await screen.findAllByText('Generated summary')).toHaveLength(2);
    expect(screen.getByText(/Coverage: unknown/)).toBeInTheDocument();
    expect(screen.getByText(/does not establish complete coverage/)).toBeInTheDocument();
    expect(screen.getByText(`Finding ID: ${change}`)).toBeInTheDocument();
    expect(screen.getByText(`Requirement ID: ${req}`)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Unresolved issues' })).toBeInTheDocument();
    expect(screen.getByText('None returned')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Document coverage' })).toBeInTheDocument();
    expect(
      screen.getByText(`Document ${docId} coverage: unknown · unprocessed`),
    ).toBeInTheDocument();
  });
  it('T14/AC17 renders unresolved current issues outside the historical findings table', async () => {
    setup(analyses(`?from=${s1}&to=${s2}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return Response.json(issueAnalysis(body.baseline_state_id, body.target_state_id));
    });
    const observations = (
      await screen.findByRole('heading', {
        name: 'Current observations (not range-scoped)',
      })
    ).closest('section')!;
    const issueList = within(observations)
      .getByRole('heading', { name: 'Unresolved issues' })
      .closest('section')!;
    expect(within(issueList).getByText('ambiguity')).toBeInTheDocument();
    expect(within(issueList).getByText(issue.description)).toBeInTheDocument();
    expect(within(issueList).queryByText(/^Resolved$/i)).not.toBeInTheDocument();
    const findings = (await screen.findByRole('heading', { name: 'Findings' })).closest('section')!;
    expect(within(findings).queryByText(issue.description)).not.toBeInTheDocument();
    expect(
      await screen.findByText(/Historical comparison — v2 is not the current state/),
    ).toBeInTheDocument();
  });
  it('T10/AC19 opens only the stored evidence referenced by a current issue', async () => {
    const { calls } = setup(analyses(`?from=${s1}&to=${s2}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return Response.json(issueAnalysis(body.baseline_state_id, body.target_state_id));
    });
    await userEvent.click(
      await screen.findByRole('button', {
        name: `Inspect evidence for issue ambiguity ${issueId}`,
      }),
    );
    const group = (await screen.findByRole('heading', { name: 'Issue evidence' })).closest(
      'section',
    )!;
    expect(within(group).getByText(issueEvidence.quote)).toBeInTheDocument();
    expect(within(group).getByText(issueEvidenceId)).toBeInTheDocument();
    expect(
      screen.queryByText('The mandatory bid bond is set at 1,250,000.'),
    ).not.toBeInTheDocument();
    const evidenceRequest = calls.find((call) => call.url.includes('/evidence?'))!;
    expect(new URL(evidenceRequest.url, 'http://localhost').searchParams.getAll('ids')).toEqual([
      issueEvidenceId,
    ]);
  });
  it('T15/AC16 links issue and finding actions to their rendered targets', async () => {
    const absentIssue = '99999999-9999-4999-8999-999999999997';
    setup(analyses(`?from=${s1}&to=${s2}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return Response.json(
        issueAnalysis(body.baseline_state_id, body.target_state_id, {
          actions: [
            ...issueAnalysis().actions,
            {
              reference: {
                action_id: '88888888-8888-4888-8888-888888888885',
                findings: null,
                issue_ids: [absentIssue],
              },
              scope: 'current',
              text: 'Review a missing issue.',
            },
          ],
        }),
      );
    });
    const actions = (
      await screen.findByRole('heading', {
        name: 'Recommended review actions (derived from this analysis)',
      })
    ).closest('section')!;
    expect(within(actions).getByText('These are not obligations.')).toBeInTheDocument();
    expect(
      within(actions).getByText('Review the explicitly supplied unresolved review issue.'),
    ).toBeInTheDocument();
    const issueLink = within(actions).getByRole('link', { name: `Issue ${issueId}` });
    expect(issueLink).toHaveAttribute('href', `#issue-${issueId}`);
    expect(issueLink).not.toHaveTextContent('(not in this result)');
    const issueTarget = document.getElementById(`issue-${issueId}`)!;
    expect(issueTarget).toContainElement(screen.getByText(issue.description));
    expect(actions.querySelector(`a[href="#finding-${change}"]`)).toHaveTextContent(
      'Finding Bid bond (Updated)',
    );
    expect(document.getElementById(`finding-${change}`)).toBeInTheDocument();
    expect(
      within(actions).getByRole('link', { name: `Issue ${absentIssue} (not in this result)` }),
    ).toHaveAttribute('href', `#issue-${absentIssue}`);
  });
  it('T14/AC14–15 shows material and undetermined finding classifications with server counts', async () => {
    setup(analyses(`?from=${s1}&to=${s2}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return Response.json(issueAnalysis(body.baseline_state_id, body.target_state_id));
    });
    const findings = (await screen.findByRole('heading', { name: 'Findings' })).closest('section')!;
    const materialRow = findings.querySelector<HTMLTableRowElement>(`#finding-${change}`)!;
    expect(
      within(materialRow).getByText('material · mandatory_requirement_value_changed'),
    ).toBeInTheDocument();
    expect(within(materialRow).getByText('mandatory_requirement')).toBeInTheDocument();
    expect(within(materialRow).getByText('different · typed_value_changed')).toBeInTheDocument();
    expect(within(materialRow).queryByText(/undetermined/)).not.toBeInTheDocument();
    const undeterminedRow = findings.querySelector<HTMLTableRowElement>(
      `#finding-${undeterminedFindingId}`,
    )!;
    expect(
      within(undeterminedRow).getByText('undetermined · prerequisite_unknown'),
    ).toBeInTheDocument();
    const counts = screen.getByText(
      (_, element) =>
        element?.tagName === 'P' &&
        element.textContent?.includes('Server counts: 3 findings') === true,
    );
    expect(counts).toHaveTextContent('1 material');
    expect(counts).toHaveTextContent('0 non-material');
    expect(counts).toHaveTextContent('2 undetermined');
  });
  it('T15 links derived actions to their referenced finding', async () => {
    const missingFinding = 'cccccccc-cccc-4ccc-8ccc-cccccccccccd';
    setup(analyses(`?from=${s1}&to=${s2}`), (url, init) => {
      if (!url.endsWith('/analysis')) return defaults(url, init);
      const body = JSON.parse(String(init?.body));
      return Response.json(
        analysis(body.baseline_state_id, body.target_state_id, {
          actions: [
            {
              ...analysis().actions[0],
              reference: {
                action_id: change,
                findings: { finding_ids: [change, missingFinding] },
                issue_ids: [],
              },
            },
          ],
        }),
      );
    });
    expect(await screen.findByText(/Recommended review actions/)).toBeInTheDocument();
    expect(screen.getByText('These are not obligations.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Finding Bid bond (Updated)' })).toHaveAttribute(
      'href',
      `#finding-${change}`,
    );
    expect(
      screen.getByRole('link', { name: `Finding ${missingFinding} (not in this result)` }),
    ).toHaveAttribute('href', `#finding-${missingFinding}`);
  });
  it('T16 application invalidation prefix is included in the apply invalidation list', async () => {
    const { client } = setup(changes(`?from=${s1}&to=${s2}`));
    const key = [...analysisKeys.prefix(tender), s1, s2, [], s3] as const;
    client.setQueryData(key, analysis());
    await client.invalidateQueries({ queryKey: analysisKeys.prefix(tender) });
    expect(client.getQueryState(key)?.isInvalidated).toBe(true);
  });
  it('T17 selected proposal run is sent in the request and stays unknown', async () => {
    let request: Record<string, unknown> = {};
    setup(analyses(`?from=${s1}&to=${s2}`), (url, init) => {
      if (url.endsWith('/analysis')) request = JSON.parse(String(init?.body));
      return defaults(url, init);
    });
    const checkbox = await screen.findByRole('checkbox');
    await userEvent.click(checkbox);
    await waitFor(() => expect(request.proposal_artifact_run_ids).toEqual([runId]));
    expect(
      await screen.findByText(
        /Proposed — application status unknown, review status unknown; not applied/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: 'Selected proposals (unverified; not applied)' }),
    ).toBeInTheDocument();
    const proposal = screen
      .getByText(/Proposed — application status unknown, review status unknown; not applied/)
      .closest('article');
    expect(within(proposal!).getByText(runId)).toBeInTheDocument();
    expect(within(proposal!).getByText(docId)).toBeInTheDocument();
    expect(screen.getByText('Intent: add')).toBeInTheDocument();
    expect(screen.getByText('Category: other_requirement')).toBeInTheDocument();
    expect(screen.getByText('Target description: not provided')).toBeInTheDocument();
    expect(screen.getByText('Previous value: not provided')).toBeInTheDocument();
    expect(screen.getByText('Proposed value: Requirement')).toBeInTheDocument();
    expect(screen.getByText('Issue: not provided')).toBeInTheDocument();
    expect(screen.getByText(/Unverified extraction clue: unverified clue/)).toBeInTheDocument();
    expect(
      screen.getByText(/Unverified extraction clue · page 1: unverified clue/),
    ).toBeInTheDocument();
  });
  it('T18 sheet closes with focus restored to its trigger', async () => {
    setup(changes(`?from=${s1}&to=${s2}`));
    const trigger = await screen.findByRole('button', {
      name: /Inspect evidence for Bid bond \(updated/,
    });
    await userEvent.click(trigger);
    expect(await screen.findByText('Recorded change evidence')).toBeInTheDocument();
    expect(screen.getByText('Earlier value evidence (v1)')).toBeInTheDocument();
    expect(screen.getByText('Later value evidence (v2)')).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(trigger).toHaveFocus());
  });
  it('T19 cross-tab links retain from and to values', async () => {
    setup(changes(`?from=${s1}&to=${s2}`));
    const link = await screen.findByRole('link', { name: 'View analysis' });
    expect(link.getAttribute('href')).toContain(`from=${s1}`);
    expect(link.getAttribute('href')).toContain(`to=${s2}`);
  });

  describe('W1 accepted-fact updates', () => {
    const lineage = 'f0000000-0000-4000-8000-000000000001';
    const rows = [
      lineage,
      'f0000000-0000-4000-8000-000000000002',
      'f0000000-0000-4000-8000-000000000003',
    ];
    const spans = [
      'e0000000-0000-4000-8000-000000000001',
      'e0000000-0000-4000-8000-000000000002',
      'e0000000-0000-4000-8000-000000000003',
    ];
    const values = [
      '2:00:00 p.m. local time, April 3 2025',
      'Tuesday April 22, 2025, at 2:00:00pm.',
      'Tuesday May 6, 2025, at 2:00:00pm',
    ];
    const quotes = [
      'must be received by email prior to 2:00:00 p.m. local time, April 3 2025.',
      'submission deadline will be extended to Tuesday April 22, 2025, at 2:00:00pm.',
      'submission deadline will be extended to Tuesday May 6, 2025, at 2:00:00pm.',
    ];
    const factStates = states.map((item, index) => ({
      ...item,
      accepted_facts: [
        {
          id: rows[index],
          tender_id: tender,
          field_name: 'Proposal closing',
          value: { kind: 'text', value: values[index] },
          evidence_ids: [spans[index]],
        },
      ],
    }));
    const changeIds = [
      'c0000000-0000-4000-8000-000000000001',
      'c0000000-0000-4000-8000-000000000002',
    ];
    const factEvents = [0, 1].map((index) => ({
      ...event,
      change_id: changeIds[index],
      operation_id: changeIds[index],
      requirement_id: null,
      fact_lineage_id: lineage,
      from_state_id: factStates[index].id,
      to_state_id: factStates[index + 1].id,
      previous_revision_id: rows[index],
      revision_id: rows[index + 1],
      evidence_ids: [spans[index + 1]],
    }));
    const factFindings = [0, 1].map((index) => ({
      ...finding,
      finding_id: changeIds[index],
      operation_id: changeIds[index],
      requirement_id: null,
      fact_lineage_id: lineage,
      category: null,
      from_state_id: factStates[index].id,
      to_state_id: factStates[index + 1].id,
      evidence_ids: [spans[index + 1]],
      revision_ids: [rows[index], rows[index + 1]],
      superseded_by_finding_id: index === 0 ? changeIds[1] : null,
    }));
    const factAnalysis = (from: string, to: string) =>
      analysis(from, to, {
        applied_revision_events: factEvents,
        findings: factFindings,
        summary: {
          ...analysis().summary,
          reference: { summary_id: change, findings: { finding_ids: changeIds } },
          finding_count: 2,
          undetermined_count: 2,
          descriptions: [],
        },
        actions: [],
      });

    it('accepts a fact subject and rejects events with neither or both subjects', async () => {
      const respond = (body: unknown) =>
        vi.stubGlobal(
          'fetch',
          vi.fn(async () => Response.json(body)),
        );
      respond(factAnalysis(s1, s3));
      await expect(analyze(tender, s1, s3, [])).resolves.toMatchObject({
        applied_revision_events: [{ fact_lineage_id: lineage, requirement_id: null }, {}],
      });
      for (const subject of [
        { requirement_id: null, fact_lineage_id: undefined },
        { requirement_id: req, fact_lineage_id: lineage },
      ]) {
        respond({
          ...factAnalysis(s1, s3),
          applied_revision_events: [{ ...factEvents[0], ...subject }],
        });
        await expect(analyze(tender, s1, s3, [])).rejects.toMatchObject({
          code: 'invalid_response',
        });
        respond({ ...factAnalysis(s1, s3), findings: [{ ...factFindings[1], ...subject }] });
        await expect(analyze(tender, s1, s3, [])).rejects.toMatchObject({
          code: 'invalid_response',
        });
      }
    });

    it('shows a fact card per transition with earlier and later values and excerpts', async () => {
      setup(changes(`?from=${s1}&to=${s3}`), (url, init) => {
        if (url.endsWith('/history')) return Response.json(factStates);
        if (url.endsWith('/state')) return Response.json(factStates[2]);
        if (url.endsWith('/analysis')) {
          const body = JSON.parse(String(init?.body));
          return Response.json(factAnalysis(body.baseline_state_id, body.target_state_id));
        }
        if (url.includes('/evidence/excerpts?')) {
          const requested = new URL(url, 'http://localhost').searchParams.getAll('ids');
          return Response.json({
            items: spans
              .map((id, index) => ({
                ...excerptItem,
                evidence: { ...excerptItem.evidence, id, quote: quotes[index] },
                excerpt: {
                  ...excerptItem.excerpt,
                  text: quotes[index],
                  quote_start: 0,
                  quote_end: quotes[index].length,
                  truncated_after: false,
                },
              }))
              .filter((item) => requested.includes(item.evidence.id)),
            missing_ids: [],
          });
        }
        return defaults(url, init);
      });
      const cards = await screen.findAllByRole('heading', { name: 'Proposal closing', level: 5 });
      expect(cards).toHaveLength(2);
      const [first, second] = cards.map((heading) => heading.closest('article')!);
      expect(within(first).getByText(valueText(`${values[0]} (text)`))).toBeInTheDocument();
      expect(within(first).getByText(valueText(`${values[1]} (text)`))).toBeInTheDocument();
      expect(within(second).getByText(valueText(`${values[1]} (text)`))).toBeInTheDocument();
      expect(within(second).getByText(valueText(`${values[2]} (text)`))).toBeInTheDocument();
      expect(
        await within(first).findByRole('group', { name: 'Earlier · v1 source excerpts' }),
      ).toHaveTextContent(quotes[0]);
      expect(
        within(first).getByRole('group', { name: 'Later · v2 source excerpts' }),
      ).toHaveTextContent(quotes[1]);
      expect(
        within(second).getByRole('group', { name: 'Later · v3 source excerpts' }),
      ).toHaveTextContent(quotes[2]);
      expect(screen.getByRole('heading', { name: 'v1 → v2' })).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'v2 → v3' })).toBeInTheDocument();
    });
  });
});
