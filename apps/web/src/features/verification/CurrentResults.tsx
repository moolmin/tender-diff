import type { InfiniteData, UseInfiniteQueryResult } from '@tanstack/react-query';
import type { MouseEvent } from 'react';
import { CircleHelp, CircleX, FileSearch } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { DemoRestrictedButton } from '@/components/demo/DemoRestricted';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import type { ExtractionArtifact } from '@/features/documents/types';
import { BulkAcceptDialog } from '@/features/review/BulkAcceptDialog';
import { formatDateTime } from '@/lib/format';
import { apiErrorMessage } from '@/lib/api/client';
import { sameInputs } from './api';
import {
  asPresentation,
  humanJudgmentReasons,
  inputsPath,
  matchMethodLabel,
  policyPresentation,
  semanticPresentation,
  sourceLimitationText,
  sourceMatchPresentation,
} from './status';
import type {
  Clue,
  VerificationInputs,
  VerificationResultsResponse,
  VerificationSearch,
} from './types';

export function CurrentResults({
  tenderId,
  results,
  resultPages,
  resultRows,
  totals,
  eligibleInputs,
  eligibleQuery,
  busy,
  verifying,
  progress,
  artifact,
  clues,
  currentState,
  sourceMatch,
  onFilterChange,
  onVerifyEligible,
  onVerifyRow,
  onInspect,
}: {
  tenderId: string;
  results: UseInfiniteQueryResult<InfiniteData<VerificationResultsResponse>>;
  resultPages: VerificationResultsResponse[];
  resultRows: VerificationResultsResponse['items'];
  totals: VerificationResultsResponse['totals'] | undefined;
  eligibleInputs: VerificationInputs[];
  eligibleQuery: { isPending: boolean; isError: boolean };
  busy: boolean;
  verifying: boolean;
  progress: { done: number; total: number } | undefined;
  artifact: ExtractionArtifact | undefined;
  clues: Clue[];
  currentState: VerificationSearch['currentState'];
  sourceMatch: VerificationSearch['sourceMatch'];
  onFilterChange: (change: Partial<VerificationSearch>) => Promise<void>;
  onVerifyEligible: () => void;
  onVerifyRow: (inputs: VerificationInputs) => void;
  onInspect: (executionId: string, event: MouseEvent<HTMLElement>) => void;
}) {
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="mr-auto">
          <h2 className="font-semibold">Current verification results</h2>
          {totals && (
            <p className="text-xs text-muted-foreground">
              Policy {resultPages[0].versions.verification_policy_version} · implementation{' '}
              {resultPages[0].versions.implementation_version} · acceptance{' '}
              {resultPages[0].versions.acceptance_policy_version}. {totals.clues}{' '}
              {totals.clues === 1 ? 'clue' : 'clues'} · {totals.current} current · {totals.none} not
              verified under current policy · {totals.unordered} unordered legacy ·{' '}
              {totals.reverification_eligible} eligible.
            </p>
          )}
        </div>
        <DemoRestrictedButton
          size="sm"
          disabled={
            !totals ||
            !eligibleInputs.length ||
            busy ||
            verifying ||
            eligibleQuery.isPending ||
            eligibleQuery.isError ||
            results.isPending ||
            results.isError
          }
          onClick={onVerifyEligible}
        >
          {progress
            ? `Verifying ${progress.done + 1} of ${progress.total}…`
            : `Verify ${totals?.reverification_eligible ?? 0} ${totals?.reverification_eligible === 1 ? 'clue' : 'clues'} without a current result`}
        </DemoRestrictedButton>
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
          value={currentState ?? 'all'}
          onValueChange={(value) =>
            void onFilterChange({
              currentState:
                value === 'all' ? undefined : (value as VerificationSearch['currentState']),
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
          value={sourceMatch ?? 'all'}
          onValueChange={(value) =>
            void onFilterChange({
              sourceMatch:
                value === 'all'
                  ? undefined
                  : (value as NonNullable<VerificationSearch['sourceMatch']>),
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
          {apiErrorMessage(results.error, 'Current results could not be loaded.')}{' '}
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
                          <CircleX aria-hidden="true" className="size-4 text-muted-foreground" />
                        ) : row.current_state === 'unordered' ? (
                          <CircleHelp aria-hidden="true" className="size-4 text-muted-foreground" />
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
                          Several current-policy results exist; their order is unknown. Re-verify to
                          record an ordered result.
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
                              <CircleHelp aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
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
                          {humanJudgmentReasons[item.policy.reason] && (
                            <div className="text-xs text-muted-foreground">
                              {humanJudgmentReasons[item.policy.reason]}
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
                          <Button size="sm" variant="ghost" onClick={(e) => onInspect(item.id, e)}>
                            <FileSearch aria-hidden="true" className="size-4" />
                            Inspect
                          </Button>
                        )}
                        {row.reverification_eligible && (
                          <DemoRestrictedButton
                            size="sm"
                            variant="ghost"
                            disabled={busy || verifying}
                            onClick={() => onVerifyRow(row.inputs)}
                          >
                            Verify
                          </DemoRestrictedButton>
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
  );
}
