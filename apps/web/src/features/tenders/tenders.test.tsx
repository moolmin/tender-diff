import { formatDate } from '@/components/workspace';
import { createMemoryHistory, createRouter, RouterProvider } from '@tanstack/react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { routeTree } from '@/routeTree.gen';

const tender = {
  id: '11111111-1111-4111-8111-111111111111',
  title: 'Bridge repair',
  buyer: null,
  created_at: '2026-01-02T03:04:05Z',
};
const state = {
  id: 'state-value-verbatim',
  tender_id: tender.id,
  version: 17,
  as_of_order: 42,
  requirements: [],
  accepted_facts: [],
  applied_change_ids: [],
};

function overviewFetch({
  documents = [],
  stateResponse = Response.json(state),
  history = [],
  issues = [],
  coverage = [],
}: {
  documents?: unknown[];
  stateResponse?: Response;
  history?: unknown[];
  issues?: unknown[] | Response;
  coverage?: unknown[] | Response;
} = {}) {
  return vi.fn((input: RequestInfo | URL) => {
    const path = String(input);
    if (path === `/api/tenders/${tender.id}`) return Promise.resolve(Response.json(tender));
    if (path.endsWith('/state')) return Promise.resolve(stateResponse.clone());
    if (path.endsWith('/history')) return Promise.resolve(Response.json(history));
    if (path.endsWith('/issues'))
      return Promise.resolve(issues instanceof Response ? issues.clone() : Response.json(issues));
    if (path.endsWith('/coverage'))
      return Promise.resolve(
        coverage instanceof Response ? coverage.clone() : Response.json(coverage),
      );
    if (path.includes('/documents?')) return Promise.resolve(Response.json(documents));
    return Promise.resolve(Response.json([]));
  });
}

function renderApp(path = '/tenders') {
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
  return { client, router };
}

afterEach(() => vi.unstubAllGlobals());

describe('tender list (F1)', () => {
  it('shows Tenders and Evaluations as their current breadcrumbs', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json([])));
    renderApp('/evaluations');
    expect(await screen.findByRole('heading', { name: 'Evaluations' })).toBeInTheDocument();
    expect(
      within(screen.getByRole('navigation', { name: 'Breadcrumb' })).getByText('Evaluations'),
    ).toHaveAttribute('aria-current', 'page');
  });

  it('shows loading then API-backed tender rows', async () => {
    let resolve!: (value: Response) => void;
    vi.stubGlobal(
      'fetch',
      vi.fn(
        () =>
          new Promise<Response>((done) => {
            resolve = done;
          }),
      ),
    );
    renderApp();
    expect(await screen.findByLabelText('Loading tenders')).toBeInTheDocument();
    resolve(Response.json([tender]));
    expect(await screen.findByRole('link', { name: 'Bridge repair' })).toBeInTheDocument();
    expect(screen.getByText('1 tender loaded')).toBeInTheDocument();
    expect(screen.getByText('Buyer not recorded')).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: tender.id })).toBeInTheDocument();
    expect(
      within(screen.getByRole('navigation', { name: 'Breadcrumb' })).getByText('Tenders'),
    ).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('button', { name: /toggle sidebar/i })).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith('/api/tenders?limit=100&offset=0', expect.anything());
  });

  it.each([99, 100])('requests 100 tenders and reports the cap for %i results', async (count) => {
    const tenders = Array.from({ length: count }, (_, index) => ({ ...tender, id: `id-${index}` }));
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(tenders)));
    renderApp();
    expect((await screen.findAllByRole('link', { name: 'Bridge repair' })).length).toBe(count);
    expect(fetch).toHaveBeenCalledWith('/api/tenders?limit=100&offset=0', expect.anything());
    const note = screen.queryByText('More tenders may exist.');
    if (count === 100) expect(note).toBeInTheDocument();
    else expect(note).not.toBeInTheDocument();
  });

  it('loads later tenders and hides the incomplete-list note after a short page', async () => {
    const first = Array.from({ length: 100 }, (_, index) => ({ ...tender, id: `page-1-${index}` }));
    const second = [{ ...tender, id: 'page-2-1', title: 'Later tender' }];
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(Response.json(first))
      .mockResolvedValueOnce(Response.json(second));
    vi.stubGlobal('fetch', fetchMock);
    const user = userEvent.setup();
    renderApp();
    expect(await screen.findAllByRole('link', { name: 'Bridge repair' })).toHaveLength(100);
    expect(screen.getByText('More tenders may exist.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Load more' }));
    expect(await screen.findByRole('link', { name: 'Later tender' })).toBeInTheDocument();
    expect(screen.queryByText('More tenders may exist.')).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/tenders?limit=100&offset=100',
      expect.anything(),
    );
  });

  it('hides the incomplete-list note when the next page is empty', async () => {
    const first = Array.from({ length: 100 }, (_, index) => ({ ...tender, id: `page-1-${index}` }));
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(Response.json(first))
      .mockResolvedValueOnce(Response.json([]));
    vi.stubGlobal('fetch', fetchMock);
    const user = userEvent.setup();
    renderApp();
    expect(await screen.findAllByRole('link', { name: 'Bridge repair' })).toHaveLength(100);
    await user.click(screen.getByRole('button', { name: 'Load more' }));
    await waitFor(() => {
      expect(screen.queryByText('More tenders may exist.')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument();
    });
  });

  it('distinguishes empty, disabled API, and retryable errors', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(Response.json([]))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ error: { code: 'http_error', message: 'Request was rejected' } }),
          { status: 404 },
        ),
      )
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(Response.json([]));
    vi.stubGlobal('fetch', fetchMock);
    const { client } = renderApp();
    expect(await screen.findByRole('heading', { name: 'No tenders yet' })).toBeInTheDocument();
    await client.invalidateQueries({ queryKey: ['tenders'] });
    expect(await screen.findByText('Tender API is not enabled')).toBeInTheDocument();
    await client.invalidateQueries({ queryKey: ['tenders'] });
    const retry = await screen.findByRole('button', { name: 'Retry' });
    await userEvent.click(retry);
    expect(await screen.findByRole('heading', { name: 'No tenders yet' })).toBeInTheDocument();
  });
});

describe('tender overview (B2)', () => {
  it('renders tender identity values from the API', async () => {
    vi.stubGlobal('fetch', overviewFetch());
    renderApp(`/tenders/${tender.id}`);
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Bridge repair' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Buyer not recorded', { selector: 'dd' })).toBeInTheDocument();
    const created = screen.getByText(formatDate(tender.created_at));
    expect(created).toHaveAttribute('dateTime', tender.created_at);
    expect(created).toHaveAttribute('title', tender.created_at);
    expect(screen.getAllByText(tender.id).length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: 'Copy tender ID' })).toBeInTheDocument();
  });

  it('announces whether copying the tender ID succeeded', async () => {
    const writeText = vi
      .fn()
      .mockResolvedValueOnce(undefined)
      .mockRejectedValueOnce(new Error('denied'));
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    vi.stubGlobal('fetch', overviewFetch());
    renderApp(`/tenders/${tender.id}`);
    const copy = await screen.findByRole('button', { name: 'Copy tender ID' });
    fireEvent.click(copy);
    expect(await screen.findByText('tender ID copied')).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledWith(tender.id);
    fireEvent.click(copy);
    expect(await screen.findByText('Could not copy tender ID')).toBeInTheDocument();
  });

  it('uses singular labels for overview counts of one', async () => {
    const original = {
      id: 'doc-original',
      tender_id: tender.id,
      kind: 'original',
      amendment_order: null,
      filename: 'Original.pdf',
      content_sha256: 'sha',
      published_at: null,
    };
    const oneState = {
      ...state,
      requirements: [
        {
          id: 'requirement-1',
          tender_id: tender.id,
          name: 'Deadline',
          value: { kind: 'text', value: 'Friday' },
          evidence_ids: ['evidence-1'],
        },
      ],
      accepted_facts: [
        {
          id: 'fact-1',
          tender_id: tender.id,
          field_name: 'submission_method',
          value: { kind: 'text', value: 'Portal' },
          evidence_ids: ['evidence-2'],
        },
      ],
    };
    vi.stubGlobal(
      'fetch',
      overviewFetch({
        documents: [original],
        stateResponse: Response.json(oneState),
        history: [oneState],
        issues: [{ id: 'issue-1' }],
      }),
    );
    renderApp(`/tenders/${tender.id}`);
    expect(await screen.findByText('1 requirement · 1 accepted fact')).toBeInTheDocument();
    expect(screen.getByText('1 revision')).toBeInTheDocument();
    expect(
      screen.getByText('1 original in the loaded list · 0 amendments in the loaded list'),
    ).toBeInTheDocument();
    expect(screen.getByText('1 unresolved issue')).toBeInTheDocument();
  });

  it('suggests registering an original when no documents are loaded', async () => {
    vi.stubGlobal(
      'fetch',
      overviewFetch({
        stateResponse: new Response(
          JSON.stringify({ error: { code: 'baseline_missing', message: 'No baseline' } }),
          { status: 404 },
        ),
      }),
    );
    renderApp(`/tenders/${tender.id}`);
    expect(await screen.findByText('No documents registered.')).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'Register the original document' }),
    ).toBeInTheDocument();
  });

  it('suggests review for a loaded original without a baseline', async () => {
    const original = {
      id: 'doc-original',
      tender_id: tender.id,
      kind: 'original',
      amendment_order: null,
      filename: 'Original.pdf',
      content_sha256: 'sha',
      published_at: null,
    };
    vi.stubGlobal(
      'fetch',
      overviewFetch({
        documents: [original],
        stateResponse: new Response(
          JSON.stringify({ error: { code: 'baseline_missing', message: 'No baseline' } }),
          { status: 404 },
        ),
      }),
    );
    renderApp(`/tenders/${tender.id}`);
    expect(
      await screen.findByRole('link', {
        name: 'Review the original document and establish the baseline',
      }),
    ).toBeInTheDocument();
    const originalRow = screen.getByText('Original.pdf').closest('li');
    expect(originalRow).toHaveTextContent('Original');
  });

  it('suggests amendment reconciliation when a baseline and amendment are available', async () => {
    const amendment = {
      id: 'doc-amendment',
      tender_id: tender.id,
      kind: 'amendment',
      amendment_order: 8,
      filename: 'Amendment.pdf',
      content_sha256: 'sha',
      published_at: null,
    };
    vi.stubGlobal('fetch', overviewFetch({ documents: [amendment] }));
    renderApp(`/tenders/${tender.id}`);
    expect(
      await screen.findByRole('link', { name: 'Reconcile amendments in Review' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Amendment.pdf').closest('li')).toHaveTextContent('Amendment 8');
  });

  it('offers revision comparison when history contains at least two revisions', async () => {
    vi.stubGlobal(
      'fetch',
      overviewFetch({ history: [state, { ...state, id: 'prior', version: 16 }] }),
    );
    renderApp(`/tenders/${tender.id}`);
    expect(await screen.findByRole('link', { name: 'Compare revisions' })).toBeInTheDocument();
  });

  it('renders server values verbatim and reports an authoritative-state error with retry', async () => {
    vi.stubGlobal(
      'fetch',
      overviewFetch({
        stateResponse: new Response(
          JSON.stringify({
            error: { code: 'persistence_unavailable', message: 'State read failed' },
          }),
          { status: 503 },
        ),
      }),
    );
    renderApp(`/tenders/${tender.id}`);
    expect(await screen.findByRole('alert')).toHaveTextContent('State read failed');
    expect(screen.getByText('Retry state')).toBeInTheDocument();
  });

  it('does not report zero issues when the issues read fails', async () => {
    vi.stubGlobal(
      'fetch',
      overviewFetch({
        issues: new Response(
          JSON.stringify({
            error: { code: 'persistence_unavailable', message: 'Issues unavailable' },
          }),
          { status: 503 },
        ),
      }),
    );
    renderApp(`/tenders/${tender.id}`);
    expect(await screen.findByText(/Unresolved issues could not be loaded/)).toBeInTheDocument();
    expect(screen.queryByText('0 unresolved issues')).not.toBeInTheDocument();
  });

  it('summarizes successful document coverage from server statuses and reasons', async () => {
    vi.stubGlobal(
      'fetch',
      overviewFetch({
        coverage: [
          {
            source_document_id: 'doc-1',
            status: 'unknown',
            reason: 'explicit_processing_selection_required',
          },
          {
            source_document_id: 'doc-2',
            status: 'unknown',
            reason: 'explicit_processing_selection_required',
          },
        ],
      }),
    );
    renderApp(`/tenders/${tender.id}`);
    expect(
      await screen.findByText(
        'Coverage unknown for 2 documents · explicit_processing_selection_required',
      ),
    ).toBeInTheDocument();
  });

  it('reports coverage read errors with retry and no inferred status', async () => {
    vi.stubGlobal(
      'fetch',
      overviewFetch({
        coverage: new Response(
          JSON.stringify({
            error: { code: 'persistence_unavailable', message: 'Coverage failed' },
          }),
          { status: 503 },
        ),
      }),
    );
    renderApp(`/tenders/${tender.id}`);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Document coverage could not be loaded',
    );
    expect(screen.getByRole('button', { name: 'Retry coverage' })).toBeInTheDocument();
    expect(screen.queryByText(/Coverage (unknown|complete)/)).not.toBeInTheDocument();
  });

  it('qualifies counts from a full documents page and does not claim no original', async () => {
    const documents = Array.from({ length: 100 }, (_, index) => ({
      id: `doc-${index}`,
      tender_id: tender.id,
      kind: 'amendment',
      amendment_order: index + 1,
      filename: `A-${index}.pdf`,
      content_sha256: 'sha',
      published_at: null,
    }));
    vi.stubGlobal(
      'fetch',
      overviewFetch({ documents, history: [state, { ...state, id: 'prior', version: 16 }] }),
    );
    renderApp(`/tenders/${tender.id}`);
    expect(
      await screen.findByText('0 originals in the loaded list · 100 amendments in the loaded list'),
    ).toBeInTheDocument();
    expect(screen.getByText('More documents may exist.')).toBeInTheDocument();
    expect(screen.getByText('2 revisions')).toBeInTheDocument();
    expect(screen.queryByText('No original document')).not.toBeInTheDocument();
    expect(
      screen.getByText(
        (_, element) =>
          element?.tagName === 'DL' &&
          element.textContent?.includes('v17 · as-of order 42') === true &&
          element.textContent?.includes('state-value-verbatim') === true,
      ),
    ).toBeInTheDocument();
  });
});

describe('create and workspace (F2–F6)', () => {
  it('A4 treats an unreadable create response as unknown and refreshes tenders without navigating', async () => {
    const fetchMock = vi.fn((path: string, init?: RequestInit) => {
      if (path === '/api/tenders' && init?.method === 'POST')
        return Promise.resolve(new Response('{', { status: 201 }));
      return Promise.resolve(Response.json([]));
    });
    vi.stubGlobal('fetch', fetchMock);
    const user = userEvent.setup();
    const { router } = renderApp();
    await screen.findByRole('heading', { name: 'No tenders yet' });
    await user.click(screen.getAllByRole('button', { name: 'New tender' })[0]);
    await user.type(screen.getByLabelText('Title'), 'Bridge repair');
    await user.click(screen.getByRole('button', { name: 'Create tender' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('outcome is unknown');
    expect(screen.getByRole('alert')).toHaveTextContent('may have been created');
    expect(router.state.location.pathname).toBe('/tenders');
    expect(
      fetchMock.mock.calls.filter(
        ([path, init]) => path === '/api/tenders' && init?.method === 'POST',
      ),
    ).toHaveLength(1);
    expect(
      fetchMock.mock.calls.filter(
        ([path, init]) => path === '/api/tenders?limit=100&offset=0' && !init?.method,
      ).length,
    ).toBeGreaterThan(1);
  });

  it('disables repeat submission and shows no optimistic tender row', async () => {
    const user = userEvent.setup();
    let resolveCreate!: (response: Response) => void;
    const fetchMock = vi.fn((path: string, init?: RequestInit) => {
      if (path === '/api/tenders' && init?.method === 'POST') {
        return new Promise<Response>((resolve) => {
          resolveCreate = resolve;
        });
      }
      return Promise.resolve(
        path === `/api/tenders/${tender.id}` ? Response.json(tender) : Response.json([]),
      );
    });
    vi.stubGlobal('fetch', fetchMock);
    renderApp();
    await screen.findByRole('heading', { name: 'No tenders yet' });
    await user.click(screen.getAllByRole('button', { name: 'New tender' })[0]);
    await user.type(screen.getByLabelText('Title'), 'Bridge repair');
    const submit = screen.getByRole('button', { name: 'Create tender' });
    const form = submit.closest('form');
    expect(form).not.toBeNull();
    act(() => {
      fireEvent.submit(form!);
      fireEvent.submit(form!);
    });
    expect(await screen.findByRole('button', { name: 'Creating…' })).toBeDisabled();
    expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1);
    expect(screen.queryByRole('link', { name: 'Bridge repair' })).not.toBeInTheDocument();
    resolveCreate(Response.json(tender, { status: 201 }));
    expect(await screen.findByRole('navigation', { name: 'Tender workspace' })).toBeInTheDocument();
  });

  it('validates title, submits once, reports server error, then navigates after success', async () => {
    const user = userEvent.setup();
    let postCount = 0;
    const fetchMock = vi.fn((path: string, init?: RequestInit) => {
      if (path === '/api/tenders' && init?.method === 'POST') {
        postCount += 1;
        return Promise.resolve(
          postCount === 1
            ? new Response(
                JSON.stringify({
                  error: { code: 'validation_error', message: 'Request is invalid' },
                }),
                { status: 422 },
              )
            : Response.json(tender, { status: 201 }),
        );
      }
      return Promise.resolve(
        path === `/api/tenders/${tender.id}` ? Response.json(tender) : Response.json([]),
      );
    });
    vi.stubGlobal('fetch', fetchMock);
    const { router } = renderApp();
    await screen.findByRole('heading', { name: 'No tenders yet' });
    await user.click(screen.getAllByRole('button', { name: 'New tender' })[0]);
    const title = screen.getByLabelText('Title');
    await user.type(title, '   ');
    await user.click(screen.getByRole('button', { name: 'Create tender' }));
    expect(screen.getByText('Enter a tender title.')).toBeInTheDocument();
    await user.clear(title);
    await user.type(title, 'Bridge repair');
    await user.click(screen.getByRole('button', { name: 'Create tender' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('validation_error');
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Create tender' }));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/tenders/${tender.id}`));
    expect(await screen.findByRole('heading', { name: 'Bridge repair' })).toHaveFocus();
    expect(
      fetchMock.mock.calls.filter(([path]) => path === '/api/tenders').length,
    ).toBeGreaterThanOrEqual(2);
    expect(await screen.findByRole('navigation', { name: 'Tender workspace' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Overview' })).toHaveAttribute('aria-current', 'page');
  });

  it('omits a whitespace-only buyer and preserves a non-blank buyer exactly', async () => {
    const user = userEvent.setup();
    const bodies: string[] = [];
    const fetchMock = vi.fn((path: string, init?: RequestInit) => {
      if (path === '/api/tenders' && init?.method === 'POST') {
        bodies.push(String(init.body));
        return Promise.resolve(Response.json(tender, { status: 201 }));
      }
      return Promise.resolve(
        path === `/api/tenders/${tender.id}` ? Response.json(tender) : Response.json([]),
      );
    });
    vi.stubGlobal('fetch', fetchMock);
    renderApp();
    await screen.findByRole('heading', { name: 'No tenders yet' });
    await user.click(screen.getAllByRole('button', { name: 'New tender' })[0]);
    await user.type(screen.getByLabelText('Title'), 'Bridge repair');
    await user.type(screen.getByLabelText('Buyer (optional)'), '   ');
    await user.click(screen.getByRole('button', { name: 'Create tender' }));
    await screen.findByRole('navigation', { name: 'Tender workspace' });
    expect(bodies[0]).toBe(JSON.stringify({ title: 'Bridge repair' }));

    await user.click(screen.getAllByRole('link', { name: 'Tenders' })[0]);
    await screen.findByRole('heading', { name: 'No tenders yet' });
    await user.click(screen.getAllByRole('button', { name: 'New tender' })[0]);
    await user.type(screen.getByLabelText('Title'), 'Bridge repair');
    await user.type(screen.getByLabelText('Buyer (optional)'), '  City Works  ');
    await user.click(screen.getByRole('button', { name: 'Create tender' }));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1]).toBe(JSON.stringify({ title: 'Bridge repair', buyer: '  City Works  ' }));
  });

  it('clears form values and server errors when a closed dialog is reopened', async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(Response.json([]))
        .mockResolvedValueOnce(
          new Response(
            JSON.stringify({ error: { code: 'validation_error', message: 'Request is invalid' } }),
            { status: 422 },
          ),
        ),
    );
    renderApp();
    await screen.findByRole('heading', { name: 'No tenders yet' });
    await user.click(screen.getAllByRole('button', { name: 'New tender' })[0]);
    await user.type(screen.getByLabelText('Title'), 'Bridge repair');
    await user.type(screen.getByLabelText('Buyer (optional)'), 'City Works');
    await user.click(screen.getByRole('button', { name: 'Create tender' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    await user.click(screen.getAllByRole('button', { name: 'New tender' })[0]);
    expect(screen.getByLabelText('Title')).toHaveValue('');
    expect(screen.getByLabelText('Buyer (optional)')).toHaveValue('');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    await user.type(screen.getByLabelText('Title'), 'Draft');
    await user.keyboard('{Escape}');
    await user.click(screen.getAllByRole('button', { name: 'New tender' })[0]);
    expect(screen.getByLabelText('Title')).toHaveValue('');
  });

  it('fetches direct workspace routes and renders the Documents workspace', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) =>
        String(input) === `/api/tenders/${tender.id}`
          ? Promise.resolve(Response.json(tender))
          : Promise.resolve(Response.json([])),
      ),
    );
    renderApp(`/tenders/${tender.id}/documents`);
    expect(await screen.findByText('No documents registered')).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith(`/api/tenders/${tender.id}`, expect.anything());
    expect(
      vi.mocked(fetch).mock.calls.filter(([path]) => path === `/api/tenders/${tender.id}`),
    ).toHaveLength(1);
    expect(screen.getByRole('link', { name: 'Documents' })).toHaveAttribute('aria-current', 'page');
    const breadcrumb = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(breadcrumb).getByRole('link', { name: 'Tenders' })).not.toHaveAttribute(
      'aria-current',
    );
    expect(within(breadcrumb).getByRole('link', { name: tender.title })).toHaveAttribute(
      'href',
      `/tenders/${tender.id}`,
    );
    expect(within(breadcrumb).getByText('Documents')).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('button', { name: /register document/i })).toBeInTheDocument();
  });

  it('keeps the full tender title available in the breadcrumb and shows the current tab', async () => {
    const longTitle =
      'Regional water treatment plant membrane filtration upgrade, intake rehabilitation and associated civil works, phase two';
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) =>
        String(input) === `/api/tenders/${tender.id}`
          ? Promise.resolve(Response.json({ ...tender, title: longTitle }))
          : Promise.resolve(Response.json([])),
      ),
    );
    renderApp(`/tenders/${tender.id}/review`);
    expect(await screen.findByRole('heading', { name: longTitle })).toBeInTheDocument();
    const breadcrumb = screen.getByRole('navigation', { name: 'Breadcrumb' });
    const titleLink = within(breadcrumb).getByRole('link', { name: longTitle });
    expect(titleLink).toHaveAttribute('title', longTitle);
    expect(within(breadcrumb).getByText('Review')).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'Review' })).toHaveAttribute('aria-current', 'page');
  });

  it.each([`/tenders/${tender.id.toUpperCase()}`, `/tenders/${tender.id.toUpperCase()}/`])(
    'marks exactly one workspace tab active on %s when response ID casing differs',
    async (path) => {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(tender)));
      renderApp(path);
      const nav = await screen.findByRole('navigation', { name: 'Tender workspace' });
      expect(within(nav).getByRole('link', { name: 'Overview' })).toHaveAttribute(
        'aria-current',
        'page',
      );
      expect(
        within(nav)
          .getAllByRole('link')
          .filter((link) => link.getAttribute('aria-current') === 'page'),
      ).toHaveLength(1);
    },
  );

  it('shows not found for unknown tender IDs', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          new Response(
            JSON.stringify({ error: { code: 'tender_not_found', message: 'Not found' } }),
            { status: 404 },
          ),
        ),
    );
    renderApp('/tenders/22222222-2222-4222-8222-222222222222');
    expect(await screen.findByRole('heading', { name: 'Tender not found' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to Tenders' })).toBeInTheDocument();
    const breadcrumb = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(breadcrumb).getByRole('link', { name: 'Tenders' })).toBeInTheDocument();
    expect(breadcrumb).not.toHaveTextContent('22222222-2222-4222-8222-222222222222');
  });
});
