import { afterEach, expect, it, vi } from 'vitest';
import { getEvidenceExcerpts } from './api';

afterEach(() => vi.unstubAllGlobals());

it('requests excerpt chunks one at a time to stay within the capacity gate', async () => {
  let inFlight = 0;
  let maxInFlight = 0;
  const fetch = vi.fn(async () => {
    maxInFlight = Math.max(maxInFlight, ++inFlight);
    await new Promise((resolve) => setTimeout(resolve, 0));
    inFlight--;
    return Response.json({ items: [], missing_ids: ['x'] });
  });
  vi.stubGlobal('fetch', fetch);
  const ids = Array.from({ length: 250 }, (_, i) => `id-${i}`);
  const result = await getEvidenceExcerpts('t', ids);
  expect(fetch).toHaveBeenCalledTimes(3);
  expect(maxInFlight).toBe(1);
  expect(result.missing_ids).toHaveLength(3);
});
