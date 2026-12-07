import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from '@tanstack/react-router';
import { useRef, useState, type MouseEvent } from 'react';
import { ApiError, nextPageOffset } from '@/lib/api/client';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  acquireWorkspaceOperation,
  loadExtractionArtifact,
  loadParseArtifact,
  WorkspaceBusyError,
  useDocuments,
  useExtractionRuns,
  useParseRuns,
  useWorkspaceBusy,
} from '@/features/documents/api';
import type { Candidate, ExtractionArtifact } from '@/features/documents/types';
import { ReviewSections } from '@/features/review/ReviewSections';
import {
  clueCollections,
  getDecisions,
  getExecution,
  listEligibleVerificationInputs,
  listExecutions,
  listVerificationResults,
  operationKey,
  sameInputs,
  verificationKeys,
  verifyCandidate,
} from './api';
import type { Clue, VerificationExecution, VerificationInputs, VerificationSearch } from './types';
import { EvidenceSheet } from './EvidenceSheet';
import { ExecutionPanel } from './ExecutionPanel';
import { CurrentResults } from './CurrentResults';
import { ExtractionCandidates } from './ExtractionCandidates';
import { RunSelectors } from './RunSelectors';
import { VerificationHistory } from './VerificationHistory';

type Search = VerificationSearch;
const message = (error: unknown, action: string) =>
  error instanceof WorkspaceBusyError
    ? 'Another document operation is running. Try again when it finishes.'
    : error instanceof ApiError
      ? ({
          processing_capacity_exhausted: 'The server is busy with another document operation.',
          network_error:
            action === 'verify'
              ? 'The verification outcome is unknown. Execution history is being refreshed.'
              : 'The request could not connect to the API.',
          invalid_response:
            'The verification outcome is unknown. Execution history is being refreshed.',
          verification_not_found: 'This verification execution was not found in this tender.',
          provenance_mismatch: 'The selected source or artifact no longer matches this candidate.',
          persistence_unavailable: 'Verification data is temporarily unavailable.',
          tender_not_found: 'This tender could not be found.',
          http_error: 'The requested API is not enabled.',
        }[error.code] ?? error.message)
      : action === 'verify'
        ? 'The verification outcome is unknown. Execution history is being refreshed.'
        : 'The requested data could not be loaded.';

export function VerificationWorkspace({ tenderId, search }: { tenderId: string; search: Search }) {
  const navigate = useNavigate({ from: '/tenders/$tenderId/review' });
  const client = useQueryClient();
  const busy = useWorkspaceBusy(tenderId);
  const [actionMessage, setActionMessage] = useState('');
  const [progress, setProgress] = useState<{ done: number; total: number }>();
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const documentsQuery = useDocuments(tenderId);
  const documents = documentsQuery.data?.pages.flat() ?? [];
  const document = documents.find((item) => item.id === search.document);
  const parseQuery = useParseRuns(document?.id);
  const extractionQuery = useExtractionRuns(document?.id);
  const parseRuns = (parseQuery.data?.pages.flat() ?? []).filter(
    (item) => item.outcome !== 'failed' && !!item.artifact_sha256,
  );
  const extractionRuns = (extractionQuery.data?.pages.flat() ?? []).filter(
    (item) => item.outcome === 'success' && item.artifact_available,
  );
  const selectedRun = extractionRuns.find((item) => item.id === search.run);
  const selectedParse = parseRuns.find((item) => item.id === search.parse);
  const history = useInfiniteQuery({
    queryKey: verificationKeys.history(tenderId, selectedRun?.id ?? ''),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => listExecutions(tenderId, selectedRun!.id, pageParam),
    getNextPageParam: nextPageOffset,
    enabled: !!selectedRun,
  });
  const historyRows = history.data?.pages.flat() ?? [];
  const results = useInfiniteQuery({
    queryKey: verificationKeys.results(tenderId, selectedRun?.id ?? '', selectedParse?.id ?? '', {
      currentState: search.currentState,
      sourceMatch: search.sourceMatch,
    }),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      listVerificationResults(tenderId, {
        extractionRunId: selectedRun!.id,
        parseRunId: selectedParse!.id,
        limit: 100,
        offset: pageParam,
        currentState: search.currentState,
        sourceMatch: search.sourceMatch,
      }),
    getNextPageParam: (last) =>
      last.offset + last.items.length < last.total_matching
        ? last.offset + last.items.length
        : undefined,
    enabled: !!selectedRun && !!selectedParse,
  });
  const eligibleQuery = useQuery({
    queryKey: verificationKeys.results(tenderId, selectedRun?.id ?? '', selectedParse?.id ?? '', {
      reverificationEligible: true,
    }),
    queryFn: () => listEligibleVerificationInputs(tenderId, selectedRun!.id, selectedParse!.id),
    enabled: !!selectedRun && !!selectedParse,
  });
  const resultPages = results.data?.pages ?? [];
  const resultRows = resultPages.flatMap((page) => page.items);
  const totals = resultPages[0]?.totals;
  const executionQuery = useQuery({
    queryKey: verificationKeys.execution(tenderId, search.execution ?? ''),
    queryFn: () => getExecution(tenderId, search.execution!),
    enabled: !!search.execution,
  });
  const execution = executionQuery.data;
  const parseRunId = execution?.verification.inputs.parse_artifact?.run_id;
  const hasTableCell = execution?.verification.source_match.locations.some(
    (location) => location.representation === 'table_cell',
  );
  const parsedArtifact = useQuery({
    queryKey: ['parse-runs', parseRunId ?? '', 'artifact'],
    queryFn: () => loadParseArtifact(parseRunId!),
    enabled: !!parseRunId && !!hasTableCell,
    retry: false,
  });
  const notPart = Boolean(
    execution && selectedRun && execution.verification.inputs.extraction_run_id !== selectedRun.id,
  );
  const decisions = useQuery({
    queryKey: verificationKeys.decisions(tenderId, execution?.id ?? ''),
    queryFn: () => getDecisions(tenderId, execution!.id),
    enabled: !!execution && !notPart,
  });
  const [loaded, setLoaded] = useState<{ runId: string; artifact: ExtractionArtifact }>();
  const artifact = loaded && loaded.runId === selectedRun?.id ? loaded.artifact : undefined;
  const [artifactError, setArtifactError] = useState('');
  const activeLocation = execution?.verification.source_match.locations[search.location ?? -1];
  const sheetOpen = Boolean(search.inspect && search.execution);
  const lock = useRef(false);
  const artifactMutation = useMutation({
    mutationKey: operationKey(tenderId),
    retry: false,
    mutationFn: async () => {
      if (!selectedRun) throw new Error('Choose a run');
      const release = acquireWorkspaceOperation(tenderId);
      try {
        return await loadExtractionArtifact(selectedRun.id);
      } finally {
        release();
      }
    },
  });
  const verify = useMutation({
    mutationKey: operationKey(tenderId),
    retry: false,
    // Clues run one at a time: the API admits a single expensive operation at once.
    mutationFn: async (batch: VerificationInputs[]) => {
      if (lock.current) throw new WorkspaceBusyError();
      lock.current = true;
      const release = acquireWorkspaceOperation(tenderId);
      const results: VerificationExecution[] = [];
      try {
        for (const inputs of batch) {
          setProgress({ done: results.length, total: batch.length });
          results.push(await verifyCandidate(tenderId, inputs));
        }
        return results;
      } finally {
        release();
        lock.current = false;
        setProgress(undefined);
      }
    },
    onSuccess: async (results) => {
      setActionMessage(
        results.length === 1
          ? `Verification recorded (${results[0].id}). Verification does not change tender state.`
          : `${results.length} verifications recorded. Verification does not change tender state.`,
      );
      if (selectedRun)
        await Promise.all([
          client.invalidateQueries({
            queryKey: verificationKeys.history(tenderId, selectedRun.id),
          }),
          client.invalidateQueries({ queryKey: ['tenders', tenderId, 'verification-results'] }),
        ]);
      // Show a single outcome inline; the evidence inspector opens only on request.
      if (results.length === 1)
        await navigate({
          search: (old) => ({ ...old, execution: results[0].id, location: undefined }),
          resetScroll: false,
        });
    },
    onError: async (error) => {
      setActionMessage(
        error instanceof ApiError && error.code === 'processing_capacity_exhausted'
          ? `${message(error, 'verify')} Retry verification manually.`
          : message(error, 'verify'),
      );
      // Earlier clues in a batch may already be recorded.
      if (selectedRun)
        await Promise.all([
          client.invalidateQueries({
            queryKey: verificationKeys.history(tenderId, selectedRun.id),
          }),
          client.invalidateQueries({ queryKey: ['tenders', tenderId, 'verification-results'] }),
        ]);
      if (
        error instanceof ApiError &&
        (['network_error', 'invalid_response'].includes(error.code) ||
          (error.status >= 500 && error.code === 'http_error')) &&
        selectedRun
      )
        await client.refetchQueries({
          queryKey: verificationKeys.history(tenderId, selectedRun.id),
        });
      if (selectedRun)
        await client.refetchQueries({ queryKey: ['tenders', tenderId, 'verification-results'] });
    },
  });
  const clues: Clue[] = [];
  if (artifact && selectedRun?.document_kind)
    for (const collection of clueCollections) {
      const rows = artifact.output[collection];
      if (!Array.isArray(rows)) continue;
      rows.forEach((candidate, candidateIndex) => {
        if (!candidate || !('evidence' in candidate) || !Array.isArray(candidate.evidence)) return;
        candidate.evidence.forEach((evidence, evidenceIndex) =>
          clues.push({
            collection,
            candidate: candidate as Candidate,
            candidateIndex,
            evidenceIndex,
            quote: evidence?.quote ?? null,
            page: evidence?.page_number ?? null,
          }),
        );
      });
    }
  const artifactMatches = (item: VerificationExecution) =>
    !!selectedRun &&
    item.verification.inputs.extraction_run_id === selectedRun.id &&
    item.verification.inputs.extraction_artifact_sha256 === selectedRun.artifact_sha256;
  const clueFor = (item: VerificationExecution) =>
    artifactMatches(item)
      ? clues.find((clue) =>
          sameInputs(item.verification.inputs.candidate, {
            collection: clue.collection,
            candidate_index: clue.candidateIndex,
            evidence_index: clue.evidenceIndex,
          }),
        )
      : undefined;
  const chosenClue = execution && clueFor(execution);
  const inputsFor = (clue: Clue): VerificationInputs | undefined =>
    document && selectedParse && selectedRun
      ? {
          extraction_run_id: selectedRun.id,
          extraction_artifact_sha256: selectedRun.artifact_sha256!,
          document_kind: document.kind,
          candidate: {
            collection: clue.collection,
            candidate_index: clue.candidateIndex,
            evidence_index: clue.evidenceIndex,
          },
          source_document_id: document.id,
          source_sha256: document.content_sha256,
          parse_artifact: {
            run_id: selectedParse.id,
            artifact_sha256: selectedParse.artifact_sha256!,
          },
        }
      : undefined;
  const eligibleInputs = eligibleQuery.data ?? [];
  const updateSearch = (change: Partial<Search>) =>
    // Opening or closing the inspector keeps the reviewer's place in the list.
    navigate({ search: (old) => ({ ...old, ...change }), resetScroll: false });
  const loadArtifact = async () => {
    if (!selectedRun || busy) return;
    setArtifactError('');
    try {
      const data = await artifactMutation.mutateAsync();
      client.setQueryData(['extraction-runs', selectedRun.id, 'artifact'], data);
      setLoaded({ runId: selectedRun.id, artifact: data });
    } catch (error) {
      setArtifactError(message(error, 'artifact'));
    }
  };
  const retryVerify = async () => {
    if (!selectedRun || !selectedParse || busy) return;
    const currentEligible = await listEligibleVerificationInputs(
      tenderId,
      selectedRun.id,
      selectedParse.id,
    );
    if (currentEligible.length) verify.mutate(currentEligible);
  };
  const inspectExecution = (id: string, event: MouseEvent<HTMLElement>) => {
    setTrigger(event.currentTarget);
    void updateSearch({ execution: id, inspect: true, location: undefined });
  };

  if (documentsQuery.isPending)
    return (
      <section aria-label="Loading review" className="mt-6 space-y-3">
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-24 w-full" />
      </section>
    );
  if (documentsQuery.isError)
    return (
      <section className="mt-6 rounded-md border bg-card p-5">
        <h2 className="font-semibold">Review data could not be loaded</h2>
        <p>{message(documentsQuery.error, 'load')}</p>
        <Button onClick={() => void documentsQuery.refetch()}>Retry</Button>
      </section>
    );
  return (
    <section className="mt-6 space-y-6">
      <RunSelectors
        documents={documents}
        document={document}
        extractionRuns={extractionRuns}
        selectedRun={selectedRun}
        parseRuns={parseRuns}
        selectedParse={selectedParse}
        documentsQuery={documentsQuery}
        parseQuery={parseQuery}
        extractionQuery={extractionQuery}
        updateSearch={updateSearch}
      />

      {selectedRun && !selectedParse && (
        <section className="rounded-lg border bg-card p-4 text-sm text-muted-foreground">
          Choose a parse run to see current verification results. The workspace will not infer a
          current result from verification history.
        </section>
      )}
      {selectedRun && selectedParse && (
        <CurrentResults
          tenderId={tenderId}
          results={results}
          resultPages={resultPages}
          resultRows={resultRows}
          totals={totals}
          eligibleInputs={eligibleInputs}
          eligibleQuery={eligibleQuery}
          busy={busy}
          verifying={verify.isPending}
          progress={progress}
          artifact={artifact}
          clues={clues}
          currentState={search.currentState}
          sourceMatch={search.sourceMatch}
          onFilterChange={updateSearch}
          onVerifyEligible={() => {
            setActionMessage('');
            if (eligibleInputs.length) verify.mutate(eligibleInputs);
          }}
          onVerifyRow={(inputs) => verify.mutate([inputs])}
          onInspect={inspectExecution}
        />
      )}
      {selectedRun && (
        <VerificationHistory
          history={history}
          historyRows={historyRows}
          clueFor={clueFor}
          resultsPagingFailed={results.isFetchNextPageError}
          resultsPagingError={results.error}
          onRetryResults={() => void results.fetchNextPage()}
          onInspect={inspectExecution}
        />
      )}
      {selectedRun && (
        <ExtractionCandidates
          artifact={artifact}
          artifactError={artifactError}
          busy={busy}
          verifying={verify.isPending}
          resultRows={resultRows}
          inputsFor={inputsFor}
          selectedParse={selectedParse}
          onVerify={(batch) => {
            setActionMessage('');
            verify.mutate(batch);
          }}
          onLoadArtifact={() => void loadArtifact()}
        />
      )}
      {actionMessage && <p role="status">{actionMessage}</p>}
      {verify.isError &&
        verify.error instanceof ApiError &&
        verify.error.code === 'processing_capacity_exhausted' && (
          <Button variant="outline" disabled={busy} onClick={retryVerify}>
            Retry verification
          </Button>
        )}
      {search.execution && executionQuery.isPending && (
        <p role="status">Loading verification execution…</p>
      )}
      {search.execution && executionQuery.isError && (
        <div role="alert">
          {message(executionQuery.error, 'execution')}{' '}
          <Button onClick={() => void executionQuery.refetch()}>Retry</Button>
        </div>
      )}
      {executionQuery.isError &&
        executionQuery.error instanceof ApiError &&
        executionQuery.error.code === 'verification_not_found' && (
          <p>This execution was not found in this tender.</p>
        )}
      {execution && !notPart && (
        <ExecutionPanel
          tenderId={tenderId}
          execution={execution}
          parsedArtifact={parsedArtifact.data}
          artifact={artifactMatches(execution) ? artifact : undefined}
          decisions={decisions.data ?? []}
          decisionsLoading={decisions.isPending}
          decisionsError={decisions.isError ? message(decisions.error, 'decisions') : ''}
          onInspect={(index, e) => {
            setTrigger(e.currentTarget);
            void updateSearch({ execution: execution.id, location: index, inspect: true });
          }}
        />
      )}
      <ReviewSections
        key={JSON.stringify([tenderId, document?.id ?? null, selectedRun?.id ?? null])}
        tenderId={tenderId}
        document={document}
        run={selectedRun}
        executions={historyRows}
        hasMoreExecutions={history.hasNextPage}
        artifact={artifact}
        onInspect={inspectExecution}
      />
      {notPart && <p role="status">This execution is not part of the selected extraction run.</p>}
      <EvidenceSheet
        open={sheetOpen}
        location={activeLocation}
        clue={chosenClue}
        execution={execution}
        parsedArtifact={parsedArtifact.data}
        executionLoading={executionQuery.isPending}
        executionError={
          executionQuery.isError
            ? executionQuery.error instanceof ApiError &&
              executionQuery.error.code === 'verification_not_found'
              ? 'This execution was not found in this tender.'
              : message(executionQuery.error, 'execution')
            : ''
        }
        onRetryExecution={() => void executionQuery.refetch()}
        decisions={decisions.data ?? []}
        decisionsLoading={decisions.isPending}
        decisionsError={decisions.isError ? message(decisions.error, 'decisions') : ''}
        onRetryDecisions={() => void decisions.refetch()}
        onOpenChange={(next) => {
          if (!next) {
            void updateSearch({ inspect: undefined, location: undefined });
            window.setTimeout(() => trigger?.focus(), 0);
          }
        }}
      />
    </section>
  );
}
