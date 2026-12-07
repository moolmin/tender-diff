import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearch } from '@tanstack/react-router';
import {
  CheckCircle2,
  CircleAlert,
  CircleDashed,
  CircleHelp,
  CircleX,
  Download,
} from 'lucide-react';
import { Button, buttonVariants } from '@/components/ui/button';
import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';
import { PageHeader } from '@/components/layout/PageHeader';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { CopyButton, EmptyState, Identifier, Note } from '@/components/workspace';
import { formatDate } from '@/lib/format';
import { ApiError } from '@/lib/api/client';
import { cn } from '@/lib/utils';
import { useEvaluationRun, useEvaluationRuns } from './api';
import type { Mode } from './types';
import { Comparison } from './components/Comparison';
import { CaseList } from './components/CaseList';
import { StatusBadge } from './components/StatusBadge';
import { providerLabel } from './components/labels';

const modes: { value: Mode; label: string }[] = [
  { value: 'extraction', label: 'Extraction Strategy' },
  { value: 'end_to_end', label: 'End-to-End Comparison' },
];
function Status({ value }: { value: string }) {
  const icons: Record<string, typeof CircleHelp> = {
    completed: CheckCircle2,
    partial: CircleAlert,
    failed: CircleX,
    unavailable: CircleDashed,
  };
  const Icon = icons[value] ?? CircleHelp;
  const tone = {
    completed: 'text-status-connected',
    partial: 'text-status-pending',
    failed: 'text-status-unavailable',
    unavailable: 'text-status-unknown',
  }[value];
  return (
    <span className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap text-foreground-secondary">
      <Icon aria-hidden="true" className={cn('size-3.5', tone)} />
      {icons[value] ? value[0].toUpperCase() + value.slice(1) : 'Unknown status'}
    </span>
  );
}
const runLabel = (id: string) => id.slice(0, 8);
function runDateTime(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZone: 'UTC',
    timeZoneName: 'short',
  }).format(date);
}
function RunOption({
  run,
  includeFullId = false,
}: {
  run: { id: string; created_at: string; status: string; provider_kind: string };
  includeFullId?: boolean;
}) {
  return (
    <span className="flex min-w-0 flex-col items-start gap-0.5 leading-tight">
      <span className="flex min-w-0 items-center gap-2">
        <span className="font-mono font-medium group-data-[state=checked]:text-accent-foreground">
          {runLabel(run.id)}
        </span>
        <Status value={run.status} />
      </span>
      <span className="max-w-full text-xs wrap-break-word text-muted-foreground">
        {runDateTime(run.created_at)} · {providerLabel(run.provider_kind)}
      </span>
      {includeFullId && <span className="sr-only">Full run ID {run.id}</span>}
    </span>
  );
}

export function EvaluationsModePage({ mode }: { mode: Mode }) {
  const search = useSearch({ strict: false }) as { run?: string };
  const navigate = useNavigate({ from: '/evaluations/$mode' });
  const runs = useEvaluationRuns(mode);
  const selected = search.run ?? runs.data?.runs[0]?.id;
  const selectedRun = runs.data?.runs.find((run) => run.id === selected);
  const runQuery = useEvaluationRun(selected);
  const hasFieldCaveats = Boolean(
    runQuery.data &&
    (runQuery.data.provider_kind === 'scripted_fake' ||
      (runQuery.data.redaction.redacted_record_count ?? 0) > 0 ||
      runQuery.data.status !== 'completed'),
  );
  const [exportError, setExportError] = useState(false);
  const [exporting, setExporting] = useState(false);
  useEffect(() => {
    if (!search.run && runs.data?.runs[0]?.id)
      void navigate({ search: (old) => ({ ...old, run: runs.data!.runs[0]!.id }), replace: true });
  }, [navigate, runs.data, search.run]);
  const exportUrl = selected
    ? `/api/evaluations/runs/${encodeURIComponent(selected)}/export`
    : undefined;
  return (
    <div>
      <PageHeader
        title="Evaluations"
        description="Extraction Strategy compares extraction methods. End-to-End Comparison evaluates resulting tender state and decisions. Experiment runs are produced by the evaluation CLI and inspected here."
        actions={
          isDemoMode() ? (
            <DemoRestrictedButton variant="outline" size="sm">
              <Download aria-hidden="true" className="size-4" />
              Export run
            </DemoRestrictedButton>
          ) : (
            <Tooltip>
              <TooltipTrigger asChild>
                <span tabIndex={!selected ? 0 : undefined}>
                  {exportUrl ? (
                    <a
                      href={exportUrl}
                      aria-disabled={exporting}
                      className={buttonVariants({ variant: 'outline', size: 'sm' })}
                      onClick={(event) => {
                        event.preventDefault();
                        if (exporting) return;
                        setExportError(false);
                        setExporting(true);
                        void fetch(exportUrl)
                          .then(async (response) => {
                            if (!response.ok) throw new Error('Export failed');
                            const blob = await response.blob();
                            const disposition = response.headers.get('Content-Disposition');
                            const filename =
                              disposition
                                ?.match(/filename\*?=(?:UTF-8''|"?)([^";]+)/i)?.[1]
                                ?.replaceAll('"', '')
                                .trim() || `evaluation-${selected}.json`;
                            const url = URL.createObjectURL(blob);
                            const link = document.createElement('a');
                            link.href = url;
                            link.download = decodeURIComponent(filename);
                            link.click();
                            URL.revokeObjectURL(url);
                          })
                          .catch(() => setExportError(true))
                          .finally(() => setExporting(false));
                      }}
                    >
                      <Download aria-hidden="true" className="size-4" />
                      Export run
                    </a>
                  ) : (
                    <Button variant="outline" size="sm" disabled>
                      <Download aria-hidden="true" className="size-4" />
                      Export run
                    </Button>
                  )}
                </span>
              </TooltipTrigger>
              {!selected && <TooltipContent>Select a run to export.</TooltipContent>}
            </Tooltip>
          )
        }
      />
      {isDemoMode() && (
        <Note className="-mt-4 mb-4">
          Empirical evaluation pending. Existing scripted synthetic runs validate the evaluation
          machinery and establish no comparative advantage.
        </Note>
      )}
      {exportError && (
        <p role="alert" className="-mt-4 mb-4 text-sm text-destructive">
          Run export failed. Try again.
        </p>
      )}
      <nav
        aria-label="Evaluation modes"
        className="mb-5 overflow-x-auto overscroll-x-contain border-b"
      >
        <ul className="flex w-max min-w-full gap-1">
          {modes.map((m) => (
            <li key={m.value}>
              <Link
                to="/evaluations/$mode"
                params={{ mode: m.value === 'end_to_end' ? 'end-to-end' : 'extraction' }}
                search={{ run: undefined }}
                activeOptions={{ exact: true, includeSearch: false }}
                activeProps={{ 'aria-current': 'page' }}
                onFocus={(event) =>
                  event.currentTarget.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
                }
                className={cn(
                  'relative inline-flex h-10 items-center px-2 text-sm whitespace-nowrap',
                  'text-muted-foreground after:absolute after:inset-x-2 after:-bottom-px after:h-0.5',
                  'hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring',
                  'focus-visible:outline-none focus-visible:ring-inset',
                  'aria-[current=page]:font-semibold aria-[current=page]:text-accent-foreground',
                  'aria-[current=page]:after:bg-primary',
                )}
              >
                {m.label}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      {runs.isPending ? (
        <div aria-label="Loading evaluations">
          <Skeleton className="mb-4 h-9 w-full sm:w-96" />
          <Skeleton className="h-52 w-full" />
          <Skeleton className="mt-5 h-48 w-full" />
        </div>
      ) : runs.isError ? (
        <section role="alert" className="py-12 text-center">
          <p>
            {runs.error instanceof ApiError && runs.error.code === 'demo_snapshot_missing'
              ? runs.error.message
              : 'Evaluation runs could not be loaded.'}
          </p>
          <Button variant="outline" className="mt-3" onClick={() => void runs.refetch()}>
            Retry
          </Button>
        </section>
      ) : runs.data.runs.length === 0 ? (
        <EmptyState icon={CircleDashed} title="No experiment runs yet">
          Experiment runs are produced by the evaluation CLI and inspected here.
          <code className="mt-3 block max-w-full overflow-x-auto rounded bg-muted px-2 py-1 font-mono text-xs">
            python -m app.evaluation run --mode {mode} &lt;dataset.json&gt; --persist --output
            .local/phase9/runs
          </code>
        </EmptyState>
      ) : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <Select
              value={selected}
              onValueChange={(id) =>
                void navigate({ search: (old) => ({ ...old, run: id }), replace: true })
              }
            >
              <SelectTrigger
                aria-label="Experiment run"
                className="h-auto min-h-11 w-full py-1.5 sm:w-[28rem] [&>span]:overflow-visible [&>span]:text-clip [&>span]:whitespace-normal"
              >
                <SelectValue placeholder="Select run" className="min-w-0 flex-1">
                  {selectedRun && <RunOption run={selectedRun} />}
                </SelectValue>
              </SelectTrigger>
              <SelectContent className="max-w-[calc(100vw-1.5rem)]">
                {runs.data.runs.map((r) => (
                  <SelectItem
                    key={r.id}
                    value={r.id}
                    title={r.id}
                    className="group h-auto items-start py-2 focus:bg-surface-hover data-[state=checked]:bg-accent"
                  >
                    <RunOption run={r} includeFullId />
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <div className="ml-auto text-xs text-muted-foreground">
              <span aria-live="polite">
                {runs.data.runs.length} {runs.data.runs.length === 1 ? 'run' : 'runs'}
              </span>
            </div>
          </div>
          {runQuery.isPending ? (
            <>
              <Skeleton className="h-24 w-full" />
              <Skeleton className="mt-5 h-64 w-full" />
            </>
          ) : runQuery.isError ? (
            <section role="alert" className="py-10 text-center">
              <h2 className="font-medium">
                {runQuery.error instanceof ApiError && runQuery.error.status === 404
                  ? 'Run not found'
                  : 'Run could not be loaded'}
              </h2>
              <p className="mt-1 text-sm text-muted-foreground">
                {runQuery.error instanceof ApiError &&
                runQuery.error.code === 'demo_snapshot_missing'
                  ? runQuery.error.message
                  : 'The selected experiment run could not be loaded.'}
              </p>
              {runQuery.error instanceof ApiError && runQuery.error.status === 404 ? (
                <Link
                  to="/evaluations/$mode"
                  params={{ mode: mode === 'end_to_end' ? 'end-to-end' : 'extraction' }}
                  search={{ run: undefined }}
                  className="mt-4 inline-block text-sm underline"
                >
                  Back to Evaluations
                </Link>
              ) : (
                <Button variant="outline" className="mt-3" onClick={() => void runQuery.refetch()}>
                  Retry
                </Button>
              )}
            </section>
          ) : (
            <>
              <section
                aria-labelledby="run-context-heading"
                className="mb-5 rounded-lg border bg-card p-4 shadow-panel"
              >
                <h2 id="run-context-heading" className="mb-3 font-semibold">
                  Run context
                </h2>
                <dl className="grid min-w-0 grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3 lg:grid-cols-4">
                  <div className="min-w-0">
                    <dt className="text-xs text-muted-foreground">Run</dt>
                    <dd className="mt-1 flex min-w-0 items-center gap-1">
                      <Identifier value={runQuery.data.id} />
                      <CopyButton value={runQuery.data.id} label="run ID" />
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Status</dt>
                    <dd className="mt-1">
                      <StatusBadge value={runQuery.data.status} />
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Provider</dt>
                    <dd className="mt-1">{providerLabel(runQuery.data.provider_kind)}</dd>
                  </div>
                  <div className="min-w-0">
                    <dt className="text-xs text-muted-foreground">Dataset</dt>
                    <dd className="mt-1 wrap-break-word">
                      {runQuery.data.dataset.id} · v{runQuery.data.dataset.version}
                    </dd>
                  </div>
                  <div className="min-w-0">
                    <dt className="text-xs text-muted-foreground">Protocol</dt>
                    <dd className="mt-1 wrap-break-word">{runQuery.data.protocol_version}</dd>
                  </div>
                  <div className="min-w-0">
                    <dt className="text-xs text-muted-foreground">Scoring</dt>
                    <dd className="mt-1 wrap-break-word">{runQuery.data.scoring_version}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Created</dt>
                    <dd className="mt-1">
                      <time dateTime={runQuery.data.created_at}>
                        {formatDate(runQuery.data.created_at)}
                      </time>
                    </dd>
                  </div>
                  <div className="col-span-2 min-w-0 sm:col-span-3 lg:col-span-1">
                    <dt className="text-xs text-muted-foreground">Scope</dt>
                    <dd className="mt-1 space-y-1">
                      {runQuery.data.cases.length === 0 ? (
                        <span>No cases recorded</span>
                      ) : (
                        [
                          ...new Set(
                            runQuery.data.cases.map(
                              (item) =>
                                `${item.cohort ?? 'Cohort unknown'} · ${item.split ?? 'Split unknown'}`,
                            ),
                          ),
                        ].map((pair) => (
                          <div key={pair} className="wrap-break-word">
                            {pair}
                          </div>
                        ))
                      )}
                    </dd>
                  </div>
                </dl>
                {(hasFieldCaveats || runQuery.data.limitations.length > 0) && (
                  <section
                    aria-labelledby="run-interpretation-heading"
                    className="mt-4 border-t pt-3"
                  >
                    <h3 id="run-interpretation-heading" className="mb-3 font-medium">
                      Interpretation
                    </h3>
                    {hasFieldCaveats && (
                      <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-3">
                        {runQuery.data.provider_kind === 'scripted_fake' && (
                          <div>
                            <dt className="text-xs font-medium text-foreground-secondary">
                              Provider
                            </dt>
                            <dd className="mt-1 text-xs leading-5 text-muted-foreground">
                              Scripted fake provider: validates the pipeline, not model quality
                            </dd>
                          </div>
                        )}
                        {(runQuery.data.redaction.redacted_record_count ?? 0) > 0 && (
                          <div>
                            <dt className="text-xs font-medium text-foreground-secondary">
                              Redaction
                            </dt>
                            <dd className="mt-1 text-xs leading-5 text-muted-foreground">
                              Quotes redacted for {runQuery.data.redaction.redacted_record_count}{' '}
                              records; rescoring unavailable
                            </dd>
                          </div>
                        )}
                        {runQuery.data.status !== 'completed' && (
                          <div>
                            <dt className="text-xs font-medium text-foreground-secondary">
                              Run status
                            </dt>
                            <dd className="mt-1">
                              <Status value={runQuery.data.status} />
                            </dd>
                          </div>
                        )}
                      </dl>
                    )}
                    {runQuery.data.limitations.length > 0 && (
                      <div className={cn('mt-3', hasFieldCaveats && 'border-t pt-3')}>
                        <h4 className="text-xs font-medium text-foreground-secondary">
                          Limitations ({runQuery.data.limitations.length})
                        </h4>
                        <ol className="mt-2 list-decimal space-y-1 pl-5 text-xs leading-5 wrap-break-word text-muted-foreground">
                          {runQuery.data.limitations.map((limitation, i) => (
                            <li key={i}>
                              {typeof limitation === 'string'
                                ? limitation
                                : JSON.stringify(limitation)}
                            </li>
                          ))}
                        </ol>
                      </div>
                    )}
                  </section>
                )}
              </section>
              <div className="space-y-8">
                <Comparison run={runQuery.data} mode={mode} />
                <CaseList run={runQuery.data} mode={mode} />
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
