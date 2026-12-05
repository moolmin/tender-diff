import type { State } from '@/features/review/types';
import { useInfiniteQuery } from '@tanstack/react-query';
import { documentKeys, listExtractionRuns } from '@/features/documents/api';
import { FileSearch } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Note } from '@/components/workspace';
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
  return (
    <div className="space-y-8">
      <p className="flex items-start gap-2 rounded-lg border border-dashed px-4 py-2.5 text-sm text-foreground-secondary">
        <span className="mt-px shrink-0 rounded-sm bg-muted px-1.5 text-xs font-medium text-muted-foreground">
          Derived
        </span>
        <span>
          Derived analysis, computed for this pair on request; not saved; not authoritative tender
          state.
        </span>
      </p>
      <section>
        <h3 className="font-semibold">Generated summary</h3>
        <p className="mt-2 max-w-3xl leading-6">{data.summary.text}</p>
        <p className="mt-3 text-xs text-muted-foreground tabular-nums">
          Server counts: {data.summary.finding_count} findings · {data.summary.material_count}{' '}
          material · {data.summary.non_material_count} non-material ·{' '}
          {data.summary.undetermined_count} undetermined.
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          Coverage: {data.summary.coverage.status}
          {data.summary.coverage.reasons.map((x) => (
            <span key={x}> · {x}</span>
          ))}
        </p>
        {data.summary.coverage.status !== 'complete' && (
          <Note className="mt-1">This does not establish complete coverage.</Note>
        )}
      </section>
      <section>
        <h3 className="mb-2 font-semibold">Findings</h3>
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full min-w-[1100px] text-left text-sm">
            <thead>
              <tr>
                {[
                  'Requirement',
                  'Operation',
                  'Category',
                  'Materiality',
                  'Semantic status',
                  'Application',
                  'Generated description',
                  'Evidence',
                ].map((x) => (
                  <th className={x === 'Evidence' ? 'sr-only' : undefined} key={x}>
                    {x}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.findings.map((f) => {
                const revisionState = snapshots.find(
                  (snapshot) =>
                    snapshot.id === (f.operation === 'remove' ? f.from_state_id : f.to_state_id),
                );
                const requirement = revisionState?.requirements.find(
                  (row) => row.id === f.requirement_id,
                );
                return (
                  <tr
                    id={`finding-${f.finding_id}`}
                    key={f.finding_id}
                    className="align-top target:bg-accent/60"
                  >
                    <th className="w-64 min-w-64 p-3 text-left font-medium">
                      {requirement?.name ?? 'Unavailable'}
                      <span className="mt-1 block font-mono text-xs font-normal break-all text-muted-foreground">
                        Finding ID: {f.finding_id}
                      </span>
                      <span className="block font-mono text-xs font-normal break-all text-muted-foreground">
                        Requirement ID: {f.requirement_id}
                      </span>
                    </th>
                    <td className="p-3 font-mono text-xs">{f.operation}</td>
                    <td className="p-3 font-mono text-xs break-words">
                      {f.category ?? 'Not recorded'}
                    </td>
                    <td className="p-3 text-xs">
                      {f.materiality} · {f.materiality_reason}
                    </td>
                    <td className="p-3 text-xs">
                      {f.operation === 'add' || f.operation === 'remove'
                        ? 'Not applicable (requirement added/removed)'
                        : `${f.semantic_status} · ${f.comparison_reason}`}
                    </td>
                    <td className="p-3 text-xs">{f.application_status}</td>
                    <td className="p-3 text-foreground-secondary">
                      Generated:{' '}
                      {descriptions.get(f.finding_id) ?? 'No generated description returned'}
                    </td>
                    <td className="p-2 text-right">
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-foreground-secondary hover:text-foreground"
                        aria-label={`Inspect evidence for ${requirement?.name ?? f.requirement_id} (${f.operation === 'add' ? 'added' : f.operation === 'remove' ? 'removed' : 'updated'}, v${snapshots.find((s) => s.id === f.from_state_id)?.version ?? 'unknown'} → v${snapshots.find((s) => s.id === f.to_state_id)?.version ?? 'unknown'})`}
                        onClick={(e) => onInspect(f.finding_id, e.currentTarget)}
                      >
                        <FileSearch aria-hidden="true" className="size-4" />
                        Inspect evidence
                      </Button>
                      {f.superseded_by_finding_id && (
                        <a
                          className="ml-2 underline"
                          href={`#finding-${f.superseded_by_finding_id}`}
                        >
                          Superseded by
                        </a>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
      <section>
        <h3 className="font-semibold">Recommended review actions (derived from this analysis)</h3>
        <p className="mt-0.5 text-sm text-muted-foreground">These are not obligations.</p>
        <div className="mt-3 divide-y divide-dashed rounded-lg border border-dashed">
          {data.actions.map((a) => (
            <article className="space-y-1 px-4 py-3" key={a.reference.action_id}>
              <p>{a.text}</p>
              <p className="text-xs text-muted-foreground">
                Scope: {a.scope}
                {a.scope === 'historical' ? ' — describes a past revision' : ''}
              </p>
              {a.reference.findings?.finding_ids.map((id) => (
                <a
                  className="mr-3 text-sm font-medium text-primary hover:underline"
                  key={id}
                  href={`#finding-${id}`}
                >
                  {(() => {
                    const finding = data.findings.find((item) => item.finding_id === id);
                    const snapshot = finding
                      ? snapshots.find(
                          (item) =>
                            item.id ===
                            (finding.operation === 'remove'
                              ? finding.from_state_id
                              : finding.to_state_id),
                        )
                      : undefined;
                    const requirement = snapshot?.requirements.find(
                      (item) => item.id === finding?.requirement_id,
                    );
                    const operation = finding
                      ? finding.operation === 'add'
                        ? 'Added'
                        : finding.operation === 'remove'
                          ? 'Removed'
                          : 'Updated'
                      : '';
                    return `Finding ${finding ? `${requirement?.name ?? id} (${operation})` : id}${finding ? '' : ' (not in this result)'}`;
                  })()}
                </a>
              ))}
              {a.reference.issue_ids.map((id) => (
                <a
                  className="mr-3 text-sm font-medium text-primary hover:underline"
                  href={`#issue-${id}`}
                  key={id}
                >
                  {data.current_issues.some((x) => x.id === id)
                    ? `Issue ${id}`
                    : `Issue ${id} (not in this result)`}
                </a>
              ))}
            </article>
          ))}
        </div>
      </section>
      <div className="grid grid-cols-1 gap-x-10 gap-y-8 border-t pt-6 lg:grid-cols-2">
        <section>
          <h3 className="font-semibold">Current observations (not range-scoped)</h3>
          <div className="mt-2 space-y-4 text-sm text-foreground-secondary">
            <section>
              <h4 className="font-medium">Unresolved issues</h4>
              {data.current_issues.length === 0 ? (
                <p>None returned</p>
              ) : (
                data.current_issues.map((x) => (
                  <article id={`issue-${x.id}`} key={x.id}>
                    <h5>{x.kind}</h5>
                    <p>{x.description}</p>
                    <p>Evidence: {x.evidence_ids.join(', ') || 'None recorded'}</p>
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
              <h4 className="font-medium">Document coverage</h4>
              {data.current_coverage.map((x) => (
                <p key={x.source_document_id}>
                  Document {x.source_document_id} coverage: {x.status}
                  {x.reason ? ` · ${x.reason}` : ''}
                  {x.unresolved_reference_ids.length
                    ? ` · unresolved references: ${x.unresolved_reference_ids.join(', ')}`
                    : ''}
                </p>
              ))}
            </section>
          </div>
        </section>
        <section className="text-sm text-foreground-secondary">
          <h3 className="font-semibold text-foreground">Historical coverage</h3>
          <p className="mt-2">
            Issues: {data.historical_issue_coverage.status} ·{' '}
            {data.historical_issue_coverage.reasons.join('; ')}
          </p>
          <p>
            Documents: {data.historical_document_coverage.status} ·{' '}
            {data.historical_document_coverage.reasons.join('; ')}
          </p>
        </section>
      </div>
      {documents.length > 0 && (
        <section>
          <h3 className="font-semibold">Include unverified proposals (optional)</h3>
          <p className="mt-0.5 mb-3 text-sm text-muted-foreground">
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
        </section>
      )}
      {data.proposal_selection.items.length > 0 && (
        <section>
          <h3 className="font-semibold">Selected proposals (unverified; not applied)</h3>
          {data.proposal_selection.items.map((p) => (
            <article
              className="mt-3 space-y-1 rounded-lg border border-dashed px-4 py-3 text-sm"
              key={p.identity}
            >
              <p>Proposed — application status unknown, review status unknown; not applied</p>
              <p>
                Run ID: <span className="font-mono break-all">{p.run_id}</span>
              </p>
              <p>
                Source document ID:{' '}
                <span className="font-mono break-all">{p.source_document_id}</span>
              </p>
              <p>Intent: {p.proposal.intent}</p>
              <p>Category: {p.proposal.category}</p>
              <p>Target description: {p.proposal.target_description ?? 'not provided'}</p>
              <p>Previous value: {p.proposal.previous_value ?? 'not provided'}</p>
              <p>Proposed value: {p.proposal.proposed_value ?? 'not provided'}</p>
              <p>Issue: {p.proposal.issue ?? 'not provided'}</p>
              {p.proposal.target_quote && (
                <blockquote>Unverified extraction clue: {p.proposal.target_quote}</blockquote>
              )}
              {p.proposal.evidence.map((e, index) => (
                <blockquote key={index}>
                  Unverified extraction clue · page {e.page_number ?? 'unknown'}:{' '}
                  {e.quote ?? 'not provided'}
                </blockquote>
              ))}
            </article>
          ))}
        </section>
      )}
    </div>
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
