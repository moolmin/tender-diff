import { describe, expect, it, vi } from 'vitest';
import { apiFetch, ApiError } from './client';
import { createQueryClient } from './query-client';
import { getTender } from '@/features/tenders/api';

describe('apiFetch', () => {
  it('encodes tender IDs as one path segment', async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json({}));
    vi.stubGlobal('fetch', fetchMock);
    await getTender('part/..');
    expect(fetchMock).toHaveBeenCalledWith('/api/tenders/part%2F..', expect.anything());
  });

  it('parses error envelopes and falls back safely for other bodies', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(
          new Response(
            JSON.stringify({ error: { code: 'validation_error', message: 'Request is invalid' } }),
            { status: 422 },
          ),
        )
        .mockResolvedValueOnce(new Response('oops', { status: 500 })),
    );
    await expect(apiFetch('/api/test')).rejects.toMatchObject({
      status: 422,
      code: 'validation_error',
      message: 'Request is invalid',
    });
    await expect(apiFetch('/api/test')).rejects.toMatchObject({
      status: 500,
      code: 'http_error',
      message: 'The request was rejected.',
    });
  });

  it('normalizes network failures', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
    await expect(apiFetch('/api/test')).rejects.toMatchObject({ status: 0, code: 'network_error' });
  });
});

describe('query retry policy', () => {
  it.each(['network_error', 'persistence_unavailable'])('retries %s once', async (code) => {
    const client = createQueryClient();
    const fn = vi
      .fn()
      .mockRejectedValue(new ApiError(code === 'network_error' ? 0 : 503, code, 'failed'));
    await expect(client.fetchQuery({ queryKey: ['retry'], queryFn: fn })).rejects.toBeInstanceOf(
      ApiError,
    );
    expect(fn).toHaveBeenCalledTimes(2);
  });

  it.each(['tender_not_found', 'validation_error', 'processing_capacity_exhausted'])(
    'does not retry %s',
    async (code) => {
      const client = createQueryClient();
      const fn = vi.fn().mockRejectedValue(new ApiError(422, code, 'failed'));
      await expect(
        client.fetchQuery({ queryKey: ['no-retry'], queryFn: fn }),
      ).rejects.toBeInstanceOf(ApiError);
      expect(fn).toHaveBeenCalledTimes(1);
    },
  );

  it('never retries mutations', async () => {
    const client = createQueryClient();
    const fn = vi.fn().mockRejectedValue(new Error('failed'));
    await expect(
      client.getMutationCache().build(client, { mutationFn: fn }).execute(undefined),
    ).rejects.toThrow();
    expect(fn).toHaveBeenCalledTimes(1);
  });
});
