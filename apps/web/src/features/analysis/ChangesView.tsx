import { Fragment, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { State } from '@/features/review/types';
import {
  ArrowRightLeft,
  Columns2,
  FileSearch,
  GitCommitVertical,
  Minus,
  Plus,
  Rows2,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Identifier, LineageMarker, Note } from '@/components/workspace';
import { getEvidenceExcerpts, type EvidenceExcerpt } from '@/features/state/api';
import { cn } from '@/lib/utils';
import type { Analysis } from './types';

type Row = ChangeSubject & {
  change_id: string;
  from_state_id: string;
  to_state_id: string;
  operation: string;
  evidence_ids: string[];
  comparison_reason: string | null;
};

type ChangeSubject = {
  requirement_id: string | null;
  fact_lineage_id?: string;
  previous_revision_id?: string | null;
  revision_id?: string;
  revision_ids?: string[];
};

/**
 * The requirement, or the accepted-fact row, a change concerns within one snapshot. Fact rows
 * are re-identified per snapshot, so the item's per-state row IDs select the row.
 */
export function changeTarget(state: State | undefined, item: ChangeSubject) {
  if (!state) return undefined;
  if (item.requirement_id !== null)
    return state.requirements.find((r) => r.id === item.requirement_id);
  const ids = [item.previous_revision_id, item.revision_id, ...(item.revision_ids ?? [])];
  const fact = state.accepted_facts.find((f) => ids.includes(f.id));
  return fact && { name: fact.field_name, value: fact.value, evidence_ids: fact.evidence_ids };
}

export function ChangesView({
  tenderId,
  data,
  snapshots,
  onInspect,
}: {
  tenderId: string;
  data: Analysis;
  snapshots: State[];
  onInspect: (id: string, b: HTMLButtonElement) => void;
}) {
  const [unified, setUnified] = useState(false);
  const events = data.applied_revision_events;
  const removals = data.findings.filter(
    (f) => f.operation === 'remove' && !events.some((e) => e.change_id === f.finding_id),
  );
  const rows: Row[] = [
    ...events,
    ...removals.map((f) => ({ ...f, change_id: f.finding_id, evidence_ids: f.evidence_ids })),
  ];
  const snapshot = (id: string) => snapshots.find((s) => s.id === id);
  const target = (stateId: string, row: Row) => changeTarget(snapshot(stateId), row);
  const find = (id: string) => data.findings.find((f) => f.finding_id === id);
  const name = (r: Row) =>
    target(r.to_state_id, r)?.name ?? target(r.from_state_id, r)?.name ?? 'Unavailable';

  const grouped = new Map<string, Row[]>();
  for (const row of rows)
    grouped.set(row.to_state_id, [...(grouped.get(row.to_state_id) ?? []), row]);
  const transitions = [...grouped.entries()].sort((a, b) => {
    const av = snapshot(a[0])?.version;
    const bv = snapshot(b[0])?.version;
    return av === undefined ? (bv === undefined ? 0 : 1) : bv === undefined ? -1 : av - bv;
  });

  // Rows without a finding have no category; they stay visible in an explicit group.
  const categories = new Map<string, Row[]>();
  for (const row of rows) {
    const key = find(row.change_id)?.category ?? '';
    categories.set(key, [...(categories.get(key) ?? []), row]);
  }
  const description = (id: string) =>
    data.summary.descriptions.find((d) => d.finding_id === id)?.text;

  const evidenceIds = [
    ...new Set(
      rows.flatMap((r) => [
        ...(r.operation === 'remove' ? r.evidence_ids : []),
        ...(target(r.from_state_id, r)?.evidence_ids ?? []),
        ...(target(r.to_state_id, r)?.evidence_ids ?? []),
      ]),
    ),
  ].sort();
  const excerpts = useQuery({
    queryKey: ['tenders', tenderId, 'evidence', 'excerpts', evidenceIds],
    queryFn: () => getEvidenceExcerpts(tenderId, evidenceIds),
    enabled: evidenceIds.length > 0,
  });

  const cardId = (id: string) => `change-${id}`;
  const focusCard = (id: string) => {
    const card = document.getElementById(cardId(id));
    card?.scrollIntoView?.({ block: 'start' });
    card?.focus({ preventScroll: true });
  };

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_17rem]">
      <section className="min-w-0">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="font-semibold">{rows.length} recorded change rows</h3>
            <Note className="mt-1">
              Applied changes recorded between v{data.baseline_version} and v{data.target_version};
              this is not a net difference or a complete amendment log. Coverage is unknown. Source
              excerpts show where stored evidence quotes appear in parsed page text.
            </Note>
          </div>
          <Button
            variant="outline"
            size="sm"
            aria-pressed={unified}
            onClick={() => setUnified((v) => !v)}
          >
            {unified ? (
              <Rows2 aria-hidden="true" className="size-4" />
            ) : (
              <Columns2 aria-hidden="true" className="size-4" />
            )}
            Unified view
          </Button>
        </div>
        {excerpts.isError && (
          <div role="alert" className="mt-4 flex items-center gap-3 text-sm">
            Source excerpts unavailable: {excerpts.error.message}
            <Button variant="outline" size="sm" onClick={() => void excerpts.refetch()}>
              Retry
            </Button>
          </div>
        )}
        <div className="mt-5 space-y-8">
          {transitions.map(([toStateId, groupRows]) => {
            const toVersion = snapshot(toStateId)?.version;
            const fromVersion = snapshot(groupRows[0].from_state_id)?.version;
            return (
              <section key={toStateId} className="space-y-4">
                <h4 className="flex items-center gap-2 font-medium tabular-nums">
                  <GitCommitVertical aria-hidden="true" className="size-4 text-muted-foreground" />
                  {fromVersion === undefined || toVersion === undefined
                    ? 'Unknown snapshot transition'
                    : `v${fromVersion} → v${toVersion}`}
                </h4>
                {groupRows.map((e) => {
                  const f = find(e.change_id);
                  const from = target(e.from_state_id, e);
                  const to = target(e.to_state_id, e);
                  const cls = f
                    ? e.operation === 'add' || e.operation === 'remove'
                      ? 'Not applicable (requirement added/removed)'
                      : `${f.semantic_status} · ${f.comparison_reason}`
                    : e.comparison_reason === 'metadata_only'
                      ? 'Metadata-only change — no canonical finding'
                      : e.comparison_reason === 'identical'
                        ? 'Stored value unchanged — no canonical finding'
                        : `No canonical finding returned${e.comparison_reason ? ` · ${e.comparison_reason}` : ''}`;
                  const earlier = e.operation !== 'add' && from ? display(from.value) : null;
                  const later = e.operation !== 'remove' && to ? display(to.value) : null;
                  const sides = [
                    {
                      label: `Earlier · v${snapshot(e.from_state_id)?.version ?? '?'}`,
                      absent: e.operation === 'add' ? 'Not present' : from ? null : 'Unavailable',
                      value: earlier,
                      ids: e.operation === 'add' ? [] : (from?.evidence_ids ?? []),
                      side: 'earlier' as const,
                    },
                    {
                      label: `Later · v${snapshot(e.to_state_id)?.version ?? '?'}`,
                      absent: e.operation === 'remove' ? 'Removed' : to ? null : 'Unavailable',
                      value: later,
                      ids: e.operation === 'remove' ? e.evidence_ids : (to?.evidence_ids ?? []),
                      side: 'later' as const,
                    },
                  ];
                  return (
                    <article
                      key={e.change_id}
                      id={cardId(e.change_id)}
                      tabIndex={-1}
                      aria-labelledby={`${cardId(e.change_id)}-title`}
                      className={cn(
                        'scroll-mt-4 overflow-hidden rounded-lg border bg-card shadow-panel',
                        'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                      )}
                    >
                      <header className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 border-b px-4 py-3">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <h5 id={`${cardId(e.change_id)}-title`} className="font-medium">
                              {name(e)}
                            </h5>
                            <ChangeOperation operation={e.operation} />
                          </div>
                          <Identifier
                            value={e.requirement_id ?? e.fact_lineage_id ?? ''}
                            className="mt-0.5 block"
                          />
                          <p className="mt-1 text-xs text-foreground-secondary">{cls}</p>
                        </div>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="text-foreground-secondary hover:text-foreground"
                          aria-label={`Inspect evidence for ${to?.name ?? from?.name ?? e.requirement_id ?? e.fact_lineage_id} (${e.operation === 'add' ? 'added' : e.operation === 'remove' ? 'removed' : 'updated'}, v${snapshot(e.from_state_id)?.version ?? 'unknown'} → v${snapshot(e.to_state_id)?.version ?? 'unknown'})`}
                          onClick={(ev) => onInspect(e.change_id, ev.currentTarget)}
                        >
                          <FileSearch aria-hidden="true" className="size-4" />
                          Inspect evidence
                        </Button>
                      </header>
                      {unified ? (
                        <div className="space-y-3 p-4">
                          <p className="text-sm">
                            <ValueDiff earlier={earlier} later={later} side="both" />
                          </p>
                          {sides.map((s) => (
                            <Excerpts
                              key={s.side}
                              label={s.label}
                              ids={s.ids}
                              query={excerpts}
                              showLabel
                            />
                          ))}
                        </div>
                      ) : (
                        <div className="grid max-md:divide-y md:grid-cols-2 md:divide-x">
                          {sides.map((s) => (
                            <div key={s.side} className="min-w-0 space-y-3 p-4">
                              <p className="text-xs font-medium text-muted-foreground">{s.label}</p>
                              <p className="text-sm">
                                {s.absent ? (
                                  <span className="text-muted-foreground">{s.absent}</span>
                                ) : (
                                  <ValueDiff earlier={earlier} later={later} side={s.side} />
                                )}
                              </p>
                              <Excerpts label={s.label} ids={s.ids} query={excerpts} />
                            </div>
                          ))}
                        </div>
                      )}
                    </article>
                  );
                })}
              </section>
            );
          })}
        </div>
      </section>
      <aside aria-labelledby="change-summary-heading" className="lg:sticky lg:top-4 lg:self-start">
        <div className="flex items-center justify-between gap-2">
          <h3 id="change-summary-heading" className="text-sm font-semibold">
            Change summary
          </h3>
          <span className="text-xs text-muted-foreground tabular-nums">{rows.length} total</span>
        </div>
        <div className="mt-3 space-y-4">
          {[...categories.entries()].map(([category, items]) => (
            <section key={category} aria-label={categoryLabel(category)}>
              <h4 className="mb-1.5 text-xs font-medium text-foreground-secondary">
                {categoryLabel(category)} ({items.length})
              </h4>
              <ul className="-mx-2 space-y-0.5">
                {items.map((r) => (
                  <li key={r.change_id}>
                    <button
                      type="button"
                      onClick={() => focusCard(r.change_id)}
                      className={cn(
                        // Plain rows, not cards: the change cards on the left are the boxed units.
                        'w-full rounded-md px-2 py-1.5 text-left',
                        'transition-colors hover:bg-surface-hover',
                        'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                      )}
                    >
                      <span className="flex items-center gap-1.5 text-sm font-medium">
                        <OperationIcon operation={r.operation} />
                        <span className="min-w-0 truncate">{name(r)}</span>
                      </span>
                      {description(r.change_id) && (
                        <span className="mt-0.5 line-clamp-2 block text-xs text-muted-foreground">
                          {description(r.change_id)}
                        </span>
                      )}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </aside>
    </div>
  );
}

const display = (value: State['requirements'][number]['value']) => `${value.value} (${value.kind})`;

const categoryLabel = (category: string) =>
  category
    ? category.charAt(0).toUpperCase() + category.slice(1).replaceAll('_', ' ')
    : 'Uncategorized';

/** Word-level diff of two values: LCS over whitespace-separated tokens. */
export function diffWords(a: string, b: string) {
  const x = a.split(/(\s+)/);
  const y = b.split(/(\s+)/);
  const lcs = Array.from({ length: x.length + 1 }, () => new Array<number>(y.length + 1).fill(0));
  for (let i = x.length - 1; i >= 0; i--)
    for (let j = y.length - 1; j >= 0; j--)
      lcs[i][j] = x[i] === y[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
  const out: { kind: 'same' | 'removed' | 'added'; text: string }[] = [];
  let i = 0;
  let j = 0;
  while (i < x.length || j < y.length) {
    if (i < x.length && j < y.length && x[i] === y[j]) {
      out.push({ kind: 'same', text: x[i] });
      i++;
      j++;
    } else if (i < x.length && (j === y.length || lcs[i + 1][j] >= lcs[i][j + 1]))
      out.push({ kind: 'removed', text: x[i++] });
    else out.push({ kind: 'added', text: y[j++] });
  }
  return out.filter((part) => part.text);
}

// Struck-through deletions and underlined insertions carry the meaning; color reinforces it.
function ValueDiff({
  earlier,
  later,
  side,
}: {
  earlier: string | null;
  later: string | null;
  side: 'earlier' | 'later' | 'both';
}) {
  if (earlier === null || later === null) {
    const value = side === 'earlier' ? earlier : side === 'later' ? later : (later ?? earlier);
    return value === null ? (
      <span className="text-muted-foreground">Unavailable</span>
    ) : (
      <>{value}</>
    );
  }
  const parts = diffWords(earlier, later);
  return (
    <>
      {parts.map((part, index) =>
        part.kind === 'same' ? (
          <span key={index}>{part.text}</span>
        ) : part.kind === 'removed' ? (
          side !== 'later' && (
            <Fragment key={index}>
              <del className="rounded-xs bg-change-removed-surface text-change-removed decoration-change-removed">
                {part.text}
              </del>
              {/* Keep an adjacent replacement readable in the unified view. */}
              {side === 'both' && parts[index + 1]?.kind === 'added' && ' '}
            </Fragment>
          )
        ) : (
          side !== 'earlier' && (
            <ins
              key={index}
              className="rounded-xs bg-change-added-surface font-medium text-change-added decoration-change-added/50"
            >
              {part.text}
            </ins>
          )
        ),
      )}
    </>
  );
}

const excerptMessages: Record<string, string> = {
  ambiguous_text_match: 'The quote appears more than once on its page; no location is chosen.',
  quote_not_found:
    'The stored quote was not found in the parsed page text or table cells of this current parse.',
  page_failed: 'This page could not be parsed.',
  page_unavailable: 'The recorded page is not in the parsed document.',
  parse_unavailable: 'No parsed text is available for this document.',
  lineage_unavailable:
    'The accepted verification location is unavailable in its original parse run.',
};

function Excerpts({
  label,
  ids,
  query,
  showLabel = false,
}: {
  label: string;
  ids: string[];
  showLabel?: boolean;
  query: ReturnType<typeof useQuery<{ items: EvidenceExcerpt[]; missing_ids: string[] }>>;
}) {
  if (!ids.length) return null;
  if (query.isPending) return <Skeleton className="h-16 w-full" />;
  if (!query.data)
    return (
      <Note>{label} source excerpts could not be loaded. The stored quotes are unchanged.</Note>
    );
  const items = ids
    .map((id) => query.data.items.find((item) => item.evidence.id === id))
    .filter((item) => !!item);
  const missing = ids.filter((id) => query.data.missing_ids.includes(id));
  return (
    <div className="space-y-2" aria-label={`${label} source excerpts`} role="group">
      {showLabel && <p className="text-xs font-medium text-muted-foreground">{label}</p>}
      {items.map((item) => (
        <figure key={item.evidence.id} className="rounded-md bg-muted/50 text-sm">
          <figcaption className="flex min-w-0 items-center gap-2 px-3 pt-2 text-xs text-muted-foreground">
            <LineageMarker kind={item.document_kind} order={item.amendment_order} />
            <span className="min-w-0 truncate">{item.filename}</span>
            <span className="ml-auto shrink-0 tabular-nums">
              {item.evidence.location.page === null
                ? 'Page unknown'
                : `Page ${item.evidence.location.page}`}
            </span>
            {item.excerpt.table_cell && (
              <span className="shrink-0">
                Table {item.excerpt.table_cell.table_index + 1}, row{' '}
                {item.excerpt.table_cell.row_index + 1}, column{' '}
                {item.excerpt.table_cell.column_index + 1} (parsed table cell)
              </span>
            )}
          </figcaption>
          {item.excerpt.table_cell && (
            <p className="px-3 pt-1 text-xs text-muted-foreground">
              {item.excerpt.table_cell.basis === 'verification_lineage'
                ? 'Location from the accepted verification.'
                : 'Located again in the current parse; not the verified location.'}
            </p>
          )}
          {item.excerpt.text !== null &&
          item.excerpt.quote_start !== null &&
          item.excerpt.quote_end !== null ? (
            <>
              <blockquote className="px-3 pt-1 pb-2.5 leading-6 wrap-break-word whitespace-pre-wrap text-foreground-secondary">
                {item.excerpt.truncated_before && '… '}
                {item.excerpt.text.slice(0, item.excerpt.quote_start)}
                <mark className="rounded-xs bg-accent px-0.5 font-medium text-foreground">
                  {item.excerpt.text.slice(item.excerpt.quote_start, item.excerpt.quote_end)}
                </mark>
                {item.excerpt.text.slice(item.excerpt.quote_end)}
                {item.excerpt.truncated_after && ' …'}
              </blockquote>
              {item.excerpt.text.slice(item.excerpt.quote_start, item.excerpt.quote_end) !==
                item.evidence.quote && (
                <p className="px-3 pb-2.5 text-xs text-muted-foreground">
                  <span className="font-medium">Stored quote:</span>{' '}
                  <span className="wrap-break-word whitespace-pre-wrap">{item.evidence.quote}</span>
                </p>
              )}
            </>
          ) : (
            <div className="space-y-1 px-3 pt-1 pb-2.5">
              <blockquote className="wrap-break-word whitespace-pre-wrap">
                {item.evidence.quote}
              </blockquote>
              <p className="text-xs text-muted-foreground">
                Stored quote only. {excerptMessages[item.excerpt.status] ?? item.excerpt.status}
              </p>
            </div>
          )}
        </figure>
      ))}
      {missing.map((id) => (
        <p
          key={id}
          className="rounded-md border border-dashed px-3 py-2 text-xs text-muted-foreground"
        >
          Evidence not found for this tender: <span className="font-mono break-all">{id}</span>
        </p>
      ))}
    </div>
  );
}

const operations = {
  add: { label: 'Added', icon: Plus, className: 'bg-change-added-surface text-change-added' },
  remove: {
    label: 'Removed',
    icon: Minus,
    className: 'bg-change-removed-surface text-change-removed',
  },
  update: {
    label: 'Updated',
    icon: ArrowRightLeft,
    className: 'bg-change-modified-surface text-change-modified',
  },
};
const operation = (op: string) =>
  op === 'add' ? operations.add : op === 'remove' ? operations.remove : operations.update;

function OperationIcon({ operation: op }: { operation: string }) {
  const item = operation(op);
  const Icon = item.icon;
  return (
    <span
      className={cn(
        'inline-flex size-4 shrink-0 items-center justify-center rounded-xs',
        item.className,
      )}
    >
      <Icon aria-hidden="true" className="size-3" />
      <span className="sr-only">{`${item.label}: `}</span>
    </span>
  );
}

// Change type is carried by the label and icon; color only reinforces it.
export function ChangeOperation({ operation: op }: { operation: string }) {
  const item = operation(op);
  const Icon = item.icon;
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-xs font-medium',
        item.className,
      )}
    >
      <Icon aria-hidden="true" className="size-3" />
      {item.label}
    </span>
  );
}
