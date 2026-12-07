import { Link } from '@tanstack/react-router';
import { ArrowLeft } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Note } from '@/components/workspace';
import { ApiError } from '@/lib/api/client';
import { useEvaluationCase } from '../api';
import type { Mode } from '../types';
import { expectedReason } from './CaseRecordDetails';
import { EndToEnd } from './EndToEnd';
import { Extraction } from './Extraction';

export function EvaluationCasePage({
  mode,
  runId,
  caseId,
}: {
  mode: Mode;
  runId: string;
  caseId: string;
}) {
  const query = useEvaluationCase(runId, caseId);
  const modeParam = mode === 'end_to_end' ? 'end-to-end' : 'extraction';
  const modeLabel = mode === 'end_to_end' ? 'End-to-End Comparison' : 'Extraction Strategy';
  if (query.isPending)
    return (
      <div>
        <Skeleton className="h-8 w-96" />
        <Skeleton className="mt-5 h-64 w-full" />
      </div>
    );
  if (query.isError)
    return (
      <section className="py-14 text-center">
        <h1 className="text-lg font-semibold">
          {query.error instanceof ApiError &&
          query.error.status === 404 &&
          query.error.code !== 'demo_snapshot_missing'
            ? 'Case not found'
            : 'Case could not be loaded'}
        </h1>
        <p className="mt-2 text-sm text-muted-foreground">
          {query.error instanceof ApiError &&
          query.error.status === 404 &&
          query.error.code !== 'demo_snapshot_missing'
            ? 'This case does not exist in the selected run.'
            : query.error.message}
        </p>
        {!(
          query.error instanceof ApiError &&
          query.error.status === 404 &&
          query.error.code !== 'demo_snapshot_missing'
        ) && (
          <Button variant="outline" className="mt-3" onClick={() => void query.refetch()}>
            Retry
          </Button>
        )}
        <Link
          className="mt-4 inline-block text-sm underline"
          to="/evaluations/$mode"
          params={{ mode: modeParam }}
          search={{ run: runId }}
        >
          Back to Evaluations
        </Link>
      </section>
    );
  const data = query.data;
  return (
    <div className="space-y-5">
      <div className="flex min-w-0 items-center gap-2">
        <Link
          to="/evaluations/$mode"
          params={{ mode: modeParam }}
          search={{ run: runId }}
          aria-label="Go back to Evaluations"
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-md border bg-card"
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
        </Link>
        <nav aria-label="Breadcrumb" className="min-w-0">
          <ol className="flex min-w-0 items-center gap-2 overflow-x-auto text-sm whitespace-nowrap">
            <li>
              <Link to="/evaluations" className="text-muted-foreground">
                Evaluations
              </Link>
            </li>
            <li>/</li>
            <li className="text-muted-foreground">{modeLabel}</li>
            <li>/</li>
            <li>
              <Link
                to="/evaluations/$mode"
                params={{ mode: modeParam }}
                search={{ run: runId }}
                className="font-mono text-muted-foreground"
              >
                {runId.slice(0, 8)}
              </Link>
            </li>
            <li>/</li>
            <li aria-current="page" className="font-medium">
              {caseId}
            </li>
          </ol>
        </nav>
      </div>
      <h1 className="text-2xl font-semibold tracking-tight">{caseId}</h1>
      {data.expected.status === 'unavailable' && (
        <Note>
          Expected data unavailable: {expectedReason(data.expected.reason)}. Predictions remain
          available below.
        </Note>
      )}
      {mode === 'end_to_end' ? <EndToEnd data={data} /> : <Extraction data={data} />}
    </div>
  );
}
