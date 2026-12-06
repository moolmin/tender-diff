import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from '@tanstack/react-router';
import { useRef, useState, type FormEvent } from 'react';
import {
  AlertCircle,
  CalendarDays,
  CheckCircle2,
  CircleHelp,
  ExternalLink,
  FileText,
  Upload,
} from 'lucide-react';
import { ApiError } from '@/lib/api/client';
import { Button } from '@/components/ui/button';
import { Calendar } from '@/components/ui/calendar';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { CopyButton, EmptyState, LineageMarker, Note, SectionHeader } from '@/components/workspace';
import { cn } from '@/lib/utils';
import {
  acquireWorkspaceOperation,
  confirmAmendmentOrder,
  documentContentUrl,
  documentKeys,
  loadExtractionArtifact,
  registerDocument,
  runExtraction,
  runParsing,
  WorkspaceBusyError,
  useDocuments,
  useExtractionRuns,
  useParseRuns,
  useWorkspaceBusy,
} from './api';
import {
  clueInputs,
  listAllExecutions,
  sameInputs,
  verifyCandidate,
} from '@/features/verification/api';
import { isPlaced } from './utils';
import type {
  Candidate,
  DocumentResponse,
  ExtractionArtifact,
  ExtractionRunResponse,
  ParseRunResponse,
  Proposal,
} from './types';

const MAX_FILE_BYTES = 25 * 1024 * 1024;

function isInterrupted(error: unknown) {
  return (
    !(error instanceof ApiError) ||
    ['network_error', 'invalid_response'].includes(error.code) ||
    (error.status >= 500 && error.code === 'http_error')
  );
}

function errorMessage(error: unknown, action: string) {
  if (error instanceof ApiError) {
    if (error.code === 'processing_capacity_exhausted')
      return 'The server is busy with another document operation. Try again when it finishes.';
    if (
      ['network_error', 'invalid_response'].includes(error.code) ||
      (error.status >= 500 && error.code === 'http_error')
    )
      return 'The request was interrupted; the outcome is unknown. The latest server history has been refreshed.';
    if (action === 'register') {
      const messages: Record<string, string> = {
        document_conflict: 'This document conflicts with an existing tender document.',
        file_too_large: 'The PDF exceeds the 25 MiB file limit.',
        request_too_large: 'The upload request exceeds the configured limit.',
        unsupported_file_type: 'Only PDF documents are supported.',
        unsupported_media_type: 'The upload must use multipart form data.',
        invalid_pdf: 'The PDF or its metadata is invalid.',
        invalid_document_metadata: 'Check the document kind, amendment order, and date.',
        invalid_filename: 'A filename is required.',
        tender_not_found: 'This tender could not be found.',
        persistence_unavailable: 'The document could not be registered right now.',
      };
      return messages[error.code] ?? error.message;
    }
    if (action === 'order') {
      const messages: Record<string, string> = {
        amendment_order_already_confirmed: 'This amendment order is already confirmed.',
        amendment_order_precedes_applied_history:
          'The order must follow applied amendment history.',
        amendment_order_taken: 'Another amendment already uses this order.',
        document_not_amendment: 'Only an amendment can receive an order.',
      };
      return messages[error.code] ?? error.message;
    }
    return error.message;
  }
  return error instanceof WorkspaceBusyError
    ? 'Another document operation is already running.'
    : 'The request was interrupted; the outcome is unknown.';
}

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

function RegisterDocumentForm({
  busy,
  pending,
  error,
  onSubmit,
}: {
  busy: boolean;
  pending: boolean;
  error: unknown;
  onSubmit: (values: {
    file: File;
    kind: 'original' | 'amendment';
    order: string;
    publishedAt: string;
  }) => void;
}) {
  const submitLock = useRef(false);
  const [kind, setKind] = useState<'original' | 'amendment'>('original');
  const [file, setFile] = useState<File | null>(null);
  const [validation, setValidation] = useState('');
  const [publishedAt, setPublishedAt] = useState('');
  const [dateOpen, setDateOpen] = useState(false);
  const orderRef = useRef<HTMLInputElement>(null);
  const message = validation || (error ? errorMessage(error, 'register') : '');
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitLock.current || pending || busy) return;
    if (!file) return setValidation('Choose a PDF file.');
    if (!file.name.toLowerCase().endsWith('.pdf') && file.type !== 'application/pdf')
      return setValidation('Choose a PDF file.');
    if (file.size > MAX_FILE_BYTES) return setValidation('The PDF must be 25 MiB or smaller.');
    const order = orderRef.current?.value ?? '';
    if (kind === 'amendment' && order && (!/^\d+$/.test(order) || Number(order) < 1))
      return setValidation('Amendment order must be a positive integer.');
    submitLock.current = true;
    setValidation('');
    onSubmit({ file, kind, order, publishedAt });
    queueMicrotask(() => {
      submitLock.current = false;
    });
  };
  return (
    <form onSubmit={submit} aria-describedby={message ? 'register-message' : undefined}>
      <div className="px-5 pt-4">
        <DialogTitle className="text-base font-semibold">Register document</DialogTitle>
        <DialogDescription className="mt-1 text-sm text-muted-foreground">
          Add the original solicitation or an amendment to this tender’s history.
        </DialogDescription>
      </div>
      <div className="space-y-5 px-5 py-5">
        {/* The transparent native input covers the zone, so click and drop both work without JS. */}
        <div
          className={cn(
            'relative flex flex-col items-center gap-2 px-4 py-8',
            'rounded-lg border border-dashed border-input bg-muted/30',
            'text-center',
            'transition-colors hover:bg-muted/60 has-focus-visible:ring-2 has-focus-visible:ring-ring',
          )}
        >
          <Label htmlFor="source-file" className="sr-only">
            PDF file
          </Label>
          <input
            id="source-file"
            type="file"
            accept="application/pdf,.pdf"
            className="absolute inset-0 size-full cursor-pointer opacity-0"
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null);
              setValidation('');
            }}
          />
          <span className="flex size-10 items-center justify-center rounded-full border bg-card text-primary shadow-control">
            <Upload aria-hidden="true" className="size-4" />
          </span>
          <p className="text-sm font-medium">Click to upload or drag and drop</p>
          <p className="text-xs text-muted-foreground">PDF only (max. 25 MiB)</p>
        </div>
        {file && (
          <div className="flex items-center gap-3 rounded-lg border border-primary/30 bg-primary/5 p-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-md border bg-card">
              <FileText aria-hidden="true" className="size-4 text-muted-foreground" />
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-medium">{file.name}</p>
              <p className="text-xs text-muted-foreground">{formatBytes(file.size)}</p>
            </div>
          </div>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="document-kind">Document kind</Label>
            <Select
              value={kind}
              onValueChange={(value) => setKind(value as 'original' | 'amendment')}
            >
              <SelectTrigger id="document-kind">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="original">Original</SelectItem>
                <SelectItem value="amendment">Amendment</SelectItem>
              </SelectContent>
            </Select>
          </div>
          {kind === 'amendment' && (
            <div className="space-y-1.5">
              <Label htmlFor="amendment-order">Amendment order (optional)</Label>
              <Input ref={orderRef} id="amendment-order" type="text" inputMode="numeric" />
            </div>
          )}
          <div className="space-y-1.5">
            <Label htmlFor="published-at">Published date (optional)</Label>
            <Popover open={dateOpen} onOpenChange={setDateOpen}>
              <PopoverTrigger asChild>
                <Button
                  id="published-at"
                  type="button"
                  variant="outline"
                  className={cn(
                    'w-full justify-start px-2.5 font-normal',
                    !publishedAt && 'text-muted-foreground',
                  )}
                >
                  <CalendarDays aria-hidden="true" className="size-4 text-muted-foreground" />
                  {publishedAt ? formatIsoDate(publishedAt) : 'Select date'}
                </Button>
              </PopoverTrigger>
              <PopoverContent className="w-auto p-2">
                <Calendar
                  mode="single"
                  captionLayout="dropdown"
                  selected={publishedAt ? parseIsoDate(publishedAt) : undefined}
                  defaultMonth={publishedAt ? parseIsoDate(publishedAt) : undefined}
                  onSelect={(date) => {
                    setPublishedAt(date ? toIsoDate(date) : '');
                    setDateOpen(false);
                  }}
                />
                {publishedAt && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="mt-1 w-full"
                    onClick={() => {
                      setPublishedAt('');
                      setDateOpen(false);
                    }}
                  >
                    Clear date
                  </Button>
                )}
              </PopoverContent>
            </Popover>
          </div>
        </div>
        {busy && (
          <p className="text-xs text-muted-foreground">Another document operation is running.</p>
        )}
        {message && (
          <p id="register-message" className="text-sm text-destructive" role="alert">
            {message}
          </p>
        )}
      </div>
      <div className="flex justify-end gap-2 border-t bg-muted/40 px-5 py-3">
        <DialogClose asChild>
          <Button type="button" variant="ghost" size="sm" disabled={pending}>
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" size="sm" disabled={pending || busy}>
          {pending ? 'Registering…' : 'Register document'}
        </Button>
      </div>
    </form>
  );
}

// Calendar dates are local calendar days; build them without UTC parsing so the day never shifts.
function parseIsoDate(value: string) {
  const [year, month, day] = value.split('-').map(Number);
  return new Date(year, month - 1, day);
}

function toIsoDate(date: Date) {
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, '0'),
    String(date.getDate()).padStart(2, '0'),
  ].join('-');
}

function formatIsoDate(value: string) {
  return parseIsoDate(value).toLocaleDateString(undefined, { dateStyle: 'medium' });
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function documentLabel(document: DocumentResponse) {
  if (document.kind === 'original') return 'Original';
  return document.amendment_order === null
    ? 'Amendment — order not confirmed'
    : `Amendment ${document.amendment_order}`;
}

function DocumentDetail({
  tenderId,
  document,
  busy,
  extractionDisabled,
  onExtractionDisabled,
}: {
  tenderId: string;
  document: DocumentResponse;
  busy: boolean;
  extractionDisabled: boolean;
  onExtractionDisabled: () => void;
}) {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState('');
  const [order, setOrder] = useState('');
  const [confirmedOrder, setConfirmedOrder] = useState<number | null>(null);
  const [confirmingOrder, setConfirmingOrder] = useState(false);
  const [selectedRun, setSelectedRun] = useState('');
  const parseRuns = useParseRuns(document.id);
  const extractionRuns = useExtractionRuns(document.id);
  const artifact = useQuery<ExtractionArtifact>({
    queryKey: documentKeys.artifact(selectedRun),
    queryFn: () => loadExtractionArtifact(selectedRun),
    enabled: false,
    staleTime: Infinity,
  });
  const parse = useMutation({
    mutationKey: documentKeys.operation(tenderId),
    retry: false,
    mutationFn: async () => {
      const release = acquireWorkspaceOperation(tenderId);
      try {
        return await runParsing(document.id);
      } finally {
        release();
      }
    },
    onSuccess: async () => {
      setNotice('Parsing run recorded.');
      await queryClient.invalidateQueries({ queryKey: documentKeys.parseRuns(document.id) });
    },
    onError: async (error) => {
      setNotice(errorMessage(error, 'parse'));
      if (isInterrupted(error))
        await queryClient.refetchQueries({ queryKey: documentKeys.parseRuns(document.id) });
    },
  });
  const extract = useMutation({
    mutationKey: documentKeys.operation(tenderId),
    retry: false,
    mutationFn: async () => {
      const release = acquireWorkspaceOperation(tenderId);
      try {
        return await runExtraction(document.id);
      } finally {
        release();
      }
    },
    onSuccess: async () => {
      setNotice('Extraction run recorded.');
      await queryClient.invalidateQueries({ queryKey: documentKeys.extractionRuns(document.id) });
    },
    onError: async (error) => {
      if (error instanceof ApiError && error.code === 'extraction_disabled') {
        onExtractionDisabled();
        setNotice('');
        return;
      }
      setNotice(errorMessage(error, 'extract'));
      if (isInterrupted(error))
        await queryClient.refetchQueries({ queryKey: documentKeys.extractionRuns(document.id) });
    },
  });
  const loadArtifact = useMutation({
    mutationKey: documentKeys.operation(tenderId),
    retry: false,
    mutationFn: async (runId: string) => {
      const release = acquireWorkspaceOperation(tenderId);
      try {
        return await loadExtractionArtifact(runId);
      } finally {
        release();
      }
    },
    onSuccess: (data, runId) => {
      queryClient.setQueryData(documentKeys.artifact(runId), data);
      setSelectedRun(runId);
    },
    onError: (error) => setNotice(errorMessage(error, 'artifact')),
  });
  const [processStep, setProcessStep] = useState('');
  const [processed, setProcessed] = useState<{ run: string; parse: string }>();
  // Reuses the latest usable runs so a repeat press resumes instead of paying for another
  // extraction; only clues without a recorded verification are verified.
  const processDocument = useMutation({
    mutationKey: documentKeys.operation(tenderId),
    retry: false,
    mutationFn: async () => {
      const release = acquireWorkspaceOperation(tenderId);
      try {
        // Parse history is oldest first; extraction history is newest first.
        let parsed: ParseRunResponse | undefined = parseRuns.hasNextPage
          ? undefined
          : [...(parseRuns.data?.pages.flat() ?? [])]
              .reverse()
              .find((run) => run.outcome !== 'failed' && !!run.artifact_sha256);
        if (!parsed) {
          setProcessStep('Parsing…');
          parsed = await runParsing(document.id);
          if (parsed.outcome === 'failed' || !parsed.artifact_sha256)
            throw new Error('Parsing produced no usable text, so clues cannot be verified.');
        }
        let extracted = (extractionRuns.data?.pages.flat() ?? []).find(
          (run) => run.outcome === 'success' && run.artifact_available,
        );
        if (!extracted) {
          setProcessStep('Extracting…');
          extracted = (await runExtraction(document.id)).data;
          if (extracted.outcome !== 'success' || !extracted.artifact_available)
            throw new Error('Extraction did not produce candidates.');
        }
        setProcessStep('Loading candidates…');
        const candidates = await loadExtractionArtifact(extracted.id);
        const recorded = await listAllExecutions(tenderId, extracted.id);
        const pending = clueInputs(candidates, document, extracted, parsed).filter(
          (inputs) => !recorded.some((item) => sameInputs(item.verification.inputs, inputs)),
        );
        for (const [index, inputs] of pending.entries()) {
          setProcessStep(`Verifying ${index + 1} of ${pending.length}…`);
          await verifyCandidate(tenderId, inputs);
        }
        return { parsed, extracted, verified: pending.length };
      } finally {
        release();
        setProcessStep('');
      }
    },
    onSuccess: ({ parsed, extracted, verified }) => {
      setProcessed({ run: extracted.id, parse: parsed.id });
      setNotice(
        `Document processed. ${verified} clue${verified === 1 ? '' : 's'} verified. Verification does not change tender state.`,
      );
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === 'extraction_disabled') {
        onExtractionDisabled();
        setNotice('Extraction is disabled on this server; processing stopped after parsing.');
        return;
      }
      setNotice(
        error instanceof ApiError || error instanceof WorkspaceBusyError
          ? errorMessage(error, 'process')
          : error instanceof Error
            ? error.message
            : errorMessage(error, 'process'),
      );
    },
    // Earlier steps may have been recorded even when a later one fails.
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: documentKeys.parseRuns(document.id) }),
        queryClient.invalidateQueries({ queryKey: documentKeys.extractionRuns(document.id) }),
        queryClient.invalidateQueries({
          queryKey: ['tenders', tenderId, 'verification-executions'],
        }),
      ]),
  });
  const confirmOrder = useMutation({
    mutationKey: documentKeys.operation(tenderId),
    retry: false,
    mutationFn: async (nextOrder: number) => {
      const release = acquireWorkspaceOperation(tenderId);
      try {
        return await confirmAmendmentOrder(tenderId, document.id, nextOrder);
      } finally {
        release();
      }
    },
    onSuccess: async () => {
      setNotice('Amendment order confirmed.');
      setConfirmingOrder(false);
      await queryClient.invalidateQueries({ queryKey: documentKeys.list(tenderId) });
    },
    onError: async (error) => {
      setNotice(errorMessage(error, 'order'));
      if (isInterrupted(error))
        await queryClient.refetchQueries({ queryKey: documentKeys.list(tenderId) });
    },
  });

  const rows = extractionRuns.data?.pages.flat() ?? [];
  const selectedExtraction = rows.find((run) => run.id === selectedRun);
  const canViewArtifact =
    selectedExtraction?.outcome === 'success' && selectedExtraction.artifact_available;
  const chosenArtifact = artifact.data;
  return (
    <section
      className="space-y-8 border-t pt-8"
      aria-label={`Document details: ${document.filename}`}
    >
      <div className="space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex min-w-0 items-start gap-3">
            <LineageMarker kind={document.kind} order={document.amendment_order} size="lg" />
            <div className="min-w-0">
              <h2 className="leading-8 font-semibold wrap-break-word">{document.filename}</h2>
              <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
                <span>{documentLabel(document)}</span>
                <span aria-hidden="true">·</span>
                <span className="flex items-center gap-0.5">
                  <span className="font-mono break-all">{document.id}</span>
                  <CopyButton value={document.id} label="document ID" />
                </span>
              </p>
            </div>
          </div>
          <a
            href={documentContentUrl(document.id)}
            target="_blank"
            rel="noopener noreferrer"
            aria-label="Open source PDF (opens in a new tab)"
            className={cn(
              'inline-flex h-9 items-center gap-2 rounded-md border bg-card px-3 text-sm font-medium shadow-control max-sm:min-h-11',
              'hover:bg-surface-hover focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
            )}
          >
            <ExternalLink aria-hidden="true" className="size-4" />
            Open source PDF <span className="sr-only">opens in a new tab</span>
          </a>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button
            disabled={busy || processDocument.isPending || extractionDisabled}
            onClick={() => {
              setNotice('');
              setProcessed(undefined);
              processDocument.mutate();
            }}
          >
            {processStep || 'Process document'}
          </Button>
          <p className="text-xs text-muted-foreground">
            Parses, extracts, and verifies every clue, skipping steps already done.
          </p>
          {processed && (
            <Link
              to="/tenders/$tenderId/review"
              params={{ tenderId }}
              search={{
                document: document.id,
                run: processed.run,
                parse: processed.parse,
                execution: undefined,
                location: undefined,
                inspect: undefined,
              }}
              className="text-sm font-medium underline"
            >
              Review results
            </Link>
          )}
        </div>
        <Note>
          The PDF opens in a new tab. If the server cannot verify or serve it (integrity failure,
          missing file, or capacity busy), that tab shows the API error; retry later from here.
        </Note>
      </div>
      {document.kind === 'amendment' && document.amendment_order === null && (
        <div className="max-w-md rounded-lg border bg-card p-4">
          <h3 className="font-semibold">Confirm amendment order</h3>
          <p className="mt-1 text-sm text-muted-foreground">
            An assigned order is permanent and cannot be changed through TenderDiff.
          </p>
          <Label className="mt-3 block" htmlFor="confirm-order">
            Amendment order
          </Label>
          <Input
            id="confirm-order"
            type="number"
            min="1"
            step="1"
            value={order}
            disabled={confirmingOrder}
            onChange={(event) => setOrder(event.target.value)}
          />
          {confirmingOrder ? (
            <div className="mt-3 rounded-md bg-muted p-3 text-sm">
              <p>
                Confirm order {confirmedOrder}. This order is permanent and cannot be changed
                through TenderDiff.
              </p>
              <Button
                className="mt-3"
                disabled={busy || confirmOrder.isPending}
                onClick={() => confirmedOrder !== null && confirmOrder.mutate(confirmedOrder)}
              >
                Confirm permanent order
              </Button>
              <Button
                className="mt-3 ml-2"
                variant="outline"
                disabled={confirmOrder.isPending}
                onClick={() => {
                  setConfirmingOrder(false);
                  setConfirmedOrder(null);
                }}
              >
                Cancel
              </Button>
            </div>
          ) : (
            <Button
              className="mt-3"
              variant="outline"
              disabled={busy || !/^\d+$/.test(order) || Number(order) < 1}
              onClick={() => {
                setConfirmedOrder(Number(order));
                setConfirmingOrder(true);
              }}
            >
              Continue
            </Button>
          )}
        </div>
      )}
      {busy && (
        <p className="text-xs text-muted-foreground">
          Another document operation is running. Processing actions are paused.
        </p>
      )}
      {notice && (
        <p role="status" aria-live="polite" className="text-sm">
          {notice}
        </p>
      )}
      <section>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="font-semibold">Parsing</h3>
            <p className="text-xs text-muted-foreground">
              Parsing is optional and does not block extraction.
            </p>
          </div>
          <Button
            variant="outline"
            size="sm"
            disabled={busy || parse.isPending}
            onClick={() => parse.mutate()}
          >
            {parse.isPending ? 'Parsing…' : 'Run parsing'}
          </Button>
        </div>
        <ParseHistory query={parseRuns} />
      </section>
      <section>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="font-semibold">Extraction</h3>
            <p className="text-xs text-muted-foreground">
              Extracted content remains an unverified candidate.
            </p>
          </div>
          <Button
            variant="outline"
            size="sm"
            disabled={busy || extract.isPending || extractionDisabled}
            onClick={() => extract.mutate()}
          >
            {extract.isPending ? 'Extracting…' : 'Run extraction'}
          </Button>
        </div>
        {extractionDisabled && (
          <p className="mt-3 rounded-lg border border-dashed p-3 text-sm text-muted-foreground">
            Extraction is disabled on this server. It can be enabled in server configuration.
          </p>
        )}
        <ExtractionHistory
          query={extractionRuns}
          busy={busy}
          loadingRun={loadArtifact.isPending ? loadArtifact.variables : undefined}
          onView={(run) => {
            setSelectedRun(run.id);
            if (!queryClient.getQueryData(documentKeys.artifact(run.id)))
              loadArtifact.mutate(run.id);
          }}
          selectedRun={selectedRun}
          artifactError={loadArtifact.error}
        />
        {canViewArtifact && chosenArtifact && selectedExtraction && (
          <CandidatePanel artifact={chosenArtifact} run={selectedExtraction} />
        )}
      </section>
    </section>
  );
}

function ParseHistory({ query }: { query: ReturnType<typeof useParseRuns> }) {
  if (query.isPending)
    return <Skeleton aria-label="Loading parsing history" className="mt-3 h-16 w-full" />;
  if (query.isError)
    return (
      <div className="mt-3 text-sm" role="alert">
        Parsing history could not be loaded.{' '}
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Retry
        </Button>
      </div>
    );
  const rows = query.data?.pages.flat() ?? [];
  if (!rows.length)
    return (
      <p className="mt-3 text-sm text-muted-foreground">
        Parsing has not been started in the loaded list.
      </p>
    );
  const newestFirst = [...rows].reverse();
  return (
    <div className="mt-3">
      {query.hasNextPage && (
        <p className="mb-2 text-xs text-muted-foreground">More parsing runs may exist.</p>
      )}
      <div className="overflow-x-auto rounded-lg border bg-card">
        <table className="w-full min-w-175 text-left text-sm">
          <thead>
            <tr>
              <th>Outcome</th>
              <th>Parser</th>
              <th>Started / finished</th>
              <th>Failure</th>
              <th>Artifact</th>
            </tr>
          </thead>
          <tbody>
            {newestFirst.map((run, index) => (
              <tr key={run.id}>
                <td>
                  <Outcome value={run.outcome} />
                  {index === 0 && newestFirst.length < 100 && (
                    <span className="ml-2 rounded-sm bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
                      Latest
                    </span>
                  )}
                </td>
                <td className="font-mono text-xs">{run.parser}</td>
                <td className="font-mono text-xs">
                  <span className="block">{run.started_at}</span>
                  <span className="block text-muted-foreground">{run.finished_at}</span>
                </td>
                <td className={run.failure_code ? '' : 'text-muted-foreground'}>
                  {run.failure_code ?? '—'}
                </td>
                <td className={run.artifact_sha256 ? '' : 'text-muted-foreground'}>
                  {run.artifact_sha256 ? 'Available' : 'Unavailable'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {query.hasNextPage && (
        <Button
          className="mt-3"
          variant="outline"
          onClick={() => void query.fetchNextPage()}
          disabled={query.isFetchingNextPage}
        >
          Load more
        </Button>
      )}
    </div>
  );
}

function ExtractionHistory({
  query,
  busy,
  loadingRun,
  onView,
  selectedRun,
  artifactError,
}: {
  query: ReturnType<typeof useExtractionRuns>;
  busy: boolean;
  loadingRun?: string;
  onView: (run: ExtractionRunResponse) => void;
  selectedRun: string;
  artifactError: unknown;
}) {
  if (query.isPending)
    return <Skeleton aria-label="Loading extraction history" className="mt-3 h-16 w-full" />;
  if (query.isError)
    return (
      <div className="mt-3 text-sm" role="alert">
        Extraction history could not be loaded.{' '}
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Retry
        </Button>
      </div>
    );
  const rows = query.data?.pages.flat() ?? [];
  if (!rows.length)
    return (
      <p className="mt-3 text-sm text-muted-foreground">
        Extraction has not been started in the loaded list.
      </p>
    );
  return (
    <div className="mt-3 overflow-x-auto rounded-lg border bg-card">
      <table className="w-full min-w-210 text-left text-sm">
        <thead>
          <tr>
            <th>Outcome</th>
            <th>Strategy</th>
            <th>Requested / returned model</th>
            <th>Tokens</th>
            <th>Failure</th>
            <th>Artifact</th>
            <th>Candidates</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((run) => (
            <tr key={run.id} className={cn(selectedRun === run.id && 'bg-accent/60')}>
              <td>
                <Outcome value={run.outcome} />
              </td>
              <td className="font-mono text-xs">{run.strategy ?? 'Not recorded'}</td>
              <td>
                <span className="block">Requested: {run.requested_model ?? '—'}</span>
                <span className="block text-xs text-muted-foreground">
                  Returned: {run.returned_model ?? '—'}
                </span>
              </td>
              <td className="text-xs tabular-nums">
                {run.input_tokens === null &&
                run.output_tokens === null &&
                run.total_tokens === null
                  ? '—'
                  : `In ${run.input_tokens ?? '—'} / out ${run.output_tokens ?? '—'} / total ${run.total_tokens ?? '—'}`}
              </td>
              <td>{[run.failure_code, run.failure_stage].filter(Boolean).join(' / ') || '—'}</td>
              <td>{run.artifact_available ? 'Available' : 'Unavailable'}</td>
              <td>
                {run.outcome === 'success' && run.artifact_available ? (
                  <Button
                    variant={selectedRun === run.id ? 'secondary' : 'outline'}
                    size="sm"
                    disabled={busy || loadingRun === run.id}
                    aria-pressed={selectedRun === run.id}
                    onClick={() => onView(run)}
                  >
                    {loadingRun === run.id
                      ? 'Loading…'
                      : selectedRun === run.id
                        ? 'Showing candidates'
                        : 'View candidates'}
                  </Button>
                ) : (
                  '—'
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {query.hasNextPage && (
        <p className="p-3 text-xs text-muted-foreground">More extraction runs may exist.</p>
      )}
      {query.hasNextPage && (
        <Button
          className="m-3"
          variant="outline"
          onClick={() => void query.fetchNextPage()}
          disabled={query.isFetchingNextPage}
        >
          Load more
        </Button>
      )}
      {Boolean(artifactError) && (
        <p role="alert" className="p-3 text-sm">
          {errorMessage(artifactError, 'artifact')}
        </p>
      )}
    </div>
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
  if (query.isError) return <span className="text-muted-foreground">Unavailable</span>;
  // ponytail: the oldest-first parse list only knows its latest run once fully loaded.
  if (query.hasNextPage) return <span className="text-muted-foreground">See history</span>;
  if (!latest) return <span className="text-muted-foreground">Not run</span>;
  return <Outcome value={latest.outcome} />;
}

function Outcome({ value }: { value: string }) {
  const Icon = value === 'success' ? CheckCircle2 : value === 'failed' ? AlertCircle : CircleHelp;
  const tone =
    value === 'success'
      ? 'text-status-connected'
      : value === 'failed'
        ? 'text-status-unavailable'
        : 'text-status-pending';
  return (
    <span className="inline-flex items-center gap-1.5">
      <Icon aria-hidden="true" className={cn('size-4', tone)} />
      {value}
    </span>
  );
}

function CandidatePanel({
  artifact,
  run,
}: {
  artifact: ExtractionArtifact;
  run: ExtractionRunResponse;
}) {
  const candidates: (Candidate | Proposal)[] =
    artifact.output.document_kind === 'amendment'
      ? [...(artifact.output.proposals ?? []), ...(artifact.output.instructions ?? [])]
      : [...(artifact.output.metadata ?? []), ...(artifact.output.requirements ?? [])];
  return (
    <section className="mt-4 rounded-lg border bg-card">
      <div className="border-b px-4 py-3">
        <h4 className="flex flex-wrap items-center gap-2 font-semibold">
          Extracted candidates — unverified
        </h4>
        <p className="mt-0.5 font-mono text-xs text-muted-foreground">
          Run {run.id} · {run.started_at}
        </p>
        <Note className="mt-2">
          These candidates are not verified, not reviewed, and are not tender state.
        </Note>
      </div>
      <ul className="divide-y divide-border-subtle">
        {candidates.map((candidate, index) => (
          <li key={`${candidate.category}-${index}`} className="px-4 py-3 text-sm">
            <p className="font-medium">
              {'name' in candidate
                ? candidate.name
                : (candidate.target_description ?? candidate.category)}
            </p>
            <p className="mt-0.5 font-mono text-xs text-muted-foreground">
              {candidate.category} · {'status' in candidate ? candidate.status : candidate.intent}
            </p>
            {'extracted_value' in candidate && candidate.extracted_value !== null && (
              <p className="mt-2">
                Value: <span className="font-mono">{candidate.extracted_value}</span>
              </p>
            )}
            {'previous_value' in candidate && candidate.previous_value !== null && (
              <p className="mt-2">
                Previous: <span className="font-mono">{candidate.previous_value}</span>
              </p>
            )}
            {'proposed_value' in candidate && candidate.proposed_value !== null && (
              <p className="mt-1">
                Proposed: <span className="font-mono">{candidate.proposed_value}</span>
              </p>
            )}
            {candidate.issue && <p className="mt-2">Issue: {candidate.issue}</p>}
            {candidate.evidence.map((evidence, evidenceIndex) => (
              <p key={evidenceIndex} className="mt-2 text-xs leading-5 text-muted-foreground">
                {evidence.page_number ? `Page ${evidence.page_number}` : 'Source clue'}
                {evidence.quote ? ` · “${evidence.quote}”` : ''}
              </p>
            ))}
          </li>
        ))}
      </ul>
      {candidates.length === 0 && (
        <p className="px-4 py-3 text-sm text-muted-foreground">
          No candidate details were returned.
        </p>
      )}
    </section>
  );
}
