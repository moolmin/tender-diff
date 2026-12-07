import snapshot from './snapshot.json';
import { ApiError } from '@/lib/api/client';
import { setDemoDocumentUrls } from '@/lib/demo-document-url';

export const primaryDemoTender = snapshot.provenance.tenders.find((tender) => tender.primary);

// Source links need file URLs; browsers block navigation to inlined data URLs.
const assets = import.meta.glob('./documents/*.pdf', {
  query: '?url&no-inline',
  import: 'default',
  eager: true,
}) as Record<string, string>;
setDemoDocumentUrls(
  Object.fromEntries(
    Object.entries(snapshot.documents).flatMap(([id, path]) => {
      const url = assets[`./${path}`];
      return url ? [[id, url]] : [];
    }),
  ),
);

function normalizeUrl(url: string) {
  const parsed = new URL(url, 'http://demo.invalid');
  const pairs = [...parsed.searchParams.entries()].sort(([a, av], [b, bv]) =>
    a === b ? (av < bv ? -1 : av > bv ? 1 : 0) : a < b ? -1 : 1,
  );
  const query = new URLSearchParams(pairs).toString();
  return parsed.pathname + (query ? `?${query}` : '');
}

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value && typeof value === 'object')
    return `{${Object.entries(value)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([key, item]) => `${JSON.stringify(key)}:${canonical(item)}`)
      .join(',')}}`;
  return JSON.stringify(value);
}

const missing = () =>
  new ApiError(404, 'demo_snapshot_missing', 'This data is not included in the demo.');

export function replay<T>(path: string, init: RequestInit = {}): { status: number; data: T } {
  const method = (init.method ?? 'GET').toUpperCase();
  const url = normalizeUrl(path);
  let body: unknown;
  if (method === 'GET') {
    const parsed = new URL(url, 'http://demo.invalid');
    const ids = parsed.searchParams.getAll('ids');
    if (ids.length && /\/evidence(?:\/excerpts)?$/.test(parsed.pathname)) {
      const excerpts = parsed.pathname.endsWith('/excerpts');
      const records = excerpts ? snapshot.excerpts_by_id : snapshot.evidence_by_id;
      const tenderId = parsed.pathname.split('/')[3];
      if (
        ids.some(
          (id) =>
            !(id in records) ||
            (excerpts
              ? snapshot.excerpts_by_id[id as keyof typeof snapshot.excerpts_by_id].items[0]
                  .evidence.tender_id
              : snapshot.evidence_by_id[id as keyof typeof snapshot.evidence_by_id].evidence[0]
                  .tender_id) !== tenderId,
        )
      )
        throw missing();
      body = excerpts
        ? {
            items: ids.flatMap(
              (id) => (records[id as keyof typeof records] as { items: unknown[] }).items,
            ),
            missing_ids: [],
          }
        : {
            evidence: ids.flatMap(
              (id) => (records[id as keyof typeof records] as { evidence: unknown[] }).evidence,
            ),
            missing_ids: [],
          };
    } else body = snapshot.responses[url as keyof typeof snapshot.responses];
  } else if (method === 'POST' && /^\/api\/tenders\/[^/]+\/analysis$/.test(url)) {
    let request: unknown;
    try {
      request = JSON.parse(String(init.body));
    } catch {
      throw missing();
    }
    body = snapshot.analysis.find(
      (entry) =>
        entry.response.tender_id === url.split('/')[3] &&
        canonical(entry.request) === canonical(request),
    )?.response;
  } else
    throw new ApiError(
      403,
      'demo_read_only',
      'Available when running TenderDiff with its backend.',
    );
  if (body === undefined) throw missing();
  return { status: 200, data: structuredClone(body) as T };
}
