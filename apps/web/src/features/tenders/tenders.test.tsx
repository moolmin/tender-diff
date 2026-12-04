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
    expect(screen.getByText('Buyer not recorded')).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: tender.id })).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith('/api/tenders?limit=100', expect.anything());
  });

  it.each([99, 100])('requests 100 tenders and reports the cap for %i results', async (count) => {
    const tenders = Array.from({ length: count }, (_, index) => ({ ...tender, id: `id-${index}` }));
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(tenders)));
    renderApp();
    expect((await screen.findAllByRole('link', { name: 'Bridge repair' })).length).toBe(count);
    expect(fetch).toHaveBeenCalledWith('/api/tenders?limit=100', expect.anything());
    const note = screen.queryByText('Showing the 100 most recently created tenders.');
    if (count === 100) expect(note).toBeInTheDocument();
    else expect(note).not.toBeInTheDocument();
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

describe('create and workspace (F2–F6)', () => {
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
        path.startsWith('/api/tenders/') ? Response.json(tender) : Response.json([]),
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
    expect(screen.getByRole('link', { name: 'Documents' })).toHaveAttribute('aria-current', 'page');
    const breadcrumb = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(breadcrumb).getByRole('link', { name: 'Tenders' })).not.toHaveAttribute(
      'aria-current',
    );
    expect(screen.getByRole('button', { name: /register document/i })).toBeInTheDocument();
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
  });
});
