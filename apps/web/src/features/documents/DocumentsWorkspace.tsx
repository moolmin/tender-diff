import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from '@tanstack/react-router';
import { useState } from 'react';
import { FileText, Upload } from 'lucide-react';
import { ApiError, apiErrorMessage } from '@/lib/api/client';
import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogTrigger } from '@/components/ui/dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { EmptyState, LineageMarker, Note, SectionHeader } from '@/components/workspace';
import { cn } from '@/lib/utils';
import {
  acquireWorkspaceOperation,
  documentKeys,
  registerDocument,
  useDocuments,
  useExtractionRuns,
  useParseRuns,
  useWorkspaceBusy,
} from './api';
import { documentLabel, isInterrupted, isPlaced } from './utils';
import { DocumentDetail } from './DocumentDetail';
import { RegisterDocumentForm } from './RegisterDocumentForm';
import { Outcome } from './RunHistory';

export function DocumentsWorkspace({
  tenderId,
  documentId,
}: {
  tenderId: string;
  documentId?: string;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate({ from: '/tenders/$tenderId/documents' });
  const documents = useDocuments(tenderId);
  const workspaceBusy = useWorkspaceBusy(tenderId);
  const [notice, setNotice] = useState('');
  const [registerOpen, setRegisterOpen] = useState(false);
  const documentItems = documents.data?.pages.flat() ?? [];
  const [extractionDisabled, setExtractionDisabled] = useState(false);

  const upload = useMutation({
    mutationKey: documentKeys.operation(tenderId),
    retry: false,
    mutationFn: async (values: {
      file: File;
      kind: 'original' | 'amendment';
      order: string;
      publishedAt: string;
    }) => {
      const release = acquireWorkspaceOperation(tenderId);
      try {
        return await registerDocument(
          tenderId,
          values.file,
          values.kind,
          values.order,
          values.publishedAt,
        );
      } finally {
        release();
      }
    },
    onSuccess: async ({ status, data }) => {
      setNotice(status === 201 ? 'Registered' : 'Already registered — existing document reused');
      setRegisterOpen(false);
      await queryClient.invalidateQueries({ queryKey: documentKeys.list(tenderId) });
      await navigate({ search: (previous) => ({ ...previous, document: data.id }) });
    },
    onError: async (error) => {
      if (isInterrupted(error)) {
        await queryClient.refetchQueries({ queryKey: documentKeys.list(tenderId) });
      }
    },
  });

  if (documents.isPending) {
    return (
      <section aria-label="Loading documents" className="mt-6 space-y-3">
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-16 w-full" />
      </section>
    );
  }

  const apiDisabled =
    documents.error instanceof ApiError &&
    documents.error.status === 404 &&
    documents.error.code === 'http_error';
  if (documents.isError) {
    return (
      <section className="mt-6 rounded-md border bg-card p-5" aria-live="polite">
        <h2 className="font-semibold">
          {apiDisabled ? 'Document API is not enabled' : 'Documents could not be loaded'}
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          {apiDisabled
            ? 'Enable the document API in server configuration to manage source PDFs.'
            : documents.error.message}
        </p>
        {!apiDisabled && (
          <Button className="mt-4" variant="outline" onClick={() => void documents.refetch()}>
            Retry
          </Button>
        )}
      </section>
    );
  }

  const items = documentItems;
  const selected = items.find((item) => item.id === documentId);
  return (
    <section className="mt-6 space-y-8">
      <div>
        <SectionHeader
          title="Source documents"
          meta={items.length > 0 ? `${items.length} in recorded order` : undefined}
          actions={
            isDemoMode() ? (
              <DemoRestrictedButton size="sm">
                <Upload aria-hidden="true" className="size-4" />
                Register document
              </DemoRestrictedButton>
            ) : (
              <Dialog
                open={registerOpen}
                onOpenChange={(next) => {
                  if (next) {
                    setNotice('');
                    setRegisterOpen(true);
                  } else if (!upload.isPending) {
                    upload.reset();
                    setRegisterOpen(false);
                  }
                }}
              >
                <DialogTrigger asChild>
                  <Button size="sm">
                    <Upload aria-hidden="true" className="size-4" />
                    Register document
                  </Button>
                </DialogTrigger>
                <DialogContent className="max-w-lg overflow-hidden p-0">
                  <RegisterDocumentForm
                    busy={workspaceBusy}
                    pending={upload.isPending}
                    error={upload.error}
                    onSubmit={(values) => {
                      setNotice('');
                      upload.mutate(values);
                    }}
                  />
                </DialogContent>
              </Dialog>
            )
          }
        />
        {notice && (
          <p className="mt-2 text-sm" role="status">
            {notice}
          </p>
        )}
        {documents.hasNextPage && <Note className="mt-2">More documents may exist.</Note>}
        {items.length === 0 ? (
          <EmptyState icon={FileText} title="No documents registered" level={3} className="mt-3">
            Register an original PDF or an amendment to begin this tender’s document history.
          </EmptyState>
        ) : (
          <div className="mt-3 overflow-x-auto rounded-lg border bg-card shadow-panel">
            <table className="w-full min-w-240 text-left text-sm">
              <thead>
                <tr>
                  <th className="w-72 pl-5">Document</th>
                  <th>File</th>
                  <th className="w-40">Published</th>
                  <th className="w-32">Parsing</th>
                  <th className="w-32">Extraction</th>
                  <th className="w-44 pr-5">SHA-256</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item, index) => {
                  const selectedRow = item.id === documentId;
                  const placed = isPlaced(item);
                  const previous = items[index - 1];
                  const next = items[index + 1];
                  // Amendments sit one level under the original. The tree line joins only
                  // documents with a recorded position; an unplaced amendment is indented
                  // but left unconnected so no sequence is implied.
                  const child = item.kind === 'amendment';
                  const joinedAbove = child && placed && !!previous && isPlaced(previous);
                  const joinedBelow =
                    placed && !!next && next.kind === 'amendment' && isPlaced(next);
                  return (
                    <tr
                      key={item.id}
                      className={cn(
                        'relative transition-colors',
                        selectedRow ? 'bg-accent/60' : 'hover:bg-surface-hover/60',
                      )}
                    >
                      <td className={cn('relative py-3', child ? 'pl-13' : 'pl-5')}>
                        {joinedAbove && (
                          <>
                            <span
                              aria-hidden="true"
                              className="absolute top-0 left-9 h-1/2 w-px -translate-y-px bg-lineage-rail"
                            />
                            <span
                              aria-hidden="true"
                              className="absolute top-1/2 left-9 h-px w-4 bg-lineage-rail"
                            />
                          </>
                        )}
                        {joinedBelow && (
                          <span
                            aria-hidden="true"
                            className={cn(
                              'absolute left-9 w-px bg-lineage-rail',
                              child ? 'top-1/2 bottom-0' : 'bottom-0 h-1/2',
                            )}
                          />
                        )}
                        <div className="relative flex min-w-0 items-center gap-3">
                          <LineageMarker kind={item.kind} order={item.amendment_order} size="lg" />
                          <button
                            type="button"
                            aria-label={`${documentLabel(item)} ${item.filename}`}
                            aria-current={selectedRow ? 'true' : undefined}
                            className={cn(
                              'min-w-0 rounded-sm text-left focus-visible:outline-none',
                              'after:absolute after:inset-0 after:content-[""]',
                              'focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset',
                            )}
                            onClick={() =>
                              void navigate({
                                search: (previousSearch) => ({
                                  ...previousSearch,
                                  document: item.id,
                                }),
                              })
                            }
                          >
                            <span
                              className={cn(
                                'block',
                                selectedRow
                                  ? 'font-semibold text-accent-foreground'
                                  : 'font-medium',
                              )}
                            >
                              {documentLabel(item)}
                            </span>
                          </button>
                        </div>
                      </td>
                      <td className="max-w-0 font-mono text-xs text-muted-foreground">
                        <span className="block truncate" title={item.filename}>
                          {item.filename}
                        </span>
                      </td>
                      <td
                        className={
                          item.published_at ? 'text-foreground-secondary' : 'text-muted-foreground'
                        }
                      >
                        {item.published_at ?? 'Not recorded'}
                      </td>
                      <td>
                        <LatestOutcome query={useParseRunsCell} documentId={item.id} />
                      </td>
                      <td>
                        <LatestOutcome query={useExtractionRunsCell} documentId={item.id} />
                      </td>
                      <td className="pr-5 font-mono text-xs text-muted-foreground">
                        <span
                          title={item.content_sha256}
                          aria-label={`SHA-256 ${item.content_sha256}`}
                        >
                          {item.content_sha256.slice(0, 12)}…
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {documents.hasNextPage && (
          <Button
            className="mt-3"
            variant="outline"
            size="sm"
            onClick={() => void documents.fetchNextPage()}
            disabled={documents.isFetchingNextPage}
          >
            Load more
          </Button>
        )}
      </div>
      {documentId && !selected && (
        <p
          role="status"
          className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground"
        >
          This document was not found in this tender.
        </p>
      )}
      {selected && (
        <DocumentDetail
          key={selected.id}
          tenderId={tenderId}
          document={selected}
          busy={workspaceBusy}
          extractionDisabled={extractionDisabled}
          onExtractionDisabled={() => setExtractionDisabled(true)}
        />
      )}
    </section>
  );
}

// Parse history is served oldest first and extraction history newest first.
const useParseRunsCell = (documentId: string) => {
  const query = useParseRuns(documentId);
  return { query, latest: query.data?.pages.flat().at(-1) };
};
const useExtractionRunsCell = (documentId: string) => {
  const query = useExtractionRuns(documentId);
  return { query, latest: query.data?.pages.flat()[0] };
};

// Shares the detail panel's run queries, so running parsing or extraction refreshes the row.
function LatestOutcome({
  query: useRuns,
  documentId,
}: {
  query: typeof useParseRunsCell | typeof useExtractionRunsCell;
  documentId: string;
}) {
  const { query, latest } = useRuns(documentId);
  if (query.isPending) return <Skeleton className="h-4 w-16" />;
  if (query.isError)
    return (
      <span className="text-muted-foreground">{apiErrorMessage(query.error, 'Unavailable')}</span>
    );
  // ponytail: the oldest-first parse list only knows its latest run once fully loaded.
  if (query.hasNextPage) return <span className="text-muted-foreground">See history</span>;
  if (!latest) return <span className="text-muted-foreground">Not run</span>;
  return <Outcome value={latest.outcome} />;
}
