import { Link } from '@tanstack/react-router';
import {
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  CircleDashed,
  CircleHelp,
  CircleX,
} from 'lucide-react';
import { SectionHeader } from '@/components/workspace';
import { cn } from '@/lib/utils';
import type { Mode, RunDetail, RunMethod } from '../types';
import { methodLabel, methodLabelClass } from './labels';

const precedence = ['failed', 'partial', 'unknown', 'unavailable', 'completed'];
type HeadlineMetric = {
  label?: string;
  value: string;
  fraction?: string;
  context?: string;
};

const summary = (method: RunMethod, mode: Mode) => {
  const keys =
    mode === 'extraction'
      ? ['f1', 'precision', 'recall']
      : ['operations.f1', 'operations.precision', 'acceptance.precision'];
  const key = keys.find((candidate) => method.metrics[candidate] !== undefined);
  const metric = key ? method.metrics[key] : undefined;
  const label = key
    ? key === 'operations.precision'
      ? 'Operations precision'
      : key === 'acceptance.precision'
        ? 'Acceptance precision'
        : key.endsWith('f1')
          ? 'F1'
          : key.endsWith('precision')
            ? 'Precision'
            : 'Recall'
    : 'Metric';
  if (!metric || metric === 'not_applicable')
    return {
      label,
      value: metric === 'not_applicable' ? 'Not applicable' : 'n/a',
    } satisfies HeadlineMetric;
  const value = 'value' in metric ? metric.value : null;
  return {
    label,
    value: value == null ? 'n/a' : `${(value * 100).toFixed(1)}%`,
  } satisfies HeadlineMetric;
};

function grouped(methods: RunMethod[], mode: Mode) {
  const groups = new Map<string, RunMethod[]>();
  for (const method of methods) {
    const key =
      mode === 'extraction' ? method.method : `${method.method}:${method.condition ?? ''}`;
    groups.set(key, [...(groups.get(key) ?? []), method]);
  }
  return [...groups].map(([key, records]) => {
    const status =
      precedence.find((candidate) => records.some((record) => record.execution === candidate)) ??
      'unknown';
    const precisionRecords = records.flatMap((record) => {
      const metric = record.metrics.precision;
      return metric &&
        metric !== 'not_applicable' &&
        typeof metric.numerator === 'number' &&
        typeof metric.denominator === 'number'
        ? [metric]
        : [];
    });
    const numerator = precisionRecords.reduce((sum, metric) => sum + (metric.numerator ?? 0), 0);
    const denominator = precisionRecords.reduce(
      (sum, metric) => sum + (metric.denominator ?? 0),
      0,
    );
    const extractionMetric: HeadlineMetric = precisionRecords.length
      ? {
          value: denominator ? `${((numerator / denominator) * 100).toFixed(1)}%` : 'n/a',
          fraction: `${numerator}/${denominator}`,
          context: `Precision (${precisionRecords.length}${precisionRecords.length === records.length ? '' : ` of ${records.length}`} documents)`,
        }
      : { value: 'n/a', context: `Precision (0 of ${records.length} documents)` };
    return {
      key,
      label: methodLabel(records[0].condition ?? records[0].method),
      id: records[0].condition ?? records[0].method,
      status,
      metric: mode === 'extraction' ? extractionMetric : summary(records[0], mode),
      count: records.length,
    };
  });
}

function MetricResult({ metric }: { metric: HeadlineMetric }) {
  return (
    <span className="block min-w-0">
      {metric.label && <span className="text-muted-foreground">{metric.label} </span>}
      <span className="text-sm font-medium tabular-nums @md:text-xs">{metric.value}</span>
      {metric.fraction && <span className="text-muted-foreground"> {metric.fraction}</span>}
      {metric.context && (
        <span className="block text-muted-foreground @md:inline">
          <span className="hidden @md:inline"> · </span>
          {metric.context}
        </span>
      )}
    </span>
  );
}

export function CaseList({ run, mode }: { run: RunDetail; mode: Mode }) {
  return (
    <section className="@container">
      <SectionHeader title="Case results" meta={`${run.cases.length} cases`} />
      <div
        aria-hidden="true"
        className="mt-2 hidden border-b border-border-subtle px-3 pb-2 text-xs font-medium text-muted-foreground @3xl:block"
      >
        <div className="grid grid-cols-[minmax(10rem,1fr)_minmax(0,3fr)_1rem] gap-x-4">
          <span />
          <div className="grid grid-cols-[minmax(0,1fr)_7.5rem_minmax(0,1.5fr)] gap-x-2">
            <span>Method</span>
            <span>Status</span>
            <span>Headline result</span>
          </div>
          <span />
        </div>
      </div>
      <ul
        aria-label="Evaluation cases"
        className="mt-2 divide-y divide-border-subtle border-b border-border-subtle @3xl:mt-0"
      >
        {run.cases.map((item) => (
          <li key={item.case_id}>
            <Link
              to="/evaluations/$mode/runs/$runId/cases/$caseId"
              params={{
                mode: mode === 'end_to_end' ? 'end-to-end' : 'extraction',
                runId: run.id,
                caseId: item.case_id,
              }}
              search={{ run: run.id }}
              className={cn(
                'group grid grid-cols-1 items-center gap-x-4 px-3 py-3',
                'transition-colors hover:bg-surface-hover/60 focus-visible:bg-surface-hover/60',
                'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset',
                'md:grid-cols-[minmax(0,1fr)_1rem] @3xl:grid-cols-[minmax(10rem,1fr)_minmax(0,3fr)_1rem]',
              )}
            >
              <span className="min-w-0">
                <span className="block font-medium wrap-break-word">{item.case_id}</span>
                <span className="mt-1 block w-fit max-w-full rounded-full bg-muted px-2 py-0.5 text-xs wrap-anywhere text-muted-foreground">
                  {item.cohort ?? 'Cohort unknown'} / {item.split ?? 'Split unknown'}
                </span>
              </span>
              <span className="mt-3 flex min-w-0 flex-col gap-2 md:col-span-2 @md:gap-1.5 @3xl:col-span-1 @3xl:mt-0">
                {grouped(item.methods, mode).map((method) => (
                  <span
                    key={method.key}
                    className={cn(
                      'flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 rounded-md bg-muted/50 px-2.5 py-2 text-xs',
                      '@md:grid @md:grid-cols-[minmax(0,1fr)_7.5rem_minmax(0,1.5fr)] @md:items-start @md:gap-x-2 @md:rounded-none @md:bg-transparent @md:p-0',
                    )}
                  >
                    <span
                      className={`min-w-0 font-medium break-normal ${methodLabelClass(method.id)}`}
                    >
                      {method.label}
                    </span>
                    <Status value={method.status} />
                    <span className="w-full min-w-0 @md:col-span-1 @md:w-auto">
                      <MetricResult metric={method.metric} />
                    </span>
                  </span>
                ))}
              </span>
              <ChevronRight
                aria-hidden="true"
                strokeWidth={1.75}
                className={cn(
                  'col-start-2 row-start-1 hidden size-4 text-muted-foreground/50 md:block',
                  'transition-[color,translate] group-hover:translate-x-0.5 group-hover:text-foreground-secondary',
                  'motion-reduce:transition-none motion-reduce:group-hover:translate-x-0',
                  '@3xl:col-start-3',
                )}
              />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Status({ value }: { value: string }) {
  const labels: Record<string, string> = {
    completed: 'Completed',
    partial: 'Partial',
    failed: 'Failed',
    unavailable: 'Unavailable',
    unknown: 'Unknown status',
  };
  const Icon =
    (
      {
        completed: CheckCircle2,
        partial: CircleAlert,
        failed: CircleX,
        unavailable: CircleDashed,
      } as Record<string, typeof CircleHelp>
    )[value] ?? CircleHelp;
  const tone =
    {
      completed: 'border-status-connected/20 bg-status-connected/8 text-status-connected',
      partial: 'border-status-pending/25 bg-status-pending/10 text-status-pending',
      failed: 'border-status-unavailable/25 bg-status-unavailable/8 text-status-unavailable',
      unavailable: 'border-border bg-muted text-status-unknown',
    }[value] ?? 'border-border bg-muted text-status-unknown';
  return (
    <span
      className={cn(
        'inline-flex w-max min-w-max flex-nowrap items-center gap-1.5 whitespace-nowrap',
        'rounded-md border px-2 py-0.5 font-medium',
        tone,
      )}
    >
      <Icon aria-hidden="true" className="size-3.5 shrink-0" strokeWidth={2.25} />
      {labels[value] ?? labels.unknown}
    </span>
  );
}
