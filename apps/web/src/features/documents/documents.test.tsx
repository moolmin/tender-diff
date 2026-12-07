import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMemoryHistory, createRouter, RouterProvider } from '@tanstack/react-router';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { routeTree } from '@/routeTree.gen';
import { documentContentUrl, documentKeys } from './api';
import artifactFixture from './extraction-artifact.fixture.json';
import type { DocumentResponse, ExtractionRunResponse, ParseRunResponse } from './types';

const tenderId = '11111111-1111-4111-8111-111111111111';
const docA = '22222222-2222-4222-8222-222222222222';
const docB = '33333333-3333-4333-8333-333333333333';
const runId = '44444444-4444-4444-8444-444444444444';
const tender = {
  id: tenderId,
  title: 'Bridge repair',
  buyer: 'City Works',
  created_at: '2026-01-02T03:04:05Z',
};

function document(id = docA, values: Partial<DocumentResponse> = {}): DocumentResponse {
  return {
    id,
    tender_id: tenderId,
    kind: 'original',
    amendment_order: null,
    filename: 'source.pdf',
    content_sha256: 'a'.repeat(64),
    published_at: null,
    ...values,
  };
}

function parseRun(
  id: string,
  outcome: ParseRunResponse['outcome'],
  started: string,
): ParseRunResponse {
  return {
    id,
    source_document_id: docA,
    source_sha256: 'a'.repeat(64),
    outcome,
    parser: 'pymupdf',
    configuration_fingerprint: 'b'.repeat(64),
    artifact_sha256: 'c'.repeat(64),
    artifact_size_bytes: 42,
    started_at: started,
    finished_at: started,
    failure_code: outcome === 'failed' ? 'parser_error' : null,
  };
}

function extractionRun(values: Partial<ExtractionRunResponse> = {}): ExtractionRunResponse {
  return {
    id: runId,
    source_document_id: docA,
    source_sha256: 'a'.repeat(64),
    document_kind: 'original',
    strategy: 'native_pdf',
    outcome: 'success',
    prompt_version: 'v1',
    normalization_version: 'v1',
    requested_model: 'fake',
    returned_model: null,
    started_at: '2026-01-01T00:00:00Z',
    finished_at: '2026-01-01T00:00:01Z',
    duration_seconds: 1,
    input_tokens: null,
    output_tokens: null,
    cached_input_tokens: null,
    reasoning_tokens: null,
    total_tokens: null,
    artifact_available: true,
    artifact_sha256: 'd'.repeat(64),
    artifact_size_bytes: 100,
    failure_code: null,
    failure_stage: null,
    failure_validation_errors: null,
    ...values,
  };
}

function apiError(code: string, status: number, message = code) {
  return new Response(JSON.stringify({ error: { code, message } }), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function resultsPage(parseId: string, eligible: boolean) {
  const inputs = {
    extraction_run_id: runId,
    extraction_artifact_sha256: 'd'.repeat(64),
    document_kind: 'original',
    candidate: { collection: 'requirements', candidate_index: 0, evidence_index: 0 },
    source_document_id: docA,
    source_sha256: 'a'.repeat(64),
    parse_artifact: { run_id: parseId, artifact_sha256: 'c'.repeat(64) },
  };
  return Response.json({
    extraction_run_id: runId,
    parse_run_id: parseId,
    source_document_id: docA,
    document_kind: 'original',
    versions: {
      verification_policy_version: 'v1',
      implementation_version: 'v1',
      acceptance_policy_version: 'v1',
    },
    totals: {
      clues: 1,
      current: eligible ? 0 : 1,
      unordered: 0,
      none: eligible ? 1 : 0,
      reverification_eligible: eligible ? 1 : 0,
    },
    limit: 500,
    offset: 0,
    total_matching: eligible ? 1 : 0,
    items: eligible
      ? [
          {
            candidate: inputs.candidate,
            inputs,
            current_state: 'none',
            current_basis: null,
            current_execution: null,
            reverification_eligible: true,
            reverification_reason: 'not_verified',
            history: {
              total: 0,
              current_version: 0,
              earlier_version: 0,
              unsequenced: 0,
              decisions_on_other_executions: 0,
            },
          },
        ]
      : [],
  });
}

function defaultFetch(options: {
  documents?: DocumentResponse[];
  parseRuns?: Record<string, ParseRunResponse[]>;
  extractionRuns?: Record<string, ExtractionRunResponse[]>;
  onRequest?: (path: string, init?: RequestInit) => Response | Promise<Response> | undefined;
}) {
  return vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    const custom = options.onRequest?.(path, init);
    if (custom) return Promise.resolve(custom);
    if (path === `/api/tenders/${tenderId}`) return Promise.resolve(Response.json(tender));
    if (path.startsWith(`/api/tenders/${tenderId}/documents?limit=100`))
      return Promise.resolve(Response.json(options.documents ?? []));
    if (path.startsWith(`/api/documents/${docA}/parse-runs`))
      return Promise.resolve(Response.json(options.parseRuns?.[docA] ?? []));
    if (path.startsWith(`/api/documents/${docB}/parse-runs`))
      return Promise.resolve(Response.json(options.parseRuns?.[docB] ?? []));
    if (path.startsWith(`/api/documents/${docA}/extraction-runs`))
      return Promise.resolve(Response.json(options.extractionRuns?.[docA] ?? []));
    if (path.startsWith(`/api/documents/${docB}/extraction-runs`))
      return Promise.resolve(Response.json(options.extractionRuns?.[docB] ?? []));
    if (path === `/api/documents/${docA}` || path === `/api/documents/${docB}`)
      return Promise.resolve(
        Response.json(
          options.documents?.find((item) => item.id === path.split('/')[3]) ??
            document(path.split('/')[3]),
        ),
      );
    throw new Error(`Unexpected request: ${path}`);
  });
}

function renderApp(path: string, fetchMock = defaultFetch({})) {
  vi.stubGlobal('fetch', fetchMock);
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
  return { client, router, fetchMock };
}

function docsPath(documentId?: string) {
  return `/tenders/${tenderId}/documents${documentId ? `?document=${documentId}` : ''}`;
}

function setSelectedFile(input: HTMLElement, file: File) {
  Object.defineProperty(input, 'files', { configurable: true, value: [file] });
  fireEvent.change(input);
}

async function openRegistration(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByRole('heading', { name: 'Source documents' });
  if (!screen.queryByLabelText('PDF file'))
    await user.click(screen.getByRole('button', { name: 'Register document' }));
}

async function chooseAmendment(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('combobox', { name: 'Document kind' }));
  await user.click(await screen.findByRole('option', { name: 'Amendment' }));
}

async function pickPublishedDay(user: ReturnType<typeof userEvent.setup>, day: number) {
  await user.click(screen.getByLabelText('Published date (optional)'));
  const grid = await screen.findByRole('grid');
  const button = within(grid)
    .getAllByRole('button')
    .find((candidate) => candidate.textContent === String(day));
  await user.click(button!);
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe('Documents workspace', () => {
  it('shows registration as read-only in demo mode on the Documents screen', async () => {
    vi.stubEnv('VITE_APP_MODE', 'demo');
    const { primaryDemoTender } = await import('@/demo/replay');
    renderApp(`/tenders/${primaryDemoTender!.tender_id}/documents`);
    expect(await screen.findByRole('heading', { name: 'Source documents' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Register document' })).toBeDisabled();
  });

  it('loads document pages and marks a full page incomplete', async () => {
    const first = Array.from({ length: 100 }, (_, index) =>
      document(`doc-${index}`, { filename: `source-${index}.pdf` }),
    );
    const second = [document('doc-100', { filename: 'source-100.pdf' })];
    const fetchMock = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const path = String(input);
      if (path.includes('/documents?limit=100&offset=0'))
        return Promise.resolve(Response.json(first));
      if (path.includes('/documents?limit=100&offset=100'))
        return Promise.resolve(Response.json(second));
      return Promise.resolve(Response.json([]));
    });
    const user = userEvent.setup();
    renderApp(`/tenders/${tenderId}/documents`, fetchMock);
    expect(await screen.findByText('More documents may exist.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Load more' }));
    expect(await screen.findByText('source-100.pdf')).toBeInTheDocument();
    expect(screen.queryByText('More documents may exist.')).not.toBeInTheDocument();
  });

  it('shows each document’s latest parse and extraction outcome without selecting it', async () => {
    renderApp(
      docsPath(),
      defaultFetch({
        documents: [
          document(docA),
          document(docB, { kind: 'amendment', amendment_order: 1, filename: 'amendment.pdf' }),
        ],
        parseRuns: {
          [docA]: [
            parseRun('p1', 'failed', '2026-01-01T00:00:00Z'),
            parseRun('p2', 'success', '2026-01-02T00:00:00Z'),
          ],
        },
        extractionRuns: { [docA]: [extractionRun({ outcome: 'failed' }), extractionRun()] },
      }),
    );
    const rowA = (await screen.findByText('source.pdf')).closest('tr')!;
    const rowB = screen.getByText('amendment.pdf').closest('tr')!;
    // Parse history is oldest first; extraction history is newest first.
    const [, , , parsingA, extractionA] = within(rowA).getAllByRole('cell');
    const [, , , parsingB, extractionB] = within(rowB).getAllByRole('cell');
    await waitFor(() => expect(parsingA).toHaveTextContent('success'));
    await waitFor(() => expect(extractionA).toHaveTextContent('failed'));
    await waitFor(() => expect(parsingB).toHaveTextContent('Not run'));
    expect(extractionB).toHaveTextContent('Not run');
    expect(screen.getByRole('columnheader', { name: 'Parsing' })).toBeInTheDocument();
  });

  it('loads later extraction history when the first run page is full', async () => {
    const first = Array.from({ length: 100 }, (_, index) => extractionRun({ id: `run-${index}` }));
    const second = [extractionRun({ id: 'run-100' })];
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input);
      if (path.includes('/documents?limit=100'))
        return Promise.resolve(Response.json([document()]));
      if (path.includes('/parse-runs?')) return Promise.resolve(Response.json([]));
      if (path.includes('/extraction-runs?limit=100&offset=0'))
        return Promise.resolve(Response.json(first));
      if (path.includes('/extraction-runs?limit=100&offset=100'))
        return Promise.resolve(Response.json(second));
      return Promise.resolve(Response.json({}));
    });
    const user = userEvent.setup();
    renderApp(docsPath(docA), fetchMock);
    expect(await screen.findByText('More extraction runs may exist.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Load more' }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        `/api/documents/${docA}/extraction-runs?limit=100&offset=100`,
        expect.anything(),
      ),
    );
    expect(screen.queryByText('More extraction runs may exist.')).not.toBeInTheDocument();
  });

  it('loads later parse history when the first run page is full', async () => {
    const first = Array.from({ length: 100 }, (_, index) =>
      parseRun(`parse-${index}`, 'success', '2026-01-01T00:00:00Z'),
    );
    const second = [parseRun('parse-100', 'success', '2026-01-02T00:00:00Z')];
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input);
      if (path.includes('/documents?limit=100'))
        return Promise.resolve(Response.json([document()]));
      if (path.includes('/parse-runs?limit=100&offset=0'))
        return Promise.resolve(Response.json(first));
      if (path.includes('/parse-runs?limit=100&offset=100'))
        return Promise.resolve(Response.json(second));
      if (path.includes('/extraction-runs?')) return Promise.resolve(Response.json([]));
      return Promise.resolve(Response.json({}));
    });
    const user = userEvent.setup();
    renderApp(docsPath(docA), fetchMock);
    expect(await screen.findByText('More parsing runs may exist.')).toBeInTheDocument();
    await user.click(
      screen.getByText('More parsing runs may exist.').parentElement!.querySelector('button')!,
    );
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([path]) =>
          String(path).includes('/parse-runs?limit=100&offset=100'),
        ),
      ).toBe(true),
    );
    expect(screen.queryByText('More parsing runs may exist.')).not.toBeInTheDocument();
  });

  it('F-D1 shows loading, empty state, retryable errors, and API-disabled state', async () => {
    let resolve!: (response: Response) => void;
    const delayed = defaultFetch({
      onRequest: (path) =>
        path.includes('/documents?limit=100&offset=0')
          ? new Promise<Response>((done) => {
              resolve = done;
            })
          : undefined,
    });
    renderApp(docsPath(), delayed);
    expect(await screen.findByLabelText('Loading documents')).toBeInTheDocument();
    await act(async () => resolve(Response.json([])));
    expect(
      await screen.findByRole('heading', { name: 'No documents registered' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Register document' })).toBeInTheDocument();

    cleanup();
    let documentsCalls = 0;
    const retryFetch = defaultFetch({
      onRequest: (path) => {
        if (path.includes('/documents?limit=100&offset=0')) {
          documentsCalls += 1;
          return documentsCalls === 1 ? Promise.reject(new Error('offline')) : Response.json([]);
        }
        return undefined;
      },
    });
    const { client } = renderApp(docsPath(), retryFetch);
    await screen.findByRole('heading', { name: 'Documents could not be loaded' });
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await screen.findByRole('heading', { name: 'No documents registered' });
    expect(retryFetch).toHaveBeenCalledTimes(3);
    await client.clear();

    cleanup();
    const disabledFetch = defaultFetch({
      onRequest: (path) =>
        path.includes('/documents?limit=100&offset=0') ? apiError('http_error', 404) : undefined,
    });
    renderApp(docsPath(), disabledFetch);
    expect(await screen.findByText('Document API is not enabled')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
  });

  it('F-D2 posts an original as FormData, selects it, and announces 201 registration', async () => {
    const user = userEvent.setup();
    const uploaded = document(docB, { filename: 'original.pdf' });
    const fetchMock = defaultFetch({
      onRequest: (path, init) => {
        if (path.endsWith('/documents') && init?.method === 'POST')
          return Response.json(uploaded, { status: 201 });
        if (path.includes('/documents?limit=100&offset=0') && init?.method === undefined)
          return Response.json([uploaded]);
        return undefined;
      },
    });
    const { router } = renderApp(docsPath(), fetchMock);
    await openRegistration(user);
    const file = new File(['%PDF-1.4'], 'original.pdf', { type: 'application/pdf' });
    await user.upload(await screen.findByLabelText('PDF file'), file);
    await user.click(await screen.findByRole('button', { name: 'Register document' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Registered');
    await waitFor(() => expect(router.state.location.search).toEqual({ document: docB }));
    const post = fetchMock.mock.calls.find(
      ([path, init]) => String(path).endsWith('/documents') && init?.method === 'POST',
    );
    expect(post).toBeDefined();
    const body = post?.[1]?.body as FormData;
    expect(body.get('file')).toBe(file);
    expect(body.get('kind')).toBe('original');
    expect(post?.[1]?.headers).toEqual({ Accept: 'application/json' });
  });

  it('A4 treats an unreadable upload response as unknown and refreshes document history', async () => {
    let listReads = 0;
    const fetchMock = defaultFetch({
      onRequest: (path, init) => {
        if (path.includes('/documents?limit=100')) {
          listReads++;
          return Response.json([]);
        }
        if (path.endsWith('/documents') && init?.method === 'POST')
          return new Response('{', { status: 201 });
        return undefined;
      },
    });
    const user = userEvent.setup();
    renderApp(docsPath(), fetchMock);
    await openRegistration(user);
    await user.upload(
      await screen.findByLabelText('PDF file'),
      new File(['%PDF-1.4'], 'original.pdf', { type: 'application/pdf' }),
    );
    await user.click(await screen.findByRole('button', { name: 'Register document' }));
    expect(await screen.findByText(/outcome is unknown/)).toBeInTheDocument();
    await waitFor(() => expect(listReads).toBeGreaterThan(1));
    expect(
      fetchMock.mock.calls.filter(
        ([path, init]) => String(path).endsWith('/documents') && init?.method === 'POST',
      ),
    ).toHaveLength(1);
  });

  it('F-D3 registers an amendment with order and publication date and reports 200 reuse', async () => {
    const user = userEvent.setup();
    const reused = document(docB, {
      kind: 'amendment',
      amendment_order: 3,
      filename: 'amendment.pdf',
    });
    const fetchMock = defaultFetch({
      onRequest: (path, init) => {
        if (path.endsWith('/documents') && init?.method === 'POST')
          return Response.json(reused, { status: 200 });
        if (path.includes('/documents?limit=100&offset=0')) return Response.json([reused]);
        return undefined;
      },
    });
    renderApp(docsPath(), fetchMock);
    await openRegistration(user);
    await user.upload(
      await screen.findByLabelText('PDF file'),
      new File(['pdf'], 'amendment.pdf', { type: 'application/pdf' }),
    );
    await chooseAmendment(user);
    await user.type(screen.getByLabelText('Amendment order (optional)'), '3');
    await pickPublishedDay(user, 15);
    await user.click(await screen.findByRole('button', { name: 'Register document' }));
    expect(
      await screen.findByText('Already registered — existing document reused'),
    ).toBeInTheDocument();
    const post = fetchMock.mock.calls.find(
      ([path, init]) => String(path).endsWith('/documents') && init?.method === 'POST',
    );
    const body = post?.[1]?.body as FormData;
    expect(body.get('kind')).toBe('amendment');
    expect(body.get('amendment_order')).toBe('3');
    const today = new Date();
    expect(body.get('published_at')).toBe(
      `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-15`,
    );
  });

  it('R1 clears registration fields after success and requires a new file before another POST', async () => {
    const user = userEvent.setup();
    const uploaded = document(docB, {
      kind: 'amendment',
      amendment_order: 3,
      published_at: '2026-04-05',
      filename: 'amendment.pdf',
    });
    let posts = 0;
    const fetchMock = defaultFetch({
      onRequest: (path, init) => {
        if (path.endsWith('/documents') && init?.method === 'POST') {
          posts += 1;
          return Response.json(uploaded, { status: 201 });
        }
        if (path.includes('/documents?limit=100&offset=0')) return Response.json([uploaded]);
        return undefined;
      },
    });
    renderApp(docsPath(), fetchMock);
    await openRegistration(user);
    await user.upload(
      await screen.findByLabelText('PDF file'),
      new File(['pdf'], 'amendment.pdf', { type: 'application/pdf' }),
    );
    await chooseAmendment(user);
    await user.type(screen.getByLabelText('Amendment order (optional)'), '3');
    await pickPublishedDay(user, 15);
    await user.click(screen.getByRole('button', { name: 'Register document' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Registered');
    expect(screen.queryByLabelText('PDF file')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Register document' }));
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    await chooseAmendment(user);
    expect(screen.getByLabelText('Amendment order (optional)')).toHaveValue('');
    expect(screen.getByLabelText('Published date (optional)')).toHaveTextContent('Select date');
    expect(screen.getByLabelText('PDF file')).toHaveValue('');
    await user.click(screen.getByRole('button', { name: 'Register document' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a PDF file');
    expect(posts).toBe(1);
  });

  it('R1 jumps the published date picker to an earlier month and year', async () => {
    const user = userEvent.setup();
    renderApp(docsPath(), defaultFetch({ documents: [document(docA)] }));
    await openRegistration(user);
    await user.click(screen.getByLabelText('Published date (optional)'));
    await user.selectOptions(await screen.findByLabelText('Choose the Year'), '2019');
    await user.selectOptions(screen.getByLabelText('Choose the Month'), 'March');
    const button = within(screen.getByRole('grid'))
      .getAllByRole('button')
      .find((candidate) => candidate.textContent === '5');
    await user.click(button!);
    expect(screen.getByLabelText('Published date (optional)')).toHaveTextContent(
      new Date(2019, 2, 5).toLocaleDateString(undefined, { dateStyle: 'medium' }),
    );
  });

  it('R3 does not expose the tender UUID from the registration form', async () => {
    const user = userEvent.setup();
    renderApp(docsPath());
    await openRegistration(user);
    const form = screen.getByRole('heading', { name: 'Register document' });
    expect(form.closest('form')).not.toHaveTextContent(tenderId);
  });

  it('R6 opens registration in a dialog and returns focus to the trigger', async () => {
    const user = userEvent.setup();
    renderApp(docsPath(docA), defaultFetch({ documents: [document()] }));
    const heading = await screen.findByRole('heading', { name: 'Source documents' });
    const trigger = screen.getByRole('button', { name: 'Register document' });
    expect(
      heading.compareDocumentPosition(trigger) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    await user.click(trigger);
    expect(screen.getByRole('dialog', { name: 'Register document' })).toBeInTheDocument();
    expect(screen.getByLabelText('PDF file')).toHaveFocus();
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it('R7 uses canonical Tailwind minimum widths for document history tables', async () => {
    renderApp(
      docsPath(docA),
      defaultFetch({
        documents: [document()],
        parseRuns: { [docA]: [parseRun('p', 'success', '2026-01-01')] },
        extractionRuns: { [docA]: [extractionRun()] },
      }),
    );
    await waitFor(() => expect(screen.getAllByRole('table')).toHaveLength(3));
    const tables = screen.getAllByRole('table');
    expect(tables.map((table) => table.className)).toEqual(
      expect.arrayContaining([
        expect.stringContaining('min-w-240'),
        expect.stringContaining('min-w-175'),
        expect.stringContaining('min-w-210'),
      ]),
    );
  });

  it.each(['missing', 'non-PDF', 'oversized', 'invalid order'])(
    'F-D4 rejects %s without a request',
    async (invalidCase) => {
      const user = userEvent.setup();
      const fetchMock = defaultFetch({});
      renderApp(docsPath(), fetchMock);
      await openRegistration(user);
      const fileInput = await screen.findByLabelText('PDF file');
      if (invalidCase === 'non-PDF')
        setSelectedFile(fileInput, new File(['x'], 'notes.txt', { type: 'text/plain' }));
      if (invalidCase === 'oversized')
        setSelectedFile(
          fileInput,
          new File([new Uint8Array(25 * 1024 * 1024 + 1)], 'large.pdf', {
            type: 'application/pdf',
          }),
        );
      if (invalidCase === 'invalid order') {
        setSelectedFile(fileInput, new File(['pdf'], 'amendment.pdf', { type: 'application/pdf' }));
        await chooseAmendment(user);
        await user.type(screen.getByLabelText('Amendment order (optional)'), '1.5');
      }
      await user.click(await screen.findByRole('button', { name: 'Register document' }));
      const expected = invalidCase === 'oversized' ? '25 MiB or smaller' : 'Choose a PDF file';
      if (invalidCase === 'invalid order')
        expect(screen.getByRole('alert')).toHaveTextContent('positive integer');
      else expect(screen.getByRole('alert')).toHaveTextContent(expected);
      expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(0);
    },
  );

  it.each([
    ['document_conflict', 409, 'conflicts with an existing tender document'],
    ['file_too_large', 413, 'exceeds the 25 MiB file limit'],
    ['unsupported_file_type', 415, 'Only PDF documents are supported'],
    ['invalid_pdf', 422, 'PDF or its metadata is invalid'],
  ])('F-D5 maps server %s and keeps registration form open', async (code, status, message) => {
    const user = userEvent.setup();
    const fetchMock = defaultFetch({
      onRequest: (path, init) =>
        path.endsWith('/documents') && init?.method === 'POST' ? apiError(code, status) : undefined,
    });
    renderApp(docsPath(), fetchMock);
    await openRegistration(user);
    await user.upload(
      await screen.findByLabelText('PDF file'),
      new File(['pdf'], 'source.pdf', { type: 'application/pdf' }),
    );
    await user.click(await screen.findByRole('button', { name: 'Register document' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.getByRole('dialog', { name: 'Register document' })).toBeInTheDocument();
  });

  it('F-D6 guards double-submit while the upload response is pending', async () => {
    const user = userEvent.setup();
    let resolve!: (response: Response) => void;
    const fetchMock = defaultFetch({
      onRequest: (path, init) =>
        path.endsWith('/documents') && init?.method === 'POST'
          ? new Promise<Response>((done) => {
              resolve = done;
            })
          : undefined,
    });
    renderApp(docsPath(), fetchMock);
    await openRegistration(user);
    await user.upload(
      await screen.findByLabelText('PDF file'),
      new File(['pdf'], 'source.pdf', { type: 'application/pdf' }),
    );
    const form = screen.getByRole('button', { name: 'Register document' }).closest('form')!;
    act(() => {
      fireEvent.submit(form);
      fireEvent.submit(form);
    });
    expect(await screen.findByRole('button', { name: 'Registering…' })).toBeDisabled();
    expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1);
    await act(async () => resolve(Response.json(document(docB), { status: 201 })));
  });

  it('processes a new document: parse, extract, then verify every clue', async () => {
    const posts: string[] = [];
    const verificationInputs: unknown[] = [];
    const fetchMock = defaultFetch({
      documents: [document()],
      onRequest: (path, init) => {
        if (init?.method === 'POST')
          posts.push(path.replace(/\/api\/(tenders|documents)\/[^/]+/, ''));
        if (path.endsWith('/verification-executions') && init?.method === 'POST')
          verificationInputs.push(JSON.parse(String(init.body)).inputs);
        if (path.endsWith('/parse-runs') && init?.method === 'POST')
          return Response.json(parseRun('p-new', 'success', '2026-01-01'), { status: 201 });
        if (path.endsWith('/extraction-runs') && init?.method === 'POST')
          return Response.json(extractionRun(), { status: 201 });
        if (path.endsWith('/artifact')) return Response.json(artifactFixture);
        if (path.includes('/verification-results?')) return resultsPage('p-new', true);
        if (path.includes('/verification-executions?'))
          throw new Error('History must not be listed');
        if (path.endsWith('/verification-executions'))
          return Response.json({ id: 'exec' }, { status: 201 });
      },
    });
    renderApp(docsPath(docA), fetchMock);
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Process document' }));
    expect(await screen.findByText(/Document processed\. 1 clue verified/)).toBeInTheDocument();
    expect(posts).toEqual(['/parse-runs', '/extraction-runs', '/verification-executions']);
    expect(verificationInputs).toEqual([
      {
        extraction_run_id: runId,
        extraction_artifact_sha256: 'd'.repeat(64),
        document_kind: 'original',
        candidate: { collection: 'requirements', candidate_index: 0, evidence_index: 0 },
        source_document_id: docA,
        source_sha256: 'a'.repeat(64),
        parse_artifact: { run_id: 'p-new', artifact_sha256: 'c'.repeat(64) },
      },
    ]);
    expect(screen.getByRole('link', { name: 'Review results' })).toHaveAttribute(
      'href',
      expect.stringContaining(`run=${runId}`),
    );
  });

  it('resumes processing without re-running extraction or re-verifying clues', async () => {
    let posts = 0;
    const parsed = parseRun('p-old', 'success', '2026-01-01');
    const fetchMock = defaultFetch({
      documents: [document()],
      parseRuns: { [docA]: [parsed] },
      extractionRuns: { [docA]: [extractionRun()] },
      onRequest: (path, init) => {
        if (init?.method === 'POST') posts += 1;
        if (path.endsWith('/artifact')) return Response.json(artifactFixture);
        if (path.includes('/verification-results?')) return resultsPage('p-old', false);
        if (path.includes('/verification-executions?'))
          throw new Error('History must not be listed');
      },
    });
    renderApp(docsPath(docA), fetchMock);
    const user = userEvent.setup();
    const button = await screen.findByRole('button', { name: 'Process document' });
    await screen.findByText('pymupdf');
    await user.click(button);
    expect(await screen.findByText(/Document processed\. 0 clues verified/)).toBeInTheDocument();
    expect(posts).toBe(0);
  });

  it('F-D7 presents ascending parse history newest first and treats failed as a recorded run', async () => {
    const oldRun = parseRun('old-run', 'failed', '2026-01-01T00:00:00Z');
    const newRun = parseRun('new-run', 'partial', '2026-02-01T00:00:00Z');
    const fetchMock = defaultFetch({
      documents: [document()],
      parseRuns: { [docA]: [oldRun, newRun] },
    });
    const { client } = renderApp(docsPath(docA), fetchMock);
    await screen.findByRole('heading', { name: 'Parsing' });
    const detail = screen.getByRole('region', { name: /Document details/ });
    await within(detail).findByText('parser_error');
    const parseTable = within(detail).getAllByRole('table')[0];
    const cells = within(parseTable)
      .getAllByRole('row')
      .slice(1)
      .map((row) => within(row).getAllByRole('cell')[0].textContent);
    expect(cells[0]).toContain('partial');
    expect(cells[0]).toContain('Latest');
    expect(cells[1]).toContain('failed');
    const failureCells = within(parseTable)
      .getAllByRole('row')
      .slice(1)
      .map((row) => within(row).getAllByRole('cell')[3].textContent);
    expect(failureCells[1]).toContain('parser_error');
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Run parsing' }));
    await waitFor(() =>
      expect(invalidate).toHaveBeenCalledWith({ queryKey: documentKeys.parseRuns(docA) }),
    );
    expect(invalidate).toHaveBeenCalledTimes(1);
  });

  it('F-D8 persists extraction-disabled state after the 503 and does not retry automatically', async () => {
    const user = userEvent.setup();
    let posts = 0;
    const fetchMock = defaultFetch({
      documents: [document()],
      onRequest: (path, init) => {
        if (path.endsWith('/extraction-runs') && init?.method === 'POST') {
          posts += 1;
          return apiError('extraction_disabled', 503);
        }
        return undefined;
      },
    });
    renderApp(docsPath(docA), fetchMock);
    await user.click(await screen.findByRole('button', { name: 'Run extraction' }));
    expect(
      await screen.findByText(
        'Extraction is disabled on this server. It can be enabled in server configuration.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Run extraction' })).toBeDisabled();
    expect(posts).toBe(1);
  });

  it('A4 treats an unreadable extraction response as unknown and refreshes run history', async () => {
    let historyReads = 0;
    const fetchMock = defaultFetch({
      documents: [document()],
      onRequest: (path, init) => {
        if (path.includes('/extraction-runs?limit=100')) {
          historyReads++;
          return Response.json([]);
        }
        if (path.endsWith('/extraction-runs') && init?.method === 'POST')
          return new Response('{', { status: 201 });
        return undefined;
      },
    });
    const user = userEvent.setup();
    renderApp(docsPath(docA), fetchMock);
    await user.click(await screen.findByRole('button', { name: 'Run extraction' }));
    expect(await screen.findByText(/outcome is unknown/)).toBeInTheDocument();
    await waitFor(() => expect(historyReads).toBeGreaterThan(1));
    expect(
      fetchMock.mock.calls.filter(
        ([path, init]) => String(path).endsWith('/extraction-runs') && init?.method === 'POST',
      ),
    ).toHaveLength(1);
  });

  it('F-D9 shows capacity messaging without auto-retry and allows a manual retry', async () => {
    const user = userEvent.setup();
    let posts = 0;
    const fetchMock = defaultFetch({
      documents: [document()],
      onRequest: (path, init) => {
        if (path.endsWith('/parse-runs') && init?.method === 'POST') {
          posts += 1;
          return posts === 1
            ? apiError('processing_capacity_exhausted', 503)
            : Response.json(parseRun('new', 'success', '2026-03-01T00:00:00Z'), { status: 201 });
        }
        return undefined;
      },
    });
    renderApp(docsPath(docA), fetchMock);
    const button = await screen.findByRole('button', { name: 'Run parsing' });
    await user.click(button);
    expect(await screen.findByRole('status')).toHaveTextContent(
      'The server is busy with another document operation',
    );
    expect(posts).toBe(1);
    await user.click(screen.getByRole('button', { name: 'Run parsing' }));
    await waitFor(() => expect(posts).toBe(2));
  });

  it('F-D10 reports interrupted outcome and waits for authoritative history refetch before re-enabling', async () => {
    const user = userEvent.setup();
    let historyCalls = 0;
    let resolveHistory!: (response: Response) => void;
    const fetchMock = defaultFetch({
      documents: [document()],
      onRequest: (path, init) => {
        if (path.includes('/parse-runs?limit=100')) {
          historyCalls += 1;
          if (historyCalls === 2)
            return new Promise<Response>((done) => {
              resolveHistory = done;
            });
          return Response.json([]);
        }
        if (path.endsWith('/parse-runs') && init?.method === 'POST')
          return Promise.reject(new Error('offline'));
        return undefined;
      },
    });
    renderApp(docsPath(docA), fetchMock);
    await user.click(await screen.findByRole('button', { name: 'Run parsing' }));
    expect(await screen.findByRole('status')).toHaveTextContent('outcome is unknown');
    expect(screen.getByRole('button', { name: 'Parsing…' })).toBeDisabled();
    await act(async () =>
      resolveHistory(Response.json([parseRun('authoritative', 'failed', '2026-03-01T00:00:00Z')])),
    );
    await waitFor(() => expect(screen.getByRole('button', { name: 'Run parsing' })).toBeEnabled());
    expect(await screen.findByText('parser_error')).toBeInTheDocument();
  });

  it('A4 treats an unreadable parse response as unknown and refreshes parse history', async () => {
    let historyCalls = 0;
    const fetchMock = defaultFetch({
      documents: [document()],
      onRequest: (path, init) => {
        if (path.includes('/parse-runs?limit=100')) {
          historyCalls++;
          return Response.json([]);
        }
        if (path.endsWith('/parse-runs') && init?.method === 'POST')
          return new Response('{', { status: 201 });
        return undefined;
      },
    });
    const user = userEvent.setup();
    renderApp(docsPath(docA), fetchMock);
    await user.click(await screen.findByRole('button', { name: 'Run parsing' }));
    expect(await screen.findByRole('status')).toHaveTextContent('outcome is unknown');
    await waitFor(() => expect(historyCalls).toBeGreaterThan(1));
    expect(
      fetchMock.mock.calls.filter(
        ([path, init]) => String(path).endsWith('/parse-runs') && init?.method === 'POST',
      ),
    ).toHaveLength(1);
  });

  it('F-D11 never shows a late document A response in document B details', async () => {
    const user = userEvent.setup();
    let resolveA!: (response: Response) => void;
    const docs = [
      document(docA),
      document(docB, { kind: 'amendment', amendment_order: 1, filename: 'second.pdf' }),
    ];
    const fetchMock = defaultFetch({
      documents: docs,
      onRequest: (path) => {
        if (path === `/api/documents/${docA}/parse-runs?limit=100&offset=0`)
          return new Promise<Response>((done) => {
            resolveA = done;
          });
        if (path === `/api/documents/${docA}/extraction-runs?limit=100&offset=0`)
          return new Promise<Response>(() => {});
        if (path === `/api/documents/${docB}/parse-runs?limit=100&offset=0`)
          return Response.json([]);
        if (path === `/api/documents/${docB}/extraction-runs?limit=100&offset=0`)
          return Response.json([]);
        return undefined;
      },
    });
    renderApp(docsPath(docA), fetchMock);
    await screen.findByRole('heading', { name: 'Parsing' });
    await user.click(await screen.findByRole('button', { name: /Amendment 1.*second\.pdf/ }));
    await screen.findByRole('heading', { name: 'second.pdf' });
    await act(async () =>
      resolveA(Response.json([parseRun('late-A-only', 'failed', '2026-01-01T00:00:00Z')])),
    );
    expect(screen.queryByText('late-A-only')).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'second.pdf' })).toBeInTheDocument();
  });

  it('F-D12 serializes upload, processing, and artifact loads across selected documents', async () => {
    const user = userEvent.setup();
    let resolveParse!: (response: Response) => void;
    const docs = [
      document(docA),
      document(docB, { kind: 'amendment', amendment_order: 1, filename: 'second.pdf' }),
    ];
    const fetchMock = defaultFetch({
      documents: docs,
      extractionRuns: { [docB]: [extractionRun({ source_document_id: docB })] },
      onRequest: (path, init) => {
        if (path.endsWith('/parse-runs') && init?.method === 'POST')
          return new Promise<Response>((done) => {
            resolveParse = done;
          });
        return undefined;
      },
    });
    renderApp(docsPath(docA), fetchMock);
    await user.click(await screen.findByRole('button', { name: 'Run parsing' }));
    await user.click(await screen.findByRole('button', { name: /Amendment 1.*second\.pdf/ }));
    expect(await screen.findByRole('heading', { name: 'second.pdf' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Run parsing' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Run extraction' })).toBeDisabled();
    expect(
      screen.getByText('Another document operation is running. Processing actions are paused.'),
    ).toBeInTheDocument();
    const artifactButton = await screen.findByRole('button', { name: 'View candidates' });
    expect(artifactButton).toBeDisabled();
    await openRegistration(user);
    await user.upload(
      screen.getByLabelText('PDF file'),
      new File(['x'], 'x.pdf', { type: 'application/pdf' }),
    );
    expect(screen.getByRole('button', { name: 'Register document' })).toBeDisabled();
    expect(fetchMock.mock.calls.some(([path]) => String(path).endsWith('/artifact'))).toBe(false);
    await act(async () =>
      resolveParse(
        Response.json(parseRun('done', 'success', '2026-03-01T00:00:00Z'), { status: 201 }),
      ),
    );
  });

  it('F-D13 labels candidates unverified and renders the real artifact values verbatim', async () => {
    const user = userEvent.setup();
    const fetchMock = defaultFetch({
      documents: [document()],
      extractionRuns: { [docA]: [extractionRun()] },
      onRequest: (path) =>
        path.endsWith('/artifact') ? Response.json(artifactFixture) : undefined,
    });
    renderApp(docsPath(docA), fetchMock);
    await user.click(await screen.findByRole('button', { name: 'View candidates' }));
    expect(screen.getByRole('button', { name: 'Showing candidates' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(
      await screen.findByRole('heading', { name: 'Extracted candidates — unverified' }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/not verified, not reviewed, and are not tender state/),
    ).toBeInTheDocument();
    expect(screen.getByText(`Run ${runId} · 2026-01-01T00:00:00Z`)).toBeInTheDocument();
    expect(screen.getByText('1,250,000.00')).toBeInTheDocument();
    expect(screen.getByText(/Page 1 · “Bid amount: 1,250,000.00”/)).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([path]) => String(path).endsWith('/artifact'))).toBe(true);
  });

  it('F-D14 opens the native PDF URL in a protected new tab and builds optional page fragments', async () => {
    const fetchMock = defaultFetch({ documents: [document()] });
    renderApp(docsPath(docA), fetchMock);
    const link = await screen.findByRole('link', {
      name: 'Open source PDF (opens in a new tab)',
    });
    expect(link).toHaveAttribute('href', `/api/documents/${docA}/content`);
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    expect(
      screen.getByText(/If the server cannot verify or serve it.*retry later from here/),
    ).toBeInTheDocument();
    expect(documentContentUrl(docA, 8)).toBe(`/api/documents/${docA}/content#page=8`);
  });

  it('F-D15 confirms amendment order in two steps and maps conflicts', async () => {
    const user = userEvent.setup();
    const amendment = document(docB, {
      kind: 'amendment',
      amendment_order: null,
      filename: 'amendment.pdf',
    });
    const fetchMock = defaultFetch({
      documents: [amendment],
      onRequest: (path, init) => {
        if (path.endsWith('/amendment-order') && init?.method === 'PUT')
          return Response.json({ ...amendment, amendment_order: 2 });
        return undefined;
      },
    });
    const { client } = renderApp(docsPath(docB), fetchMock);
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    await screen.findByRole('heading', { name: 'Confirm amendment order' });
    await user.type(screen.getByLabelText('Amendment order'), '2');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(screen.getByLabelText('Amendment order')).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Amendment order'), { target: { value: '9' } });
    expect(screen.getByText(/Confirm order 2\./)).toBeInTheDocument();
    expect(screen.getAllByText(/permanent and cannot be changed through TenderDiff/)).toHaveLength(
      2,
    );
    await user.click(screen.getByRole('button', { name: 'Confirm permanent order' }));
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([path, init]) => String(path).endsWith('/amendment-order') && init?.method === 'PUT',
        ),
      ).toBe(true),
    );
    const put = fetchMock.mock.calls.find(
      ([path, init]) => String(path).endsWith('/amendment-order') && init?.method === 'PUT',
    );
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({ amendment_order: 2 });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: documentKeys.list(tenderId) });
  });

  it('A4 treats an unreadable order response as unknown and refreshes documents', async () => {
    let listReads = 0;
    const amendment = document(docB, { kind: 'amendment', amendment_order: null });
    const fetchMock = defaultFetch({
      documents: [amendment],
      onRequest: (path, init) => {
        if (path.includes('/documents?limit=100')) {
          listReads++;
          return Response.json([amendment]);
        }
        if (path.endsWith('/amendment-order') && init?.method === 'PUT')
          return new Response('{', { status: 200 });
        return undefined;
      },
    });
    const user = userEvent.setup();
    renderApp(docsPath(docB), fetchMock);
    await screen.findByRole('heading', { name: 'Confirm amendment order' });
    await user.type(screen.getByLabelText('Amendment order'), '2');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await user.click(screen.getByRole('button', { name: 'Confirm permanent order' }));
    expect(await screen.findByText(/outcome is unknown/)).toBeInTheDocument();
    await waitFor(() => expect(listReads).toBeGreaterThan(1));
    expect(
      fetchMock.mock.calls.filter(
        ([path, init]) => String(path).endsWith('/amendment-order') && init?.method === 'PUT',
      ),
    ).toHaveLength(1);
  });

  it.each([
    ['amendment_order_already_confirmed', 'already confirmed'],
    ['amendment_order_precedes_applied_history', 'must follow applied amendment history'],
    ['amendment_order_taken', 'already uses this order'],
    ['document_not_amendment', 'Only an amendment can receive an order'],
  ])('F-D15 maps amendment-order conflict %s', async (code, message) => {
    const user = userEvent.setup();
    const amendment = document(docB, {
      kind: 'amendment',
      amendment_order: null,
      filename: 'amendment.pdf',
    });
    const fetchMock = defaultFetch({
      documents: [amendment],
      onRequest: (path, init) =>
        path.endsWith('/amendment-order') && init?.method === 'PUT'
          ? apiError(code, 409)
          : undefined,
    });
    renderApp(docsPath(docB), fetchMock);
    await screen.findByRole('heading', { name: 'Confirm amendment order' });
    await user.type(screen.getByLabelText('Amendment order'), '2');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await user.click(screen.getByRole('button', { name: 'Confirm permanent order' }));
    expect(await screen.findByRole('status')).toHaveTextContent(message);
  });
});
