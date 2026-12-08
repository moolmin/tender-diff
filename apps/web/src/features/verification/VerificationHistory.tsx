import type { InfiniteData, UseInfiniteQueryResult } from '@tanstack/react-query';
import type { MouseEvent } from 'react';
import { FileSearch } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Identifier } from '@/components/workspace';
import { formatDateTime } from '@/lib/format';
import { apiErrorMessage } from '@/lib/api/client';
import type { Clue, VerificationExecution } from './types';
import {
  asPresentation,
  inputsPath,
  matchMethodLabel,
  policyPresentation,
  resolutionPresentation,
  semanticPresentation,
  sourceMatchPresentation,
} from './status';

export function VerificationHistory({
  history,
  historyRows,
  clueFor,
  resultsPagingFailed,
  resultsPagingError,
  onRetryResults,
  onInspect,
}: {
  history: UseInfiniteQueryResult<InfiniteData<VerificationExecution[]>>;
  historyRows: VerificationExecution[];
  clueFor: (item: VerificationExecution) => Clue | undefined;
  resultsPagingFailed: boolean;
  resultsPagingError: unknown;
  onRetryResults: () => void;
  onInspect: (executionId: string, event: MouseEvent<HTMLElement>) => void;
}) {
  const loadMore = () => history.fetchNextPage();
  return (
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
          {apiErrorMessage(history.error, 'History could not be loaded.')}{' '}
          <Button onClick={() => void history.refetch()}>Retry history</Button>
        </div>
      )}
      {historyRows.length > 0 && (
        <div className="overflow-x-auto rounded-lg border bg-card shadow-panel">
          <table aria-label="Verification history" className="w-full min-w-240 text-left text-sm">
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
                        onClick={(e) => onInspect(item.id, e)}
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
          {apiErrorMessage(history.error, 'More execution history could not be loaded.')}{' '}
          <Button variant="outline" onClick={() => void loadMore()}>
            Retry loading more
          </Button>
        </div>
      )}
      {resultsPagingFailed && (
        <div role="alert">
          {apiErrorMessage(resultsPagingError, 'More current results could not be loaded.')}{' '}
          <Button variant="outline" onClick={onRetryResults}>
            Retry loading more
          </Button>
        </div>
      )}
    </section>
  );
}
