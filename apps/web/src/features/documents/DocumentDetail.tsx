import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { ApiError } from '@/lib/api/client';
import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { CopyButton, LineageMarker, Note } from '@/components/workspace';
import { cn } from '@/lib/utils';
import {
  acquireWorkspaceOperation,
  confirmAmendmentOrder,
  documentContentUrl,
  documentKeys,
  loadExtractionArtifact,
  runExtraction,
  runParsing,
  WorkspaceBusyError,
  useExtractionRuns,
  useParseRuns,
} from './api';
import { listEligibleVerificationInputs, verifyCandidate } from '@/features/verification/api';
import type { DocumentResponse, ExtractionArtifact, ParseRunResponse } from './types';
import { CandidatePanel } from './CandidatePanel';
import { ExtractionHistory, ParseHistory } from './RunHistory';
import { documentLabel, errorMessage, isInterrupted } from './utils';

export function DocumentDetail({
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
        const pending = await listEligibleVerificationInputs(tenderId, extracted.id, parsed.id);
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
        queryClient.invalidateQueries({
          queryKey: ['tenders', tenderId, 'verification-results'],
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
  const contentUrl = documentContentUrl(document.id);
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
          {contentUrl ? (
            <a
              href={contentUrl}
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
          ) : (
            <span className="text-sm text-muted-foreground">Source PDF unavailable</span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <DemoRestrictedButton
            disabled={busy || processDocument.isPending || extractionDisabled}
            onClick={() => {
              setNotice('');
              setProcessed(undefined);
              processDocument.mutate();
            }}
          >
            {processStep || 'Process document'}
          </DemoRestrictedButton>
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
                currentState: undefined,
                sourceMatch: undefined,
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
      {document.kind === 'amendment' &&
        document.amendment_order === null &&
        (isDemoMode() ? (
          <div className="max-w-md rounded-lg border bg-card p-4">
            <h3 className="font-semibold">Confirm amendment order</h3>
            <p className="mt-1 text-sm text-muted-foreground">
              This amendment’s recorded order is not confirmed.
            </p>
            <DemoRestrictedButton className="mt-3" variant="outline">
              Confirm amendment order
            </DemoRestrictedButton>
          </div>
        ) : (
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
        ))}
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
          <DemoRestrictedButton
            variant="outline"
            size="sm"
            disabled={busy || parse.isPending}
            onClick={() => parse.mutate()}
          >
            {parse.isPending ? 'Parsing…' : 'Run parsing'}
          </DemoRestrictedButton>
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
          <DemoRestrictedButton
            variant="outline"
            size="sm"
            disabled={busy || extract.isPending || extractionDisabled}
            onClick={() => extract.mutate()}
          >
            {extract.isPending ? 'Extracting…' : 'Run extraction'}
          </DemoRestrictedButton>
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
