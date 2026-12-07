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

it('accepts table-cell metadata and rejects malformed coordinates', async () => {
  const item = {
    evidence: { id: 'e', quote: 'quote' },
    filename: 'source.pdf',
    document_kind: 'original',
    amendment_order: null,
    parse_run_id: 'run',
    excerpt: {
      status: 'table_cell_match',
      text: 'before quote after',
      quote_start: 7,
      quote_end: 12,
      truncated_before: false,
      truncated_after: false,
      table_cell: {
        table_index: 0,
        row_index: 1,
        column_index: 2,
        basis: 'relocated',
      },
    },
  };
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ items: [item], missing_ids: [] })),
  );
  await expect(getEvidenceExcerpts('t', ['e'])).resolves.toMatchObject({
    items: [{ excerpt: { table_cell: { row_index: 1 } } }],
  });
  const malformed = structuredClone(item);
  malformed.excerpt.table_cell.row_index = -1;
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ items: [malformed], missing_ids: [] })),
  );
  await expect(getEvidenceExcerpts('t', ['e'])).rejects.toMatchObject({ code: 'invalid_response' });
});
