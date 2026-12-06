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
import type { Mode, RunDetail, RunMethod } from '../types';
import { methodLabel, methodLabelClass } from './labels';

const precedence = ['failed', 'partial', 'unknown', 'unavailable', 'completed'];
const summary = (method: RunMethod, mode: Mode) => {
  const keys =
    mode === 'extraction'
      ? ['f1', 'precision', 'recall']
      : ['operations.f1', 'operations.precision', 'acceptance.precision'];
  const key = keys.find((candidate) => method.metrics[candidate] !== undefined);
  const metric = key ? method.metrics[key] : undefined;
  const label =
    key === 'operations.precision'
      ? 'Operations precision'
      : key === 'acceptance.precision'
        ? 'Acceptance precision'
        : key?.endsWith('f1')
          ? 'F1'
          : key?.endsWith('precision')
            ? 'Precision'
            : 'Recall';
  if (!metric || metric === 'not_applicable')
    return `${label ?? 'Metric'} ${metric === 'not_applicable' ? 'Not applicable' : 'n/a'}`;
  const value = 'value' in metric ? metric.value : null;
  return `${label ?? 'Metric'} ${value == null ? 'n/a' : `${(value * 100).toFixed(1)}%`}`;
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
    const extractionMetric = precisionRecords.length
      ? `${denominator ? `${((numerator / denominator) * 100).toFixed(1)}%` : 'n/a'} ${numerator}/${denominator} · Precision (${precisionRecords.length}${precisionRecords.length === records.length ? '' : ` of ${records.length}`} documents)`
      : `n/a · Precision (0 of ${records.length} documents)`;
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

export function CaseList({ run, mode }: { run: RunDetail; mode: Mode }) {
  return (
    <section>
      <SectionHeader title="Case results" meta={`${run.cases.length} cases`} />
      <ul
        aria-label="Evaluation cases"
        className="mt-2 divide-y divide-border-subtle border-b border-border-subtle"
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
              className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 px-3 py-3 hover:bg-surface-hover focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:grid-cols-[minmax(0,1fr)_24rem_1rem]"
            >
              <span className="min-w-0">
                <span className="block font-medium">{item.case_id}</span>
                <span className="mt-1 inline-flex rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                  {item.cohort ?? 'Cohort unknown'} / {item.split ?? 'Split unknown'}
                </span>
                <span className="mt-1 flex flex-col gap-1 sm:hidden">
                  {grouped(item.methods, mode).map((method) => (
                    <span key={method.key} className="text-xs">
                      <span className={`font-medium ${methodLabelClass(method.id)}`}>
                        {method.label}
                      </span>{' '}
                      · <Status value={method.status} /> · {method.metric}
                    </span>
                  ))}
                </span>
              </span>
              <span className="hidden min-w-[24rem] flex-col gap-1 sm:flex">
                {grouped(item.methods, mode).map((method) => (
                  <span key={method.key} className="text-xs whitespace-nowrap">
                    <span className={`font-medium ${methodLabelClass(method.id)}`}>
                      {method.label}
                    </span>{' '}
                    · <Status value={method.status} /> · {method.metric}
                  </span>
                ))}
              </span>
              <ChevronRight aria-hidden="true" className="size-4 text-muted-foreground" />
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
  return (
    <span className="inline-flex items-center gap-1">
      <Icon aria-hidden="true" className="size-3.5" />
      {labels[value] ?? labels.unknown}
    </span>
  );
}
