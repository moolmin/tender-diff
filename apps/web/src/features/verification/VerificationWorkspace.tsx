import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from '@tanstack/react-router';
import { useRef, useState } from 'react';
import { CircleHelp, CircleX, FileSearch, FileText } from 'lucide-react';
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
import { formatDateTime } from '@/lib/format';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import {
  acquireWorkspaceOperation,
  documentContentUrl,
  loadExtractionArtifact,
  loadParseArtifact,
  WorkspaceBusyError,
  useDocuments,
  useExtractionRuns,
  useParseRuns,
  useWorkspaceBusy,
} from '@/features/documents/api';
import type {
  Candidate,
  ExtractionArtifact,
  ParsedDocumentArtifact,
  Proposal,
} from '@/features/documents/types';
import { DecisionForm, ReviewSections } from '@/features/review/ReviewSections';
import { BulkAcceptDialog } from '@/features/review/BulkAcceptDialog';
import { DecisionHistory } from '@/features/review/DecisionHistory';
import {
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
import type {
  ExecutionDecision,
  VerificationExecution,
  VerificationInputs,
  VerifiedLocation,
} from './types';
import {
  policyPresentation,
  resolutionPresentation,
  semanticPresentation,
  sourceMatchPresentation,
  type Presentation,
} from './status';

type Search = {
  document?: string;
  run?: string;
  parse?: string;
  execution?: string;
  location?: number;
  inspect?: true;
  currentState?: 'current' | 'unordered' | 'none';
  sourceMatch?: 'unique' | 'ambiguous' | 'not_matched' | 'unassessed';
};
const collections = ['metadata', 'requirements', 'proposals', 'instructions'] as const;
type Clue = {
  collection: string;
  candidate: Candidate | Proposal;
  candidateIndex: number;
  evidenceIndex: number;
  quote: string | null;
  page: number | null;
};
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
// Tone colors only the icon; the label carries the meaning in text.
const asPresentation = (item: Presentation) => (
  <span className="inline-flex items-start gap-1.5">
    <span className={`mt-0.5 shrink-0 [&>svg]:size-4 ${item.tone}`}>{item.icon}</span>
    <span>{item.label}</span>
  </span>
);
const inputsPath = (inputs: VerificationInputs) =>
  `${inputs.candidate.collection}[${inputs.candidate.candidate_index}].evidence[${inputs.candidate.evidence_index ?? 'no evidence index'}]`;
const sourceLimitationText = (code: string) =>
  ({
    ocr_likely_required:
      'This page likely needs OCR (parser assessment: likely required); the quote may exist in the PDF image.',
    ocr_possibly_required:
      'This page may need OCR (parser assessment: possibly required); the quote may exist in the PDF image.',
    ocr_assessment_unknown:
      'The parser could not assess OCR needs; the quote may exist in the PDF image.',
    page_text_partial: 'Only partial page text was available for matching.',
    table_extraction_partial: 'Table extraction was partial; some cell text may be unavailable.',
    table_extraction_failed: 'Table extraction failed; cell text was unavailable.',
  })[code] ?? 'Parsed source text has a recorded limitation.';
const locationDescription = (location: VerifiedLocation, artifact?: ParsedDocumentArtifact) => {
  if (location.representation !== 'table_cell' || !location.table_cell)
    return `page ${location.location.page ?? 'unknown'}, code-point offsets [${location.location.start_offset ?? 'unknown'}, ${location.location.end_offset ?? 'unknown'}), geometry ${location.geometry_mapping}`;
  const cell = location.table_cell;
  const text = artifact?.pages
    .find((page) => page.page_number === location.location.page)
    ?.tables.find((table) => table.table_index === cell.table_index)
    ?.cells.find(
      (item) => item.row_index === cell.row_index && item.column_index === cell.column_index,
    )?.text;
  const matchedText = text
    ? Array.from(text).slice(cell.start_offset, cell.end_offset).join('')
    : 'matched cell text unavailable';
  return `Table ${cell.table_index + 1}, row ${cell.row_index + 1}, column ${cell.column_index + 1} (parsed table cell): ${matchedText}`;
};
const matchMethodLabel = (
  method: 'exact' | 'whitespace_normalized' | null | undefined,
  locations: VerifiedLocation[],
) => {
  const cell = locations.some((location) => location.representation === 'table_cell');
  const page = locations.some((location) => location.representation !== 'table_cell');
  const qualifier =
    cell && page
      ? 'in page text and parsed table cell'
      : cell
        ? 'in a parsed table cell'
        : 'in page text';
  return method === 'exact'
    ? `Exact match ${qualifier}`
    : method === 'whitespace_normalized'
      ? `Whitespace-normalized match ${qualifier}`
      : 'No matching method recorded';
};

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
      {selectedRun && !selectedParse && (
        <section className="rounded-lg border bg-card p-4 text-sm text-muted-foreground">
          Choose a parse run to see current verification results. The workspace will not infer a
          current result from verification history.
        </section>
      )}
      {selectedRun && selectedParse && (
        <section className="space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <div className="mr-auto">
              <h2 className="font-semibold">Current verification results</h2>
              {totals && (
                <p className="text-xs text-muted-foreground">
                  Policy {resultPages[0].versions.verification_policy_version} · implementation{' '}
                  {resultPages[0].versions.implementation_version} · acceptance{' '}
                  {resultPages[0].versions.acceptance_policy_version}. {totals.clues}{' '}
                  {totals.clues === 1 ? 'clue' : 'clues'} · {totals.current} current · {totals.none}{' '}
                  not verified under current policy · {totals.unordered} unordered legacy ·{' '}
                  {totals.reverification_eligible} eligible.
                </p>
              )}
            </div>
            <Button
              size="sm"
              disabled={
                !totals ||
                !eligibleInputs.length ||
                busy ||
                verify.isPending ||
                eligibleQuery.isPending ||
                eligibleQuery.isError ||
                results.isPending ||
                results.isError
              }
              onClick={() => {
                setActionMessage('');
                if (eligibleInputs.length) verify.mutate(eligibleInputs);
              }}
            >
              {progress
                ? `Verifying ${progress.done + 1} of ${progress.total}…`
                : `Verify ${totals?.reverification_eligible ?? 0} ${totals?.reverification_eligible === 1 ? 'clue' : 'clues'} without a current result`}
            </Button>
            <BulkAcceptDialog
              tenderId={tenderId}
              rows={resultRows}
              // Reviewers need the extracted values, and the already-decided check needs every clue.
              disabled={
                busy || !artifact || results.isPending || results.isError || results.hasNextPage
              }
              label={(row) => {
                const clue = clues.find((candidate) =>
                  sameInputs(row.candidate, {
                    collection: candidate.collection,
                    candidate_index: candidate.candidateIndex,
                    evidence_index: candidate.evidenceIndex,
                  }),
                );
                const path = inputsPath(row.inputs);
                return clue && 'extracted_value' in clue.candidate
                  ? {
                      title: `${clue.candidate.name} (${path})`,
                      value: clue.candidate.extracted_value ?? 'No value provided',
                    }
                  : { title: path, value: 'Load the extraction artifact to see the value' };
              }}
            />
            <Select
              value={search.currentState ?? 'all'}
              onValueChange={(value) =>
                void updateSearch({
                  currentState: value === 'all' ? undefined : (value as Search['currentState']),
                })
              }
            >
              <SelectTrigger aria-label="Filter current state" className="w-40">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All states</SelectItem>
                <SelectItem value="current">Current</SelectItem>
                <SelectItem value="unordered">Unordered</SelectItem>
                <SelectItem value="none">Not current</SelectItem>
              </SelectContent>
            </Select>
            <Select
              value={search.sourceMatch ?? 'all'}
              onValueChange={(value) =>
                void updateSearch({
                  sourceMatch:
                    value === 'all' ? undefined : (value as NonNullable<Search['sourceMatch']>),
                })
              }
            >
              <SelectTrigger aria-label="Filter source match" className="w-44">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All source matches</SelectItem>
                <SelectItem value="unique">Unique</SelectItem>
                <SelectItem value="ambiguous">Ambiguous</SelectItem>
                <SelectItem value="not_matched">Not matched</SelectItem>
                <SelectItem value="unassessed">Unassessed</SelectItem>
              </SelectContent>
            </Select>
          </div>
          {results.isPending && <p role="status">Loading current verification results…</p>}
          {results.isError && (
            <div role="alert">
              Current results could not be loaded.{' '}
              <Button onClick={() => void results.refetch()}>Retry</Button>
            </div>
          )}
          {resultRows.length > 0 && (
            <div className="overflow-x-auto rounded-lg border bg-card shadow-panel">
              <table
                aria-label="Current verification results"
                className="w-full min-w-240 text-left text-sm"
              >
                <thead>
                  <tr>
                    {[
                      'Candidate',
                      'Current state',
                      'Source match',
                      'Semantic',
                      'Acceptance policy',
                      'Recorded',
                      'Actions',
                    ].map((label) => (
                      <th key={label} className="px-3">
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {resultRows.map((row) => {
                    const item = row.current_execution;
                    const v = item?.verification;
                    const clue = clues.find((candidate) =>
                      sameInputs(row.candidate, {
                        collection: candidate.collection,
                        candidate_index: candidate.candidateIndex,
                        evidence_index: candidate.evidenceIndex,
                      }),
                    );
                    const method = v?.source_match.method;
                    return (
                      <tr
                        key={`${row.candidate.collection}-${row.candidate.candidate_index}-${row.candidate.evidence_index}`}
                        className="align-top"
                      >
                        <td className="p-3">
                          <div className="font-mono text-xs">{inputsPath(row.inputs)}</div>
                          {clue && 'name' in clue.candidate && (
                            <div className="font-medium">{clue.candidate.name}</div>
                          )}
                        </td>
                        <td className="p-3">
                          <span className="inline-flex items-center gap-1.5 font-medium">
                            {row.current_state === 'none' ? (
                              <CircleX
                                aria-hidden="true"
                                className="size-4 text-muted-foreground"
                              />
                            ) : row.current_state === 'unordered' ? (
                              <CircleHelp
                                aria-hidden="true"
                                className="size-4 text-muted-foreground"
                              />
                            ) : null}
                            {row.current_state === 'none'
                              ? 'Not verified under the current policy'
                              : row.current_state === 'unordered'
                                ? 'Order unknown'
                                : 'Current'}
                          </span>
                          {row.current_state === 'none' && row.history.earlier_version > 0 && (
                            <div className="text-xs text-muted-foreground">
                              {row.history.earlier_version} under{' '}
                              {row.history.earlier_version === 1
                                ? 'an earlier policy'
                                : 'earlier policies'}
                            </div>
                          )}
                          {row.current_state === 'unordered' && (
                            <div className="text-xs text-muted-foreground">
                              Several current-policy results exist; their order is unknown.
                              Re-verify to record an ordered result.
                            </div>
                          )}
                        </td>
                        <td className="p-3">
                          {v && (
                            <>
                              {asPresentation(sourceMatchPresentation(v.source_match.status))}
                              {(v.source_match.status === 'unique' ||
                                v.source_match.status === 'ambiguous') &&
                                method && (
                                  <div className="text-xs text-muted-foreground">
                                    {matchMethodLabel(method, v.source_match.locations)}
                                  </div>
                                )}
                              {(v.source_match.source_text_limitations ?? []).map((limitation) => (
                                <div key={limitation} className="flex items-start gap-1.5 text-xs">
                                  <CircleHelp
                                    aria-hidden="true"
                                    className="mt-0.5 size-4 shrink-0"
                                  />
                                  {sourceLimitationText(limitation)}
                                </div>
                              ))}
                            </>
                          )}
                        </td>
                        <td className="p-3">
                          {v && asPresentation(semanticPresentation(v.semantic.status))}
                        </td>
                        <td className="p-3">
                          {item && (
                            <>
                              {asPresentation(policyPresentation(item.policy.status))}
                              {item.policy.reason ===
                                'source_matched_text_requires_human_judgment' && (
                                <div className="text-xs text-muted-foreground">
                                  Source text found — correctness needs your judgment
                                </div>
                              )}
                            </>
                          )}
                        </td>
                        <td className="p-3">
                          {item &&
                            (item.record_sequence == null ? (
                              row.current_basis === 'single_result' ? (
                                'Before ordering · only current-policy result'
                              ) : (
                                'Before ordering'
                              )
                            ) : (
                              <>
                                Recorded #{item.record_sequence}
                                {item.recorded_at ? (
                                  <time
                                    className="block text-xs text-muted-foreground"
                                    dateTime={item.recorded_at}
                                    title={item.recorded_at}
                                  >
                                    {formatDateTime(item.recorded_at)}
                                  </time>
                                ) : (
                                  <div className="text-xs text-muted-foreground">
                                    Timestamp unavailable
                                  </div>
                                )}
                              </>
                            ))}
                          <div className="text-xs text-muted-foreground">
                            {[
                              `${row.history.total} records`,
                              row.history.earlier_version > 0
                                ? `${row.history.earlier_version} under ${row.history.earlier_version === 1 ? 'an earlier policy' : 'earlier policies'}`
                                : null,
                              row.history.unsequenced > 0
                                ? `${row.history.unsequenced} recorded before ordering`
                                : null,
                            ]
                              .filter(Boolean)
                              .join(' · ')}
                          </div>
                          {row.history.decisions_on_other_executions > 0 && (
                            <div className="text-xs text-muted-foreground">
                              {row.history.decisions_on_other_executions} review{' '}
                              {row.history.decisions_on_other_executions === 1
                                ? 'decision on another result'
                                : 'decisions on other results'}
                            </div>
                          )}
                        </td>
                        <td className="p-2">
                          <div className="flex flex-col items-start">
                            {item && (
                              <Button
                                size="sm"
                                variant="ghost"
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
                                Inspect
                              </Button>
                            )}
                            {row.reverification_eligible && (
                              <Button
                                size="sm"
                                variant="ghost"
                                disabled={busy || verify.isPending}
                                onClick={() => verify.mutate([row.inputs])}
                              >
                                Verify
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {results.isSuccess && resultRows.length === 0 && (
            <p className="text-sm">
              {totals?.clues === 0
                ? 'No evidence clues in this extraction run.'
                : `No clues match these filters (${resultPages[0]?.total_matching ?? 0} matching).`}
            </p>
          )}
          {resultPages[0] && (
            <p className="text-xs text-muted-foreground">
              {resultPages[0].total_matching} matching results
            </p>
          )}
          {results.hasNextPage && (
            <Button
              variant="outline"
              disabled={results.isFetchingNextPage}
              onClick={() => void results.fetchNextPage()}
            >
              Load more current results
            </Button>
          )}
        </section>
      )}
      {selectedRun && (
        <section className="space-y-3">
          <div className="flex items-center gap-3">
            <h2 className="font-semibold">Verification history (all records)</h2>
            <span className="text-xs text-muted-foreground">
              Legacy records without a recorded order are listed first by ID; that order is not
              chronological. Newer records follow in recorded order.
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
              <table
                aria-label="Verification history"
                className="w-full min-w-240 text-left text-sm"
              >
                <thead>
                  <tr>
                    {[
                      'Candidate path',
                      'Recorded',
                      'Execution ID',
                      'Policy',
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
                          {item.record_sequence == null ? (
                            'Legacy — order unknown'
                          ) : (
                            <>
                              {item.record_sequence}
                              {item.recorded_at ? (
                                <time
                                  className="block text-xs text-muted-foreground"
                                  dateTime={item.recorded_at}
                                  title={item.recorded_at}
                                >
                                  {formatDateTime(item.recorded_at)}
                                </time>
                              ) : (
                                <div className="text-xs text-muted-foreground">
                                  Timestamp unavailable
                                </div>
                              )}
                            </>
                          )}
                        </td>
                        <td className="p-3">
                          <Identifier value={item.id} />
                        </td>
                        <td className="p-3">{v.policy_version}</td>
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
                          {(v.source_match.status === 'unique' ||
                            v.source_match.status === 'ambiguous') &&
                            v.source_match.method && (
                              <div className="text-xs text-muted-foreground">
                                {matchMethodLabel(v.source_match.method, v.source_match.locations)}
                              </div>
                            )}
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
            <p className="text-sm">No verification executions for this extraction run.</p>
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
          {results.isFetchNextPageError && (
            <div role="alert">
              More current results could not be loaded.{' '}
              <Button variant="outline" onClick={() => void results.fetchNextPage()}>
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
            {/* Extraction output is a suggestion, not tender state. */}
            <span className="rounded-sm bg-muted px-1.5 py-0.5 text-xs font-medium text-muted-foreground">
              Unverified
            </span>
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
                        const result = resultRows.find((item) =>
                          sameInputs(item.candidate, {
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
                              {result
                                ? `${result.current_state === 'current' ? 'Current' : result.current_state === 'unordered' ? 'Order unknown' : 'Not verified under the current policy'} · ${result.history.total} history ${result.history.total === 1 ? 'record' : 'records'} · ${result.reverification_eligible ? 'eligible for reverification' : 'not eligible for reverification'}`
                                : 'Current state is outside the loaded result page or active filters.'}
                            </p>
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

function ExecutionPanel({
  tenderId,
  execution,
  parsedArtifact,
  artifact,
  decisions,
  decisionsLoading,
  decisionsError,
  onInspect,
}: {
  tenderId: string;
  execution: VerificationExecution;
  parsedArtifact?: import('@/features/documents/types').ParsedDocumentArtifact;
  artifact?: ExtractionArtifact;
  decisions: ExecutionDecision[];
  decisionsLoading: boolean;
  decisionsError: string;
  onInspect: (index: number, event: React.MouseEvent<HTMLButtonElement>) => void;
}) {
  const v = execution.verification;
  const locations = v.source_match.locations;
  return (
    <section
      className="space-y-4 rounded-md border bg-card p-4"
      aria-label={`Execution ${execution.id}`}
    >
      <h2 className="font-semibold">Verification outcome</h2>
      <p className="font-mono text-xs break-all">{execution.id}</p>
      <p className="text-sm">Verification does not accept the candidate or change tender state.</p>
      <div className="grid gap-4 sm:grid-cols-2">
        {[
          [
            'Evidence resolution',
            resolutionPresentation(v.resolution.status),
            v.resolution.diagnostic,
          ],
          [
            'Source match',
            sourceMatchPresentation(v.source_match.status),
            v.source_match.method
              ? matchMethodLabel(v.source_match.method, locations)
              : v.source_match.diagnostic,
          ],
          ['Semantic', semanticPresentation(v.semantic.status), v.semantic.diagnostic],
          [
            'Acceptance policy',
            policyPresentation(execution.policy.status),
            execution.policy.reason === 'source_matched_text_requires_human_judgment'
              ? 'Source text found — correctness needs your judgment'
              : execution.policy.reason,
          ],
        ].map(([label, presentation, diagnostic]) => (
          <div key={String(label)}>
            <h3 className="text-xs font-medium">{String(label)}</h3>
            {asPresentation(presentation as Presentation)}
            <p>{String(diagnostic ?? 'No diagnostic recorded')}</p>
            {label === 'Source match' &&
              (v.source_match.source_text_limitations ?? []).map((limitation) => (
                <p key={limitation} className="flex items-start gap-1.5">
                  <CircleHelp aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                  {sourceLimitationText(limitation)}
                </p>
              ))}
            {label === 'Semantic' && <p>Rule ID: {v.semantic.rule_id ?? 'Unknown'}</p>}
            {label === 'Acceptance policy' && (
              <p>Policy version: {execution.policy.verification_policy_version}</p>
            )}
          </div>
        ))}
      </div>
      <h3 className="font-medium">Matched locations</h3>
      {locations.length === 0 ? (
        <p>Location unknown — no verified page or offsets</p>
      ) : (
        <ul>
          {locations.map((loc, index) => (
            <li key={`${loc.parse_run_id}-${index}`}>
              Location {index + 1}: {locationDescription(loc, parsedArtifact)}
              <Button size="sm" variant="outline" onClick={(event) => onInspect(index, event)}>
                Inspect evidence
              </Button>
            </li>
          ))}
        </ul>
      )}
      <h3 className="font-medium">Recorded review decisions</h3>
      <DecisionHistory decisions={decisions} loading={decisionsLoading} error={decisionsError} />
      {!decisionsLoading && !decisionsError && (
        <DecisionForm
          key={execution.id}
          tenderId={tenderId}
          execution={execution}
          artifact={artifact}
        />
      )}
    </section>
  );
}

function EvidenceSheet({
  open,
  location,
  clue,
  execution,
  parsedArtifact,
  executionLoading,
  executionError,
  onRetryExecution,
  decisions,
  decisionsLoading,
  decisionsError,
  onRetryDecisions,
  onOpenChange,
}: {
  open: boolean;
  location?: VerifiedLocation;
  clue?: Clue;
  execution?: VerificationExecution;
  parsedArtifact?: import('@/features/documents/types').ParsedDocumentArtifact;
  executionLoading: boolean;
  executionError: string;
  onRetryExecution: () => void;
  decisions: ExecutionDecision[];
  decisionsLoading: boolean;
  decisionsError: string;
  onRetryDecisions: () => void;
  onOpenChange: (open: boolean) => void;
}) {
  const matchedLocation = location ?? execution?.verification.source_match.locations[0];
  const unique =
    execution?.verification.source_match.status === 'unique' &&
    !!matchedLocation &&
    matchedLocation.location.page !== null;
  const ambiguous = execution?.verification.source_match.status === 'ambiguous';
  const locations = execution?.verification.source_match.locations ?? [];
  const sourceId =
    location?.source_document_id ?? execution?.verification.inputs.source_document_id;
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        className="w-full overflow-y-auto sm:max-w-xl"
        aria-describedby="evidence-description"
      >
        <SheetHeader>
          <SheetTitle>Evidence inspector</SheetTitle>
          <SheetDescription id="evidence-description">
            Verification evidence and outcomes for this execution.
          </SheetDescription>
        </SheetHeader>
        {executionLoading ? (
          <div role="status" className="space-y-3 p-4">
            <Skeleton className="h-5 w-40" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : executionError ? (
          <div role="alert" className="p-4">
            {executionError === 'This execution was not found in this tender.'
              ? executionError
              : `Execution could not be loaded. ${executionError}`}{' '}
            <Button onClick={onRetryExecution}>Retry execution</Button>
          </div>
        ) : execution ? (
          <div className="space-y-4 px-4 pb-6 text-sm">
            <p className="font-mono break-all">{execution.id}</p>
            <p className="font-mono break-all">
              Document: {execution.verification.inputs.source_document_id}
            </p>
            <p className="font-mono break-all">
              Extraction run: {execution.verification.inputs.extraction_run_id} · artifact{' '}
              {execution.verification.inputs.extraction_artifact_sha256}
            </p>
            <p className="break-all">Candidate path: {inputsPath(execution.verification.inputs)}</p>
            <p className="font-mono break-all">
              {execution.verification.inputs.parse_artifact
                ? `Parse run: ${execution.verification.inputs.parse_artifact.run_id} · artifact ${execution.verification.inputs.parse_artifact.artifact_sha256}`
                : 'No parse run'}
            </p>
            {clue ? (
              <div>
                <h3 className="font-medium">Model-suggested clue (not observed source text)</h3>
                <p className="whitespace-pre-wrap">{clue.quote ?? 'No quote provided'}</p>
                {clue.page !== null && <p>Model-suggested page {clue.page} (unverified)</p>}
              </div>
            ) : (
              <p>Model clue is not shown for this execution.</p>
            )}
            {unique && (
              <p>
                {matchedLocation!.representation === 'table_cell'
                  ? `${matchMethodLabel(execution.verification.source_match.method, [matchedLocation!])}: `
                  : execution.verification.source_match.method === 'exact'
                    ? 'The clue text was found exactly once on page '
                    : execution.verification.source_match.method === 'whitespace_normalized'
                      ? 'The clue text was found once on page '
                      : 'The clue text was found exactly (exact-v1) once on page '}
                {matchedLocation!.representation === 'table_cell' ? (
                  locationDescription(matchedLocation!, parsedArtifact)
                ) : (
                  <>
                    {matchedLocation!.location.page}
                    {execution.verification.source_match.method === 'whitespace_normalized' &&
                      ' after whitespace normalization (line breaks and repeated spaces only)'}{' '}
                    at code-point offsets {matchedLocation!.location.start_offset}–
                    {matchedLocation!.location.end_offset}.
                  </>
                )}
              </p>
            )}
            {ambiguous && (
              <div>
                <p>The clue text occurs at multiple locations:</p>
                <ul>
                  {locations.map((loc, index) => (
                    <li key={index}>{locationDescription(loc, parsedArtifact)}</li>
                  ))}
                </ul>
              </div>
            )}
            {locations.length === 0 ? (
              <p>Location unknown — no verified page or offsets</p>
            ) : location ? (
              <p>Selected matched location: {locationDescription(location, parsedArtifact)}</p>
            ) : null}
            {locations.length > 0 && !location && (
              <ul>
                {locations.map((item, index) => (
                  <li key={`${item.parse_run_id}-${index}`}>
                    Matched location {index + 1}: {locationDescription(item, parsedArtifact)}
                  </li>
                ))}
              </ul>
            )}
            {locations.length > 0
              ? locations.map((item, index) => (
                  <a
                    key={`${item.source_document_id}-${index}`}
                    className="inline-flex min-h-11 items-center gap-2 underline"
                    href={documentContentUrl(
                      item.source_document_id,
                      item.location.page ?? undefined,
                    )}
                    target="_blank"
                    rel="noreferrer"
                    aria-label={`Open source PDF${item.location.page === null ? '' : ` at page ${item.location.page}`} (opens in a new tab)`}
                  >
                    <FileSearch aria-hidden="true" className="size-4" />
                    Open source PDF
                    {item.location.page === null ? '' : ` at page ${item.location.page}`}
                  </a>
                ))
              : sourceId && (
                  <a
                    className="inline-flex min-h-11 items-center gap-2 underline"
                    href={documentContentUrl(sourceId)}
                    target="_blank"
                    rel="noreferrer"
                    aria-label="Open source PDF (opens in a new tab)"
                  >
                    <FileSearch aria-hidden="true" className="size-4" />
                    Open source PDF
                  </a>
                )}
            <h3 className="font-medium">Recorded review decisions</h3>
            {decisionsError ? (
              <div role="alert">
                {decisionsError} <Button onClick={onRetryDecisions}>Retry decisions</Button>
              </div>
            ) : decisionsLoading ? (
              <Skeleton className="h-6 w-48" />
            ) : decisions.length ? (
              <DecisionHistory decisions={decisions} loading={false} error="" />
            ) : (
              <p>No review decisions recorded</p>
            )}
          </div>
        ) : null}
      </SheetContent>
    </Sheet>
  );
}
