import { AlertCircle, CheckCircle2, CircleHelp } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { useExtractionRuns, useParseRuns } from './api';
import type { ExtractionRunResponse } from './types';
import { errorMessage } from './utils';
import { apiErrorMessage } from '@/lib/api/client';

export function ParseHistory({ query }: { query: ReturnType<typeof useParseRuns> }) {
  if (query.isPending)
    return <Skeleton aria-label="Loading parsing history" className="mt-3 h-16 w-full" />;
  if (query.isError)
    return (
      <div className="mt-3 text-sm" role="alert">
        {apiErrorMessage(query.error, 'Parsing history could not be loaded.')}{' '}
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

export function ExtractionHistory({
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
        {apiErrorMessage(query.error, 'Extraction history could not be loaded.')}{' '}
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
export function Outcome({ value }: { value: string }) {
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
