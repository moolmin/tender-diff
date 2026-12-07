import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from '@tanstack/react-router';
import { useRef, useState } from 'react';
import { FileSearch, FileText } from 'lucide-react';
import { ApiError, nextPageOffset } from '@/lib/api/client';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Identifier, LineageMarker } from '@/components/workspace';
import {
  acquireWorkspaceOperation,
  loadExtractionArtifact,
  WorkspaceBusyError,
  useDocuments,
  useExtractionRuns,
  useParseRuns,
  useWorkspaceBusy,
} from '@/features/documents/api';
import type { Candidate, ExtractionArtifact } from '@/features/documents/types';
import { ReviewSections } from '@/features/review/ReviewSections';
import {
  clueInputs,
  getDecisions,
  getExecution,
  listExecutions,
  operationKey,
  sameInputs,
  verificationKeys,
  verifyCandidate,
} from './api';
import type { Clue, VerificationExecution, VerificationInputs } from './types';
import {
  asPresentation,
  inputsPath,
  policyPresentation,
  resolutionPresentation,
  semanticPresentation,
  sourceMatchPresentation,
} from './status';
import { EvidenceSheet } from './EvidenceSheet';
import { ExecutionPanel } from './ExecutionPanel';

const CURRENT_VERIFICATION_POLICY = 'source-match-and-bounded-semantics-v2';

type Search = {
  document?: string;
  run?: string;
  parse?: string;
  execution?: string;
  location?: number;
  inspect?: true;
};
const collections = ['metadata', 'requirements', 'proposals', 'instructions'] as const;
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
  const executionQuery = useQuery({
    queryKey: verificationKeys.execution(tenderId, search.execution ?? ''),
    queryFn: () => getExecution(tenderId, search.execution!),
    enabled: !!search.execution,
  });
  const execution = executionQuery.data;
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
        await client.invalidateQueries({
          queryKey: verificationKeys.history(tenderId, selectedRun.id),
        });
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
        await client.invalidateQueries({
          queryKey: verificationKeys.history(tenderId, selectedRun.id),
        });
      if (
        error instanceof ApiError &&
        (['network_error', 'invalid_response'].includes(error.code) ||
          (error.status >= 500 && error.code === 'http_error')) &&
        selectedRun
      )
        await client.refetchQueries({
          queryKey: verificationKeys.history(tenderId, selectedRun.id),
        });
    },
  });
  const clues: Clue[] = [];
  if (artifact && selectedRun?.document_kind)
    for (const collection of collections) {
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
  // ponytail: checks only loaded history pages; more than 100 executions may re-verify a clue.
  // Old executions retain history, but only a current-policy result satisfies the verify clue count.
  const isVerified = (inputs: VerificationInputs) =>
    historyRows.some(
      (item) =>
        sameInputs(item.verification.inputs, inputs) &&
        item.verification.policy_version === CURRENT_VERIFICATION_POLICY,
    );
  const unverified =
    artifact && document && selectedParse && selectedRun
      ? clueInputs(artifact, document, selectedRun, selectedParse).filter(
          (inputs) => !isVerified(inputs),
        )
      : [];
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
  const retryVerify = () => {
    const prior = verify.variables?.filter((inputs) => !isVerified(inputs));
    if (prior?.length && !busy) verify.mutate(prior);
  };
  const loadMore = () => history.fetchNextPage();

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
      <div className="grid gap-3 rounded-lg border bg-card p-3 sm:grid-cols-3">
        <div className="space-y-1.5">
          <Label htmlFor="review-document" className="text-xs text-muted-foreground">
            Source document
          </Label>
          <Select
            value={document?.id ?? ''}
            onValueChange={(value) =>
              void navigate({
                search: (old) => ({
                  ...old,
                  document: value,
                  run: undefined,
                  parse: undefined,
                  execution: undefined,
                  location: undefined,
                  inspect: undefined,
                }),
              })
            }
          >
            <SelectTrigger id="review-document">
              <SelectValue placeholder="Choose a document" />
            </SelectTrigger>
            <SelectContent>
              {documents.map((item) => (
                <SelectItem key={item.id} value={item.id}>
                  {item.filename} · {item.kind}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="review-extraction-run" className="text-xs text-muted-foreground">
            Extraction run
          </Label>
          <Select
            value={selectedRun?.id ?? ''}
            disabled={!document}
            onValueChange={(value) =>
              void navigate({
                search: (old) => ({
                  ...old,
                  run: value,
                  parse: undefined,
                  execution: undefined,
                  inspect: undefined,
                  location: undefined,
                }),
              })
            }
          >
            <SelectTrigger id="review-extraction-run">
              <SelectValue placeholder="Choose a successful run" />
            </SelectTrigger>
            <SelectContent>
              {extractionRuns.map((item) => (
                <SelectItem key={item.id} value={item.id}>
                  {item.id} · {item.started_at}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="review-parse-run" className="text-xs text-muted-foreground">
            Parse run
          </Label>
          <Select
            value={selectedParse?.id ?? ''}
            disabled={!document}
            onValueChange={(value) => void updateSearch({ parse: value })}
          >
            <SelectTrigger id="review-parse-run">
              <SelectValue placeholder="Choose a parse artifact" />
            </SelectTrigger>
            <SelectContent>
              {parseRuns.map((item) => (
                <SelectItem key={item.id} value={item.id}>
                  {item.id} · {item.started_at}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      {documentsQuery.hasNextPage && (
        <p className="text-xs text-muted-foreground">
          More documents may exist in the loaded list.
        </p>
      )}
      {documentsQuery.hasNextPage && (
        <Button
          variant="outline"
          onClick={() => void documentsQuery.fetchNextPage()}
          disabled={documentsQuery.isFetchingNextPage}
        >
          Load more documents
        </Button>
      )}
      {document && parseQuery.hasNextPage && (
        <p className="text-xs text-muted-foreground">
          More parse runs may exist in the loaded list.
        </p>
      )}
      {document && parseQuery.hasNextPage && (
        <Button
          variant="outline"
          onClick={() => void parseQuery.fetchNextPage()}
          disabled={parseQuery.isFetchingNextPage}
        >
          Load more parse runs
        </Button>
      )}
      {document && extractionQuery.hasNextPage && (
        <p className="text-xs text-muted-foreground">
          More extraction runs may exist in the loaded list.
        </p>
      )}
      {document && extractionQuery.hasNextPage && (
        <Button
          variant="outline"
          onClick={() => void extractionQuery.fetchNextPage()}
          disabled={extractionQuery.isFetchingNextPage}
        >
          Load more extraction runs
        </Button>
      )}
      {document && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-1">
          <LineageMarker kind={document.kind} order={document.amendment_order} />
          <span className="font-medium">{document.filename}</span>
          <span className="font-mono text-xs break-all text-muted-foreground">{document.id}</span>
          {!selectedParse && (
            <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <FileText aria-hidden="true" className="size-3.5" />
              Choose a parse run with an available artifact before verifying.
            </span>
          )}
        </div>
      )}
      {selectedRun && (
        <section className="space-y-3">
          <div className="flex items-center gap-3">
            <h2 className="font-semibold">Verification history</h2>
            <span className="text-xs text-muted-foreground">
              Ordered by execution ID; IDs are not chronological.
            </span>
          </div>
          {history.isPending && <p role="status">Loading execution history…</p>}
          {history.isError && (
            <div role="alert">
              History could not be loaded.{' '}
              <Button onClick={() => void history.refetch()}>Retry history</Button>
            </div>
          )}
          {historyRows.length > 0 && (
            <div className="overflow-x-auto rounded-lg border bg-card shadow-panel">
              <table className="w-full min-w-240 text-left text-sm">
                <thead>
                  <tr>
                    {[
                      'Candidate path',
                      'Execution ID',
                      'Parse run',
                      'Evidence resolution',
                      'Source match',
                      'Semantic',
                      'Acceptance policy',
                      '',
                    ].map((item) => (
                      <th key={item} className="px-3">
                        {item}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {historyRows.map((item) => {
                    const clue = clueFor(item);
                    const v = item.verification;
                    return (
                      <tr key={item.id} className="align-top">
                        <td className="p-3">
                          {inputsPath(v.inputs)}
                          {clue ? (
                            'name' in clue.candidate && <div>{clue.candidate.name}</div>
                          ) : (
                            <div className="text-xs text-muted-foreground">
                              Model clue not shown for this execution.
                            </div>
                          )}
                        </td>
                        <td className="p-3">
                          <Identifier value={item.id} />
                        </td>
                        <td className="p-3">
                          {v.inputs.parse_artifact?.run_id ? (
                            <Identifier value={v.inputs.parse_artifact.run_id} />
                          ) : (
                            'No parse run'
                          )}
                        </td>
                        <td className="p-3">
                          {asPresentation(resolutionPresentation(v.resolution.status))}
                        </td>
                        <td className="p-3">
                          {asPresentation(sourceMatchPresentation(v.source_match.status))}
                        </td>
                        <td className="p-3">
                          {asPresentation(semanticPresentation(v.semantic.status))}
                        </td>
                        <td className="p-3">
                          {asPresentation(policyPresentation(item.policy.status))}
                        </td>
                        <td className="p-2 text-right">
                          <Button
                            size="sm"
                            variant="ghost"
                            className="text-foreground-secondary hover:text-foreground"
                            onClick={(e) => {
                              setTrigger(e.currentTarget);
                              void updateSearch({
                                execution: item.id,
                                inspect: true,
                                location: undefined,
                              });
                            }}
                          >
                            <FileSearch aria-hidden="true" className="size-4" />
                            Inspect evidence
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {historyRows.length === 0 && history.isSuccess && (
            <p className="text-sm">
              No verification executions for this extraction run in the loaded list.
            </p>
          )}
          {history.hasNextPage && (
            <p className="text-xs text-muted-foreground">More executions may exist.</p>
          )}
          {history.hasNextPage && (
            <Button
              variant="outline"
              disabled={history.isFetchingNextPage}
              onClick={() => void loadMore()}
            >
              Load more
            </Button>
          )}
          {history.isFetchNextPageError && (
            <div role="alert">
              More execution history could not be loaded.{' '}
              <Button variant="outline" onClick={() => void loadMore()}>
                Retry loading more
              </Button>
            </div>
          )}
        </section>
      )}
      {selectedRun && (
        <section className="space-y-3">
          <div className="flex items-center gap-3">
            <h2 className="font-semibold">Extraction candidates</h2>
            {/* Candidates are model output, not tender state; the tag says so without a dashed frame. */}
            <span className="rounded-sm bg-muted px-1.5 py-0.5 text-xs font-medium text-muted-foreground">
              Unverified
            </span>
            {artifact && (
              <Button
                className="ml-auto"
                size="sm"
                disabled={!unverified.length || busy || verify.isPending}
                onClick={() => {
                  setActionMessage('');
                  verify.mutate(unverified);
                }}
              >
                {progress
                  ? `Verifying ${progress.done + 1} of ${progress.total}…`
                  : `Verify ${unverified.length} clues (unverified or earlier policy)`}
              </Button>
            )}
            <Button
              className={artifact ? undefined : 'ml-auto'}
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => void loadArtifact()}
            >
              {artifact ? 'Reload extraction artifact' : 'Load candidates'}
            </Button>
          </div>
          {artifactError && <p role="alert">{artifactError}</p>}
          {!artifact && (
            <p className="text-sm text-muted-foreground">
              Load candidates to inspect model-suggested clues.
            </p>
          )}
          {artifact &&
            collections.map((collection) => {
              const rows = artifact.output[collection];
              if (!Array.isArray(rows)) return null;
              const visibleRows = rows
                .map((candidate, index) => ({ candidate, index }))
                .filter(
                  ({ candidate }) =>
                    candidate && 'evidence' in candidate && Array.isArray(candidate.evidence),
                );
              if (!visibleRows.length) return null;
              return (
                <section key={collection} className="rounded-lg border bg-card">
                  <div className="flex items-baseline gap-2 px-4 py-2.5">
                    <h3 className="font-mono text-xs font-medium">{collection}</h3>
                    <span className="text-xs text-muted-foreground tabular-nums">
                      {visibleRows.length}
                    </span>
                  </div>
                  {visibleRows.map(({ candidate, index }) => (
                    <div key={index} className="border-t border-border-subtle px-4 py-3">
                      <p className="font-medium">
                        {'name' in candidate
                          ? candidate.name
                          : (candidate.target_description ?? candidate.intent)}{' '}
                        · {candidate.category} ·{' '}
                        {'status' in candidate ? candidate.status : candidate.intent} ·{' '}
                        {'extracted_value' in candidate
                          ? (candidate.extracted_value ?? 'No value provided')
                          : (candidate.proposed_value ?? 'No value provided')}
                      </p>
                      {candidate.evidence.length === 0 && (
                        <p className="mt-2 text-sm">No evidence clue provided</p>
                      )}
                      {candidate.evidence.map((evidence, evidenceIndex) => {
                        const matching = historyRows.filter(
                          (item) =>
                            artifactMatches(item) &&
                            sameInputs(item.verification.inputs.candidate, {
                              collection,
                              candidate_index: index,
                              evidence_index: evidenceIndex,
                            }),
                        );
                        const inputs = inputsFor({
                          collection,
                          candidate: candidate as Candidate,
                          candidateIndex: index,
                          evidenceIndex,
                          quote: null,
                          page: null,
                        });
                        return (
                          <div key={evidenceIndex} className="mt-2 border-l-2 border-border pl-3">
                            <p className="text-xs font-medium text-muted-foreground">
                              Evidence clue {evidenceIndex}
                            </p>
                            <p className="mt-1 text-sm">
                              Model-suggested clue (not observed source text):{' '}
                              {evidence.quote ?? 'No quote provided'}
                            </p>
                            <p className="text-xs text-muted-foreground">
                              Model-suggested page {evidence.page_number ?? 'unknown'}
                            </p>
                            <Button
                              className="mt-2"
                              variant="outline"
                              size="sm"
                              disabled={!inputs || busy || verify.isPending}
                              onClick={() => {
                                setActionMessage('');
                                if (inputs) verify.mutate([inputs]);
                              }}
                            >
                              Verify this clue
                            </Button>
                            {!selectedParse && (
                              <p className="mt-2 text-xs">
                                Select a parse run before verification.
                              </p>
                            )}
                            <p className="mt-2 text-xs text-muted-foreground">
                              {matching.length === 0
                                ? 'Not verified'
                                : `${matching.length} matching executions`}
                            </p>
                            {matching.map((item) => (
                              <span
                                key={item.id}
                                className="mr-2 font-mono text-xs text-muted-foreground"
                              >
                                {item.id}
                              </span>
                            ))}
                          </div>
                        );
                      })}
                    </div>
                  ))}
                </section>
              );
            })}
        </section>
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
        onInspect={(id, event) => {
          setTrigger(event.currentTarget);
          void updateSearch({ execution: id, inspect: true, location: undefined });
        }}
      />
      {notPart && <p role="status">This execution is not part of the selected extraction run.</p>}
      <EvidenceSheet
        open={sheetOpen}
        location={activeLocation}
        clue={chosenClue}
        execution={execution}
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
