import { describe, expect, it, vi } from 'vitest';
import { apiErrorMessage, apiFetch, apiFetchWithStatus, ApiError } from './client';
import { createQueryClient } from './query-client';
import { getTender } from '@/features/tenders/api';

describe('apiFetch', () => {
  it('surfaces missing demo snapshot data while preserving live fallback copy', () => {
    expect(
      apiErrorMessage(
        new ApiError(404, 'demo_snapshot_missing', 'This data is not included in the demo.'),
        'Current results could not be loaded.',
      ),
    ).toBe('This data is not included in the demo.');
    expect(apiErrorMessage(new Error('offline'), 'Current results could not be loaded.')).toBe(
      'Current results could not be loaded.',
    );
  });

  it('encodes tender IDs as one path segment', async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json({}));
    vi.stubGlobal('fetch', fetchMock);
    await getTender('part/..');
    expect(fetchMock).toHaveBeenCalledWith('/api/tenders/part%2F..', expect.anything());
  });

  it('parses error envelopes and falls back safely for other bodies', async () => {
    const envelope = { error: { code: 'validation_error', message: 'Request is invalid' } };
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(new Response(JSON.stringify(envelope), { status: 422 }))
        .mockResolvedValueOnce(new Response('oops', { status: 500 })),
    );
    await expect(apiFetch('/api/test')).rejects.toMatchObject({
      status: 422,
      code: 'validation_error',
      message: 'Request is invalid',
      body: envelope,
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

  it('rejects unreadable successful JSON bodies', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(new Response(''))
        .mockResolvedValueOnce(new Response('{'))
        .mockResolvedValueOnce({
          ok: true,
          status: 200,
          json: () => Promise.reject(new Error('aborted')),
        }),
    );
    for (let index = 0; index < 3; index += 1)
      await expect(apiFetch('/api/test')).rejects.toMatchObject({
        status: 200,
        code: 'invalid_response',
        message: 'The response body could not be read.',
      });
  });

  it('preserves status with valid JSON success bodies', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ ok: true })));
    await expect(apiFetchWithStatus('/api/test')).resolves.toEqual({
      status: 200,
      data: { ok: true },
    });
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

  it.each([
    'tender_not_found',
    'validation_error',
    'processing_capacity_exhausted',
    'invalid_response',
  ])('does not retry %s', async (code) => {
    const client = createQueryClient();
    const fn = vi.fn().mockRejectedValue(new ApiError(422, code, 'failed'));
    await expect(client.fetchQuery({ queryKey: ['no-retry'], queryFn: fn })).rejects.toBeInstanceOf(
      ApiError,
    );
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it('never retries mutations', async () => {
    const client = createQueryClient();
    const fn = vi.fn().mockRejectedValue(new Error('failed'));
    await expect(
      client.getMutationCache().build(client, { mutationFn: fn }).execute(undefined),
    ).rejects.toThrow();
    expect(fn).toHaveBeenCalledTimes(1);
  });
});
