import type { ReactNode } from 'react';
import type { State } from '@/features/review/types';
import { useInfiniteQuery } from '@tanstack/react-query';
import { documentKeys, listExtractionRuns } from '@/features/documents/api';
import { ChevronRight, FileSearch, ListChecks } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Note } from '@/components/workspace';
import { cn } from '@/lib/utils';
import { ChangeOperation } from './ChangesView';
import { Checkbox } from '@/components/ui/checkbox';
import type { Analysis } from './types';

export function AnalysisView({
  data,
  snapshots,
  onInspect,
  documents,
  selected,
  onProposalsChange,
}: {
  data: Analysis;
  snapshots: State[];
  onInspect: (id: string, b: HTMLButtonElement) => void;
  documents: {
    id: string;
    filename: string;
  }[];
  selected: string[];
  onProposalsChange: (ids: string[]) => void;
}) {
  const descriptions = new Map(data.summary.descriptions.map((x) => [x.finding_id, x.text]));
  const findingTitle = (id: string) => {
    const finding = data.findings.find((item) => item.finding_id === id);
    if (!finding) return undefined;
    const snapshot = snapshots.find(
      (item) =>
        item.id === (finding.operation === 'remove' ? finding.from_state_id : finding.to_state_id),
    );
    return {
      finding,
      name: snapshot?.requirements.find((item) => item.id === finding.requirement_id)?.name,
    };
  };
  // Swatches only aid scanning; every count keeps its text label.
  const counts = [
    ['Material', data.summary.material_count, 'bg-primary'],
    ['Non-material', data.summary.non_material_count, 'bg-muted-foreground/55'],
    [
      'Undetermined',
      data.summary.undetermined_count,
      'border border-dashed border-muted-foreground',
    ],
  ] as const;
  return (
    <div className="space-y-8">
      <section>
        <div className="flex items-center gap-2">
          <h3 className="text-xs font-medium text-muted-foreground">Generated summary</h3>
          <DerivedTag />
        </div>
        <p className="mt-2 max-w-3xl leading-6">{data.summary.text}</p>
        <div className="mt-2 space-y-1">
          <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs text-muted-foreground">
            <CoverageDot status={data.summary.coverage.status} />
            Coverage: {data.summary.coverage.status}
            {data.summary.coverage.reasons.map((x) => (
              <span key={x}> · {x}</span>
            ))}
          </p>
          {data.summary.coverage.status !== 'complete' && (
            <Note>This does not establish complete coverage.</Note>
          )}
        </div>
      </section>
      <section>
        <SectionRule
          title="Findings"
          derived
          meta={
            <>
              {/* Counts describe the findings below, so they sit in this heading row. */}
              <span aria-hidden="true" className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="font-medium text-foreground">{data.summary.finding_count}</span>
                {counts.map(([label, value, swatch]) => (
                  <span key={label} className="inline-flex items-center gap-1.5">
                    <span className={cn('size-2 shrink-0 rounded-full', swatch)} />
                    {label} {value}
                  </span>
                ))}
              </span>
            </>
          }
        />
        <p className="sr-only">
          Server counts: {data.summary.finding_count} findings · {data.summary.material_count}{' '}
          material · {data.summary.non_material_count} non-material ·{' '}
          {data.summary.undetermined_count} undetermined.
        </p>
        <div className="mt-3 grid grid-cols-1 gap-3 xl:grid-cols-2">
          {data.findings.map((f) => {
            const name = findingTitle(f.finding_id)?.name;
            return (
              <article
                id={`finding-${f.finding_id}`}
                key={f.finding_id}
                aria-label={name ?? 'Unavailable'}
                className="flex flex-col rounded-lg border bg-card p-4 target:bg-accent/60"
              >
                <div className="flex items-center justify-between gap-3">
                  <ChangeOperation operation={f.operation} />
                  <span className="rounded-sm bg-muted px-1.5 py-0.5 text-xs font-medium text-muted-foreground">
                    {f.materiality}
                  </span>
                </div>
                <h4 className="mt-3 font-semibold">{name ?? 'Unavailable'}</h4>
                <p className="mt-1 text-sm text-foreground-secondary">
                  Generated: {descriptions.get(f.finding_id) ?? 'No generated description returned'}
                </p>
                <dl className="mt-3 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-xs">
                  <dt className="text-muted-foreground">Category</dt>
                  <dd className="font-mono wrap-break-word">{f.category ?? 'Not recorded'}</dd>
                  <dt className="text-muted-foreground">Materiality</dt>
                  <dd>
                    {f.materiality} · {f.materiality_reason}
                  </dd>
                  <dt className="text-muted-foreground">Semantic status</dt>
                  <dd>
                    {f.operation === 'add' || f.operation === 'remove'
                      ? 'Not applicable (requirement added/removed)'
                      : `${f.semantic_status} · ${f.comparison_reason}`}
                  </dd>
                  <dt className="text-muted-foreground">Application</dt>
                  <dd>{f.application_status}</dd>
                </dl>
                <div className="mt-auto flex flex-wrap items-end justify-between gap-2 pt-3">
                  <div className="min-w-0 font-mono text-xs break-all text-muted-foreground/80">
                    <span className="block">Finding ID: {f.finding_id}</span>
                    <span className="block">Requirement ID: {f.requirement_id}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {f.superseded_by_finding_id && (
                      <a
                        className="text-sm font-medium text-primary hover:underline"
                        href={`#finding-${f.superseded_by_finding_id}`}
                      >
                        Superseded by
                      </a>
                    )}
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-foreground-secondary hover:text-foreground"
                      aria-label={`Inspect evidence for ${name ?? f.requirement_id} (${f.operation === 'add' ? 'added' : f.operation === 'remove' ? 'removed' : 'updated'}, v${snapshots.find((s) => s.id === f.from_state_id)?.version ?? 'unknown'} → v${snapshots.find((s) => s.id === f.to_state_id)?.version ?? 'unknown'})`}
                      onClick={(e) => onInspect(f.finding_id, e.currentTarget)}
                    >
                      <FileSearch aria-hidden="true" className="size-4" />
                      Inspect evidence
                    </Button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      </section>
      <section>
        <SectionRule title="Recommended review actions (derived from this analysis)" derived />
        <Note className="mt-1">These are not obligations.</Note>
        <ul className="mt-2 divide-y divide-border-subtle">
          {data.actions.map((a) => (
            <li
              className="flex flex-col gap-x-6 gap-y-1 py-3 sm:flex-row sm:items-baseline"
              key={a.reference.action_id}
            >
              <div className="flex min-w-0 flex-1 gap-2.5">
                <ListChecks aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" />
                <div className="min-w-0">
                  <p className="text-sm">{a.text}</p>
                  <p className="text-xs text-muted-foreground">
                    Scope: {a.scope}
                    {a.scope === 'historical' ? ' — describes a past revision' : ''}
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap gap-x-3 gap-y-1 pl-6.5 sm:pl-0">
                {a.reference.findings?.finding_ids.map((id) => {
                  const item = findingTitle(id);
                  const operation = item
                    ? item.finding.operation === 'add'
                      ? 'Added'
                      : item.finding.operation === 'remove'
                        ? 'Removed'
                        : 'Updated'
                    : '';
                  return (
                    <a
                      className="text-sm font-medium text-primary hover:underline"
                      key={id}
                      href={`#finding-${id}`}
                    >
                      {item
                        ? `Finding ${item.name ?? id} (${operation})`
                        : `Finding ${id} (not in this result)`}
                    </a>
                  );
                })}
                {a.reference.issue_ids.map((id) => (
                  <a
                    className="text-sm font-medium text-primary hover:underline"
                    href={`#issue-${id}`}
                    key={id}
                  >
                    {data.current_issues.some((x) => x.id === id)
                      ? `Issue ${id}`
                      : `Issue ${id} (not in this result)`}
                  </a>
                ))}
              </div>
            </li>
          ))}
        </ul>
      </section>
      <div className="grid grid-cols-1 gap-x-10 gap-y-8 border-t pt-6 lg:grid-cols-2">
        <section>
          <h3 className="font-semibold">Current observations (not range-scoped)</h3>
          <div className="mt-3 space-y-4 text-sm text-foreground-secondary">
            <section>
              <h4 className="text-xs font-medium text-muted-foreground">Unresolved issues</h4>
              {data.current_issues.length === 0 ? (
                <p className="mt-1">None returned</p>
              ) : (
                data.current_issues.map((x) => (
                  <article
                    id={`issue-${x.id}`}
                    key={x.id}
                    className="mt-2 space-y-1 border-t pt-2 first-of-type:border-0 first-of-type:pt-0"
                  >
                    <h5 className="font-medium text-foreground">{x.kind}</h5>
                    <p>{x.description}</p>
                    <p className="text-xs text-muted-foreground">
                      Evidence: {x.evidence_ids.join(', ') || 'None recorded'}
                    </p>
                    <Button
                      variant="outline"
                      size="sm"
                      aria-label={`Inspect evidence for issue ${x.kind} ${x.id}`}
                      onClick={(event) => onInspect(x.id, event.currentTarget)}
                    >
                      Inspect issue evidence
                    </Button>
                  </article>
                ))
              )}
            </section>
            <section>
              <h4 className="text-xs font-medium text-muted-foreground">Document coverage</h4>
              <ul className="mt-2 divide-y divide-border-subtle">
                {data.current_coverage.map((x) => (
                  <li key={x.source_document_id} className="flex items-start gap-2 py-2 first:pt-0">
                    <CoverageDot status={x.status} className="mt-1.5" />
                    <span className="min-w-0 text-xs wrap-break-word">
                      Document {x.source_document_id} coverage: {x.status}
                      {x.reason ? ` · ${x.reason}` : ''}
                      {x.unresolved_reference_ids.length
                        ? ` · unresolved references: ${x.unresolved_reference_ids.join(', ')}`
                        : ''}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        </section>
        <section className="text-sm text-foreground-secondary">
          <h3 className="font-semibold text-foreground">Historical coverage</h3>
          <dl className="mt-3 space-y-2">
            {(
              [
                ['Issues', data.historical_issue_coverage],
                ['Documents', data.historical_document_coverage],
              ] as const
            ).map(([label, coverage]) => (
              <div key={label} className="flex items-start gap-2">
                <CoverageDot status={coverage.status} className="mt-1.5" />
                <p>
                  {label}: {coverage.status} · {coverage.reasons.join('; ')}
                </p>
              </div>
            ))}
          </dl>
        </section>
      </div>
      {documents.length > 0 && (
        <details className="group border-t pt-4" open={selected.length > 0}>
          <summary
            className={cn(
              'flex cursor-pointer list-none items-center gap-1.5 rounded-sm',
              'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
              '[&::-webkit-details-marker]:hidden',
            )}
          >
            <ChevronRight
              aria-hidden="true"
              className="size-4 text-muted-foreground transition-transform group-open:rotate-90 motion-reduce:transition-none"
            />
            <h3 className="font-semibold">Include unverified proposals (optional)</h3>
            {selected.length > 0 && (
              <span className="text-xs text-muted-foreground tabular-nums">
                {selected.length} selected
              </span>
            )}
          </summary>
          <div className="mt-2 pl-5.5">
            <p className="mb-3 text-sm text-muted-foreground">
              Successful extraction runs are selectable; proposal statuses remain unknown.
            </p>
            {documents.map((d) => (
              <ProposalRunSelector
                key={d.id}
                document={d}
                selected={selected}
                onChange={onProposalsChange}
              />
            ))}
          </div>
        </details>
      )}
      {data.proposal_selection.items.length > 0 && (
        <section>
          <SectionRule title="Selected proposals (unverified; not applied)" />
          <div className="mt-3 grid grid-cols-1 gap-3 xl:grid-cols-2">
            {data.proposal_selection.items.map((p) => (
              <article className="space-y-1 rounded-lg border bg-card p-4 text-sm" key={p.identity}>
                <p className="font-medium">
                  Proposed — application status unknown, review status unknown; not applied
                </p>
                <p className="text-xs text-muted-foreground">
                  Run ID: <span className="font-mono break-all">{p.run_id}</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  Source document ID:{' '}
                  <span className="font-mono break-all">{p.source_document_id}</span>
                </p>
                <div className="space-y-0.5 pt-1 text-foreground-secondary">
                  <p>Intent: {p.proposal.intent}</p>
                  <p>Category: {p.proposal.category}</p>
                  <p>Target description: {p.proposal.target_description ?? 'not provided'}</p>
                  <p>Previous value: {p.proposal.previous_value ?? 'not provided'}</p>
                  <p>Proposed value: {p.proposal.proposed_value ?? 'not provided'}</p>
                  <p>Issue: {p.proposal.issue ?? 'not provided'}</p>
                </div>
                {p.proposal.target_quote && (
                  <blockquote className="mt-2 rounded-md bg-muted/60 px-3 py-2 text-xs">
                    Unverified extraction clue: {p.proposal.target_quote}
                  </blockquote>
                )}
                {p.proposal.evidence.map((e, index) => (
                  <blockquote className="mt-2 rounded-md bg-muted/60 px-3 py-2 text-xs" key={index}>
                    Unverified extraction clue · page {e.page_number ?? 'unknown'}:{' '}
                    {e.quote ?? 'not provided'}
                  </blockquote>
                ))}
              </article>
            ))}
          </div>
        </section>
      )}
      <Note className="justify-center text-center">
        Derived analysis, computed for this pair on request; not saved; not authoritative tender
        state.
      </Note>
    </div>
  );
}

function DerivedTag() {
  return (
    <span className="shrink-0 rounded-sm bg-muted px-1.5 py-0.5 text-xs font-medium text-muted-foreground">
      Derived
    </span>
  );
}

// A section title followed by a hairline rule, so sections separate without extra boxes.
function SectionRule({
  title,
  meta,
  derived,
}: {
  title: string;
  meta?: ReactNode;
  derived?: boolean;
}) {
  return (
    <div className="flex items-center gap-3">
      <h3 className="shrink-0 font-semibold">{title}</h3>
      {derived && <DerivedTag />}
      {meta && <span className="text-xs text-muted-foreground tabular-nums">{meta}</span>}
      <span aria-hidden="true" className="h-px flex-1 bg-border" />
    </div>
  );
}

// The status word always sits beside the dot; the dot only helps scanning.
function CoverageDot({ status, className }: { status: string; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        'inline-block size-2 shrink-0 rounded-full',
        status === 'complete' ? 'bg-primary' : 'border border-muted-foreground bg-card',
        className,
      )}
    />
  );
}

function ProposalRunSelector({
  document,
  selected,
  onChange,
}: {
  document: { id: string; filename: string };
  selected: string[];
  onChange: (ids: string[]) => void;
}) {
  const runs = useInfiniteQuery({
    queryKey: documentKeys.extractionRuns(document.id),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => listExtractionRuns(document.id, pageParam),
    getNextPageParam: (page, _pages, offset) => (page.length === 100 ? offset + 100 : undefined),
  });
  const rows = runs.data?.pages.flat() ?? [];
  return (
    <div className="mb-3 space-y-1.5 text-sm">
      <p className="font-medium">{document.filename}</p>
      {runs.isError ? (
        <p role="alert">Extraction runs unavailable: {runs.error.message}</p>
      ) : (
        <>
          {rows.length === 0 && runs.isSuccess && <p>No extraction runs in the loaded list.</p>}
          {rows
            .filter((run) => run.outcome === 'success' && run.artifact_available)
            .map((run) => (
              <label className="flex items-center gap-2" key={run.id}>
                <Checkbox
                  aria-label={`Include successful run ${run.id}`}
                  checked={selected.includes(run.id)}
                  onCheckedChange={(checked) =>
                    onChange(
                      checked === true
                        ? [...selected, run.id]
                        : selected.filter((id) => id !== run.id),
                    )
                  }
                />{' '}
                Include successful run <span className="font-mono text-xs break-all">{run.id}</span>
              </label>
            ))}
          {runs.hasNextPage && (
            <p className="text-xs text-muted-foreground">More extraction runs may exist.</p>
          )}
          {runs.hasNextPage && (
            <Button
              variant="outline"
              onClick={() => void runs.fetchNextPage()}
              disabled={runs.isFetchingNextPage}
            >
              Load more runs
            </Button>
          )}
        </>
      )}
    </div>
  );
}
