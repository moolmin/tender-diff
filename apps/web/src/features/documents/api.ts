import { useInfiniteQuery, useIsMutating } from '@tanstack/react-query';
import { apiFetch, apiFetchWithStatus, nextPageOffset, tenderPath } from '@/lib/api/client';
import { demoDocumentUrl } from '@/lib/demo-document-url';
import type {
  DocumentResponse,
  ExtractionArtifact,
  ExtractionRunResponse,
  ParseRunResponse,
  ParsedDocumentArtifact,
} from './types';

export const documentKeys = {
  list: (tenderId: string) => ['tenders', tenderId, 'documents'] as const,
  parseRuns: (documentId: string) => ['documents', documentId, 'parse-runs'] as const,
  extractionRuns: (documentId: string) => ['documents', documentId, 'extraction-runs'] as const,
  artifact: (runId: string) => ['extraction-runs', runId, 'artifact'] as const,
  operation: (tenderId: string) => ['document-operation', tenderId] as const,
};

export function documentContentUrl(documentId: string, page?: number) {
  if (import.meta.env.VITE_APP_MODE === 'demo') return demoDocumentUrl(documentId, page);
  return `/api/documents/${encodeURIComponent(documentId)}/content${page === undefined ? '' : `#page=${page}`}`;
}

export const listDocuments = (tenderId: string, offset = 0) =>
  apiFetch<DocumentResponse[]>(`${tenderPath(tenderId)}/documents?limit=100&offset=${offset}`);

export const listParseRuns = (documentId: string, offset = 0) =>
  apiFetch<ParseRunResponse[]>(
    `/api/documents/${encodeURIComponent(documentId)}/parse-runs?limit=100&offset=${offset}`,
  );

export const listExtractionRuns = (documentId: string, offset = 0) =>
  apiFetch<ExtractionRunResponse[]>(
    `/api/documents/${encodeURIComponent(documentId)}/extraction-runs?limit=100&offset=${offset}`,
  );

export async function registerDocument(
  tenderId: string,
  file: File,
  kind: 'original' | 'amendment',
  amendmentOrder: string,
  publishedAt: string,
) {
  const body = new FormData();
  body.set('file', file);
  body.set('kind', kind);
  if (kind === 'amendment' && amendmentOrder) body.set('amendment_order', amendmentOrder);
  if (publishedAt) body.set('published_at', publishedAt);
  return apiFetchWithStatus<DocumentResponse>(`${tenderPath(tenderId)}/documents`, {
    method: 'POST',
    body,
  });
}

export const runParsing = (documentId: string) =>
  apiFetch<ParseRunResponse>(`/api/documents/${encodeURIComponent(documentId)}/parse-runs`, {
    method: 'POST',
  });

export const runExtraction = (documentId: string) =>
  apiFetchWithStatus<ExtractionRunResponse>(
    `/api/documents/${encodeURIComponent(documentId)}/extraction-runs`,
    { method: 'POST' },
  );

export const loadExtractionArtifact = (runId: string) =>
  apiFetch<ExtractionArtifact>(`/api/extraction-runs/${encodeURIComponent(runId)}/artifact`);

export const loadParseArtifact = (runId: string) =>
  apiFetch<ParsedDocumentArtifact>(`/api/parse-runs/${encodeURIComponent(runId)}/artifact`);

export const confirmAmendmentOrder = (tenderId: string, documentId: string, order: number) =>
  apiFetch<DocumentResponse>(
    `${tenderPath(tenderId)}/documents/${encodeURIComponent(documentId)}/amendment-order`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ amendment_order: order }),
    },
  );

const activeWorkspaces = new Set<string>();

export class WorkspaceBusyError extends Error {
  constructor() {
    super('Another document operation is already running.');
    this.name = 'WorkspaceBusyError';
  }
}

export function acquireWorkspaceOperation(tenderId: string) {
  if (activeWorkspaces.has(tenderId)) throw new WorkspaceBusyError();
  activeWorkspaces.add(tenderId);
  return () => activeWorkspaces.delete(tenderId);
}

/** True while any document operation for this tender is in flight. */
export function useWorkspaceBusy(tenderId: string) {
  return useIsMutating({ mutationKey: documentKeys.operation(tenderId) }) > 0;
}

export const useDocuments = (tenderId: string, options?: { enabled?: boolean }) =>
  useInfiniteQuery({
    queryKey: documentKeys.list(tenderId),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => listDocuments(tenderId, pageParam),
    getNextPageParam: nextPageOffset,
    ...options,
  });

// An undefined document id keeps the query idle until a document is selected.
export const useParseRuns = (documentId: string | undefined) =>
  useInfiniteQuery({
    queryKey: documentKeys.parseRuns(documentId ?? ''),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => listParseRuns(documentId!, pageParam),
    getNextPageParam: nextPageOffset,
    enabled: !!documentId,
  });

export const useExtractionRuns = (documentId: string | undefined) =>
  useInfiniteQuery({
    queryKey: documentKeys.extractionRuns(documentId ?? ''),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => listExtractionRuns(documentId!, pageParam),
    getNextPageParam: nextPageOffset,
    enabled: !!documentId,
  });
