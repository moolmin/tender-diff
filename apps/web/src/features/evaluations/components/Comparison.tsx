/* eslint-disable @typescript-eslint/no-explicit-any -- Aggregate dictionaries retain API-defined dynamic keys. */
import { useMemo, useState } from 'react';
import { Check, ListFilter } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { Note, SectionHeader } from '@/components/workspace';
import { cn } from '@/lib/utils';
import type { MetricValue, Mode, RunDetail } from '../types';
import { methodLabel, methodLabelClass } from './labels';
import { formatMetricValue } from './format';
const getPath = (o: any, path: string): any =>
  o && Object.hasOwn(o, path) ? o[path] : path.split('.').reduce((value, key) => value?.[key], o);
const readable = (key: string) =>
  key
    .split('.')
    .at(-1)!
    .replaceAll('_', ' ')
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
const percent = (value: number | null | undefined) =>
  value == null ? 'n/a' : `${(value * 100).toFixed(1)}%`;
function Help({ children, label }: { children: React.ReactNode; label: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={label}
          className="ml-1 inline-flex rounded-sm text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <span aria-hidden="true">ⓘ</span>
        </button>
      </TooltipTrigger>
      <TooltipContent className="max-w-64">{children}</TooltipContent>
    </Tooltip>
  );
}
function MethodHeader({ column }: { column: { key: string; label: string; secondary?: string } }) {
  return (
    <>
      <span className="inline-flex items-center gap-1">
        {column.label}
        {column.key.includes('oracle') && (
          <Help label={`About ${column.label}`}>Uses ground truth; not system performance.</Help>
        )}
      </span>
      {column.secondary && column.secondary !== column.label && (
        <span className="block text-xs font-normal text-muted-foreground">{column.secondary}</span>
      )}
      {column.key.includes('oracle') && (
        <span className="block text-xs font-normal">Oracle-assisted · upper bound</span>
      )}
    </>
  );
}
function MethodColumns({
  run,
  mode,
}: {
  run: RunDetail;
  mode: Mode;
}): { key: string; label: string; secondary?: string }[] {
  if (mode === 'extraction')
    return Object.keys(run.aggregates).map((strategy) => ({
      key: strategy,
      label: methodLabel(strategy),
    }));
  const raw = Array.isArray(run.conditions)
    ? run.conditions
    : Object.entries(run.conditions ?? {}).map(([key, value]) =>
        typeof value === 'object' ? { key, ...(value as object) } : { key, label: value },
      );
  const list = raw.map((c: any) => ({
    key: c.condition ?? c.key ?? c.id ?? c.name,
    label: methodLabel(c.condition ?? c.key ?? c.id ?? c.name),
    secondary: c.label ?? c.name,
  }));
  const present = new Set(list.map((c: any) => c.key));
  return [
    ...(present.has('baseline_unassisted')
      ? [
          {
            key: 'baseline_unassisted',
            label: methodLabel('baseline_unassisted'),
            secondary: list.find((c: any) => c.key === 'baseline_unassisted')?.secondary,
          },
        ]
      : []),
    ...(present.has('tenderdiff_policy_reviewer')
      ? [
          {
            key: 'tenderdiff_policy_reviewer',
            label: methodLabel('tenderdiff_policy_reviewer'),
            secondary: list.find((c: any) => c.key === 'tenderdiff_policy_reviewer')?.secondary,
          },
        ]
      : []),
    ...(present.has('tenderdiff_oracle_reviewer')
      ? [
          {
            key: 'tenderdiff_oracle_reviewer',
            label: methodLabel('tenderdiff_oracle_reviewer'),
            secondary: list.find((c: any) => c.key === 'tenderdiff_oracle_reviewer')?.secondary,
          },
        ]
      : []),
    ...list.filter(
      (c: any) =>
        ![
          'baseline_unassisted',
          'tenderdiff_policy_reviewer',
          'tenderdiff_oracle_reviewer',
        ].includes(c.key),
    ),
  ];
}
const extractionMetrics = [
  ['normalized_value_correct', 'Value accuracy'],
  ['evidence_reference_validity', 'Evidence validity'],
  ['unsupported_claim_rate', 'Unsupported-claim rate'],
  ['precision', 'Precision'],
  ['recall', 'Recall'],
  ['execution_coverage', 'Execution coverage'],
];
const endMetrics = [
  ['final.precision', 'Final-state precision'],
  ['final.recall', 'Final-state recall'],
  ['acceptance.far', 'Acceptance FAR'],
  ['evidence.reference_validity', 'Evidence validity'],
  ['issues.recall', 'Issue detection'],
];
function groupRows(
  aggregates: Record<string, any>,
  mode: Mode,
  method: string,
  condition: string,
  cohort: string,
  split: string,
  view: string,
) {
  const base = aggregates[method];
  const node =
    mode === 'extraction' ? base?.[cohort]?.[split] : base?.[condition]?.[cohort]?.[split];
  return node?.[view];
}
function metricCell(
  metric: MetricValue | any,
  missing: boolean,
  caseCount?: number,
  nodeMissing = false,
) {
  if (nodeMissing || caseCount === 0)
    return <span className="text-muted-foreground">No scored cases</span>;
  if (metric === 'not_applicable')
    return <span className="text-muted-foreground">Not applicable</span>;
  if (metric === undefined)
    return (
      <span className="text-muted-foreground">
        {missing ? 'Not applicable' : 'No metric recorded'}
      </span>
    );
  if (metric == null)
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span tabIndex={0} className="cursor-help">
            n/a
          </span>
        </TooltipTrigger>
        <TooltipContent>undefined: zero denominator</TooltipContent>
      </Tooltip>
    );
  const micro = typeof metric === 'object' ? (metric.micro ?? metric) : undefined;
  const value = micro ? percent(micro.value) : formatMetricValue(metric);
  const fraction =
    micro?.numerator != null && micro.denominator != null
      ? `${micro.numerator}/${micro.denominator}`
      : null;
  const n = metric.macro?.contributing_case_count;
  const content = (
    <span className="inline-flex flex-col items-start gap-0.5">
      <span className="font-medium tabular-nums">{value}</span>
      {(fraction || n != null) && (
        <span className="text-xs text-muted-foreground tabular-nums">
          {fraction && <span> {fraction}</span>}
          {fraction && n != null && ' '}
          {n != null && <span>n={n}</span>}
        </span>
      )}
    </span>
  );
  return metric.macro?.value != null ? (
    <Tooltip>
      <TooltipTrigger asChild>
        <span tabIndex={0}>{content}</span>
      </TooltipTrigger>
      <TooltipContent>Macro: {percent(metric.macro.value)}</TooltipContent>
    </Tooltip>
  ) : (
    content
  );
}

function Comparison({ run, mode }: { run: RunDetail; mode: Mode }) {
  const columns = MethodColumns({ run, mode });
  const [view, setView] = useState('scored');
  const [showAll, setShowAll] = useState(false);
  const groups = useMemo(() => {
    const keys = new Set<string>();
    const add = (cohort: string, split: string) => keys.add(`${cohort}\u0000${split}`);
    const collect = (cohorts: any) => {
      for (const [cohort, splits] of Object.entries(cohorts ?? {}))
        for (const [split, aggregate] of Object.entries(splits as object))
          if ((aggregate as any)?.scored || (aggregate as any)?.all_cases) add(cohort, split);
    };
    if (mode === 'extraction') for (const method of Object.values(run.aggregates)) collect(method);
    else
      for (const method of Object.values(run.aggregates))
        for (const condition of Object.values(method as any)) collect(condition);
    return [...keys].map((key) => key.split('\u0000'));
  }, [run, mode]);
  const metricRows = mode === 'extraction' ? extractionMetrics : endMetrics;
  const hasScoredViews = groups.some(([cohort, split]) =>
    columns.some((column) => {
      const method =
        mode === 'extraction'
          ? column.key
          : column.key === 'baseline_unassisted'
            ? 'llm_only_baseline'
            : 'tenderdiff';
      return !!groupRows(run.aggregates, mode, method, column.key, cohort, split, 'scored');
    }),
  );
  const hasAllViews = groups.some(([cohort, split]) =>
    columns.some((column) => {
      const method =
        mode === 'extraction'
          ? column.key
          : column.key === 'baseline_unassisted'
            ? 'llm_only_baseline'
            : 'tenderdiff';
      return !!groupRows(run.aggregates, mode, method, column.key, cohort, split, 'all_cases');
    }),
  );
  const setViewMode = (next: string) => setView(next);
  return (
    <section className="space-y-3">
      <SectionHeader title="Method comparison" />
      <div className="flex flex-wrap items-center gap-2">
        {hasAllViews && hasScoredViews && (
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground">Cases</span>
            <div
              role="group"
              aria-label="Case view"
              className="inline-flex rounded-md border p-0.5"
            >
              <button
                type="button"
                aria-pressed={view === 'scored'}
                className={cn(
                  'inline-flex items-center gap-1 rounded px-2 py-1 text-xs',
                  view === 'scored' && 'bg-muted font-semibold',
                )}
                onClick={() => setViewMode('scored')}
              >
                <Check
                  aria-hidden="true"
                  className={cn('size-3.5', view !== 'scored' && 'invisible')}
                />
                Scored
              </button>
              <button
                type="button"
                aria-pressed={view === 'all_cases'}
                className={cn(
                  'inline-flex items-center gap-1 rounded px-2 py-1 text-xs',
                  view === 'all_cases' && 'bg-muted font-semibold',
                )}
                onClick={() => setViewMode('all_cases')}
              >
                <Check
                  aria-hidden="true"
                  className={cn('size-3.5', view !== 'all_cases' && 'invisible')}
                />
                All cases
              </button>
            </div>
          </div>
        )}
        <Button
          variant="outline"
          size="sm"
          className="h-8 px-2"
          aria-expanded={showAll}
          onClick={() => setShowAll((value) => !value)}
        >
          <ListFilter aria-hidden="true" className="size-4" />
          {showAll ? 'Show headline metrics' : 'Show all metrics'}
        </Button>
      </div>
      {groups.map(([cohort, split]) => (
        <div key={JSON.stringify([cohort, split])} className="overflow-hidden rounded-lg border">
          <div className="border-b px-3 py-2">
            <SectionHeader
              level={3}
              title={
                <>
                  Cohort: {cohort} · Split: {split}
                </>
              }
            />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[40rem] table-fixed text-sm">
              <colgroup>
                <col className="w-52" />
                <col span={columns.length} className="w-48" />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col" className="text-left">
                    Metric
                  </th>
                  {columns.map((c) => (
                    <th
                      key={c.key}
                      scope="col"
                      title={c.secondary}
                      className={cn(
                        'min-w-40 text-left',
                        c.key.includes('oracle') && 'text-muted-foreground',
                        methodLabelClass(c.key),
                      )}
                    >
                      <MethodHeader column={c} />
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {[
                  ...metricRows,
                  ...(showAll
                    ? [
                        ...new Set(
                          columns.flatMap((column) => {
                            const method =
                              mode === 'extraction'
                                ? column.key
                                : column.key === 'baseline_unassisted'
                                  ? 'llm_only_baseline'
                                  : 'tenderdiff';
                            return Object.keys(
                              groupRows(
                                run.aggregates,
                                mode,
                                method,
                                column.key,
                                cohort,
                                split,
                                view,
                              )?.metrics ?? {},
                            );
                          }),
                        ),
                      ]
                        .filter(
                          (key) =>
                            !metricRows.some(([headline]) => headline === key) &&
                            !key.startsWith('preservation.'),
                        )
                        .map((key) => [key, readable(key)] as [string, string])
                    : []),
                ].map(([key, label]) => (
                  <tr key={key}>
                    <th scope="row" className="text-left font-medium">
                      {label}
                      <Help label={`About ${label}`}>
                        {label}: micro value uses the stored numerator and denominator; n is
                        contributing cases.
                      </Help>
                    </th>
                    {columns.map((column) => {
                      const method =
                        mode === 'extraction'
                          ? column.key
                          : column.key === 'baseline_unassisted'
                            ? 'llm_only_baseline'
                            : 'tenderdiff';
                      const condition = mode === 'extraction' ? column.key : column.key;
                      const aggregate = groupRows(
                        run.aggregates,
                        mode,
                        method,
                        condition,
                        cohort,
                        split,
                        view,
                      );
                      const metric =
                        key === 'execution_coverage'
                          ? aggregate?.execution_coverage
                          : getPath(aggregate?.metrics, key);
                      const metricExists = columns.some((candidate) => {
                        const candidateMethod =
                          mode === 'extraction'
                            ? candidate.key
                            : candidate.key === 'baseline_unassisted'
                              ? 'llm_only_baseline'
                              : 'tenderdiff';
                        const candidateAggregate =
                          candidate.key === column.key
                            ? aggregate
                            : groupRows(
                                run.aggregates,
                                mode,
                                candidateMethod,
                                candidate.key,
                                cohort,
                                split,
                                view,
                              );
                        return key === 'execution_coverage'
                          ? candidateAggregate?.execution_coverage !== undefined
                          : getPath(candidateAggregate?.metrics, key) !== undefined;
                      });
                      return (
                        <td
                          key={column.key}
                          className={column.key.includes('oracle') ? 'text-muted-foreground' : ''}
                        >
                          {metricCell(
                            metric,
                            metric === undefined && metricExists,
                            aggregate?.case_count,
                            aggregate === undefined,
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
                {mode === 'end_to_end' &&
                  Object.keys(run.aggregates).includes('tenderdiff') &&
                  [
                    ...new Set(
                      columns.flatMap((column) => {
                        const method =
                          column.key === 'baseline_unassisted' ? 'llm_only_baseline' : 'tenderdiff';
                        const metrics =
                          groupRows(run.aggregates, mode, method, column.key, cohort, split, view)
                            ?.metrics ?? {};
                        return Object.keys(metrics).filter((key) =>
                          /^preservation\.\d+\.metric$/.test(key),
                        );
                      }),
                    ),
                  ].map((key) => (
                    <tr key={`pres-${key}`}>
                      <th scope="row" className="text-left font-medium">
                        Preservation after A{Number(key.split('.')[1]) + 1}
                        <Help label={`About Preservation after A${Number(key.split('.')[1]) + 1}`}>
                          Preservation metric after the amendment, over unaffected requirements.
                        </Help>
                      </th>
                      {columns.map((column) => {
                        const method =
                          column.key === 'baseline_unassisted' ? 'llm_only_baseline' : 'tenderdiff';
                        const aggregate = groupRows(
                          run.aggregates,
                          mode,
                          method,
                          column.key,
                          cohort,
                          split,
                          view,
                        );
                        const m = aggregate?.metrics?.[key];
                        const metricExists = columns.some((candidate) => {
                          const candidateMethod =
                            candidate.key === 'baseline_unassisted'
                              ? 'llm_only_baseline'
                              : 'tenderdiff';
                          const candidateAggregate =
                            candidate.key === column.key
                              ? aggregate
                              : groupRows(
                                  run.aggregates,
                                  mode,
                                  candidateMethod,
                                  candidate.key,
                                  cohort,
                                  split,
                                  view,
                                );
                          return candidateAggregate?.metrics?.[key] !== undefined;
                        });
                        return (
                          <td key={column.key}>
                            {metricCell(
                              m,
                              m === undefined && metricExists,
                              aggregate?.case_count,
                              aggregate === undefined,
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
      {mode === 'end_to_end' && (
        <div className="mt-6 space-y-3 border-t pt-4">
          <SectionHeader title="TenderDiff diagnostics" meta="Not comparable to baseline" />
          <Note>These diagnostic metrics have no baseline counterpart.</Note>
          {groups.map(([cohort, split]) => {
            const diagnosticColumns = columns.filter(
              (column) => column.key !== 'baseline_unassisted',
            );
            if (!diagnosticColumns.length) return null;
            return (
              <div
                key={JSON.stringify([cohort, split])}
                className="overflow-hidden rounded-lg border"
              >
                <div className="border-b px-3 py-2">
                  <SectionHeader
                    level={3}
                    title={
                      <>
                        Cohort: {cohort} · Split: {split}
                      </>
                    }
                  />
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[40rem] table-fixed text-sm">
                    <colgroup>
                      <col className="w-52" />
                      <col span={diagnosticColumns.length} className="w-48" />
                    </colgroup>
                    <thead>
                      <tr>
                        <th scope="col" className="text-left">
                          Diagnostic
                        </th>
                        {diagnosticColumns.map((column) => (
                          <th
                            key={column.key}
                            scope="col"
                            title={column.secondary}
                            className={cn(
                              'text-left',
                              column.key.includes('oracle') && 'text-muted-foreground',
                              methodLabelClass(column.key),
                            )}
                          >
                            <MethodHeader column={column} />
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {['review_burden', 'false_positive_acceptance', 'unnecessary_deferral'].map(
                        (key) => (
                          <tr key={key}>
                            <th scope="row" className="text-left font-medium">
                              {readable(key)}
                            </th>
                            {diagnosticColumns.map((column) =>
                              (() => {
                                const aggregate = groupRows(
                                  run.aggregates,
                                  mode,
                                  'tenderdiff',
                                  column.key,
                                  cohort,
                                  split,
                                  view,
                                );
                                return (
                                  <td key={column.key}>
                                    {metricCell(
                                      aggregate?.metrics?.[`candidate_diagnostics.${key}`],
                                      false,
                                      aggregate?.case_count,
                                      aggregate === undefined,
                                    )}
                                  </td>
                                );
                              })(),
                            )}
                          </tr>
                        ),
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

export { Comparison };
