import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { ArrowRight, CircleCheck, TriangleAlert } from 'lucide-react';
import type { ReactNode } from 'react';
import { CopyButton, Identifier, LineageMarker, Note, SectionHeader } from '@/components/workspace';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { documentKeys, listDocuments } from '@/features/documents/api';
import type { DocumentResponse } from '@/features/documents/types';
import { getHistory } from '@/features/state/api';
import { getCoverage, getIssues, getState, reviewKeys } from '@/features/review/api';
import { reviewSearch } from '@/features/review/presentation';
import { ApiError } from '@/lib/api/client';
import { useTender } from './api';

export function TenderOverview({ tenderId }: { tenderId: string }) {
  const tender = useTender(tenderId);
  const state = useQuery({
    queryKey: reviewKeys.state(tenderId),
    queryFn: () => getState(tenderId),
  });
  const history = useQuery({
    queryKey: reviewKeys.history(tenderId),
    queryFn: () => getHistory(tenderId),
  });
  const issues = useQuery({
    queryKey: reviewKeys.issues(tenderId),
    queryFn: () => getIssues(tenderId),
  });
  const coverage = useQuery({
    queryKey: reviewKeys.coverage(tenderId),
    queryFn: () => getCoverage(tenderId),
  });
  const documents = useInfiniteQuery({
    queryKey: documentKeys.list(tenderId),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => listDocuments(tenderId, pageParam),
    getNextPageParam: (page, _pages, offset) => (page.length === 100 ? offset + 100 : undefined),
  });
  const rows = documents.data?.pages[0] ?? [];
  const originals = rows.filter((item) => item.kind === 'original');
  const amendments = rows.filter((item) => item.kind === 'amendment');
  const coverageSummary = coverage.data?.reduce<
    { status: string; reason: string; count: number }[]
  >((groups, item) => {
    const existing = groups.find(
      (group) => group.status === item.status && group.reason === item.reason,
    );
    if (existing) existing.count += 1;
    else groups.push({ status: item.status, reason: item.reason, count: 1 });
    return groups;
  }, []);
  const baselineMissing =
    state.isError && state.error instanceof ApiError && state.error.code === 'baseline_missing';
  const noDocuments = documents.isSuccess && rows.length === 0 && !documents.hasNextPage;
  const compareAvailable = history.isSuccess && history.data.length >= 2;

  if (tender.isPending)
    return (
      <div className="space-y-3 py-6" aria-label="Loading tender overview">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-24 w-full" />
      </div>
    );
  if (tender.isError)
    return <p role="alert">Tender identity could not be loaded. {tender.error.message}</p>;

  const nextSteps = [
    noDocuments && (
      <NextStep
        key="register"
        to="/tenders/$tenderId/documents"
        tenderId={tenderId}
        search={{ document: undefined }}
      >
        Register the original document
      </NextStep>
    ),
    baselineMissing && originals.length > 0 && (
      <NextStep
        key="baseline"
        to="/tenders/$tenderId/review"
        tenderId={tenderId}
        search={reviewSearch}
      >
        Review the original document and establish the baseline
      </NextStep>
    ),
    state.isSuccess && amendments.length > 0 && (
      <NextStep
        key="reconcile"
        to="/tenders/$tenderId/review"
        tenderId={tenderId}
        search={reviewSearch}
      >
        Reconcile amendments in Review
      </NextStep>
    ),
    compareAvailable && (
      <NextStep
        key="compare"
        to="/tenders/$tenderId/changes"
        tenderId={tenderId}
        search={{ from: undefined, to: undefined, inspect: undefined }}
      >
        Compare revisions
      </NextStep>
    ),
  ].filter(Boolean);

  return (
    <div className="grid min-w-0 grid-cols-1 gap-x-10 gap-y-8 py-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="min-w-0 space-y-8">
        <section aria-labelledby="overview-state">
          <SectionHeader
            id="overview-state"
            title="Authoritative state"
            actions={
              state.isSuccess && (
                <OverviewLink
                  to="/tenders/$tenderId/current-state"
                  tenderId={tenderId}
                  search={{ revision: undefined, item: undefined }}
                >
                  Open current state
                </OverviewLink>
              )
            }
          />
          <div className="mt-2">
            {state.isPending ? (
              <Skeleton className="h-28 w-full" />
            ) : state.isError ? (
              baselineMissing ? (
                <p className="rounded-lg border border-dashed px-4 py-3 text-sm text-muted-foreground">
                  No baseline established yet.
                </p>
              ) : (
                <div role="alert" className="space-y-2 rounded-lg border bg-card px-4 py-3 text-sm">
                  <p>Authoritative state could not be loaded. {state.error.message}</p>
                  <Button variant="outline" size="sm" onClick={() => void state.refetch()}>
                    Retry state
                  </Button>
                </div>
              )
            ) : (
              <dl className="divide-y divide-border-subtle rounded-lg border bg-card text-sm">
                <Property label="Revision">
                  <span className="font-medium">v{state.data.version}</span>
                  <span className="text-muted-foreground">
                    {' '}
                    · as-of order {state.data.as_of_order}
                  </span>
                </Property>
                <Property label="Contents">
                  {state.data.requirements.length}{' '}
                  {state.data.requirements.length === 1 ? 'requirement' : 'requirements'} ·{' '}
                  {state.data.accepted_facts.length}{' '}
                  {state.data.accepted_facts.length === 1 ? 'accepted fact' : 'accepted facts'}
                </Property>
                <Property label="History">
                  {history.isPending ? (
                    <span role="status" className="text-muted-foreground">
                      Loading revision history…
                    </span>
                  ) : history.isError ? (
                    <span role="alert" className="flex flex-wrap items-center gap-2">
                      Revision history could not be loaded. {history.error.message}
                      <Button variant="outline" size="sm" onClick={() => void history.refetch()}>
                        Retry history
                      </Button>
                    </span>
                  ) : (
                    <>
                      {history.data.length} {history.data.length === 1 ? 'revision' : 'revisions'}
                    </>
                  )}
                </Property>
                <Property label="State ID">
                  <span className="inline-flex items-center gap-1">
                    <Identifier value={state.data.id} visible={13} />
                    <CopyButton value={state.data.id} label="state ID" />
                  </span>
                </Property>
              </dl>
            )}
            {state.isSuccess && (
              <Note className="mt-2">Coverage and completeness are unknown.</Note>
            )}
          </div>
        </section>

        <section aria-labelledby="overview-documents">
          <SectionHeader
            id="overview-documents"
            title="Documents"
            actions={
              documents.isSuccess && (
                <OverviewLink
                  to="/tenders/$tenderId/documents"
                  tenderId={tenderId}
                  search={{ document: undefined }}
                >
                  View all in Documents
                </OverviewLink>
              )
            }
          />
          <div className="mt-2">
            {documents.isPending ? (
              <Skeleton className="h-28 w-full" />
            ) : documents.isError ? (
              <div role="alert" className="space-y-2 rounded-lg border bg-card px-4 py-3 text-sm">
                <p>Documents could not be loaded. {documents.error.message}</p>
                <Button variant="outline" size="sm" onClick={() => void documents.refetch()}>
                  Retry documents
                </Button>
              </div>
            ) : (
              <>
                {rows.length === 0 && !documents.hasNextPage ? (
                  <p className="rounded-lg border border-dashed px-4 py-3 text-sm text-muted-foreground">
                    No documents registered.
                  </p>
                ) : (
                  <ol className="rounded-lg border bg-card py-1">
                    {rows.slice(0, 5).map((item, index, shown) => (
                      <DocumentRow
                        key={item.id}
                        document={item}
                        joinedAbove={
                          item.kind === 'amendment' &&
                          isPlaced(item) &&
                          index > 0 &&
                          isPlaced(shown[index - 1])
                        }
                        joinedBelow={
                          isPlaced(item) &&
                          index < shown.length - 1 &&
                          shown[index + 1].kind === 'amendment' &&
                          isPlaced(shown[index + 1])
                        }
                      />
                    ))}
                  </ol>
                )}
                <p className="mt-2 text-xs text-muted-foreground tabular-nums">
                  {originals.length} {originals.length === 1 ? 'original' : 'originals'} in the
                  loaded list · {amendments.length}{' '}
                  {amendments.length === 1 ? 'amendment' : 'amendments'} in the loaded list
                </p>
                {documents.hasNextPage && <Note className="mt-1">More documents may exist.</Note>}
              </>
            )}
          </div>
        </section>
      </div>

      <aside className="min-w-0 space-y-8">
        <section aria-labelledby="overview-next-step">
          <h2 id="overview-next-step" className="font-semibold">
            Suggested next step
          </h2>
          {nextSteps.length ? (
            <ul className="mt-2 space-y-1">{nextSteps}</ul>
          ) : (
            <p className="mt-2 text-sm text-muted-foreground">
              No next step can be suggested from the loaded records.
            </p>
          )}
        </section>

        <section aria-labelledby="overview-review" className="space-y-3">
          <SectionHeader
            id="overview-review"
            title="Open review items"
            actions={
              <OverviewLink
                to="/tenders/$tenderId/review"
                tenderId={tenderId}
                search={reviewSearch}
              >
                Open Review
              </OverviewLink>
            }
          />
          {issues.isPending ? (
            <Skeleton className="h-5 w-40" />
          ) : issues.isError ? (
            <p role="alert" className="text-sm">
              Unresolved issues could not be loaded. {issues.error.message}
            </p>
          ) : (
            <p className="flex items-center gap-2 text-sm">
              {issues.data.length > 0 ? (
                <TriangleAlert aria-hidden="true" className="size-4 text-status-pending" />
              ) : (
                <CircleCheck aria-hidden="true" className="size-4 text-muted-foreground" />
              )}
              {issues.data.length} unresolved {issues.data.length === 1 ? 'issue' : 'issues'}
            </p>
          )}
          <div>
            <h3 className="text-xs font-medium text-muted-foreground">Document coverage</h3>
            {coverage.isPending ? (
              <Skeleton className="mt-1 h-5 w-64" />
            ) : coverage.isError ? (
              <div role="alert" className="mt-1 space-y-2 text-sm">
                <p>Document coverage could not be loaded. {coverage.error.message}</p>
                <Button variant="outline" size="sm" onClick={() => void coverage.refetch()}>
                  Retry coverage
                </Button>
              </div>
            ) : coverageSummary?.length ? (
              <ul className="mt-1 space-y-1 text-sm text-foreground-secondary">
                {coverageSummary.map(({ status, reason, count }) => (
                  <li key={`${status}:${reason}`} className="wrap-break-word">
                    Coverage {status} for {count} {count === 1 ? 'document' : 'documents'} ·{' '}
                    {reason}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-1 text-sm text-muted-foreground">
                No document coverage records were returned.
              </p>
            )}
          </div>
        </section>
      </aside>
    </div>
  );
}

function Property({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[7.5rem_minmax(0,1fr)] items-baseline gap-3 px-4 py-2.5">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  );
}

type OverviewTarget =
  | '/tenders/$tenderId/current-state'
  | '/tenders/$tenderId/documents'
  | '/tenders/$tenderId/review'
  | '/tenders/$tenderId/changes';

function OverviewLink({
  to,
  tenderId,
  search,
  children,
}: {
  to: OverviewTarget;
  tenderId: string;
  search: Record<string, undefined>;
  children: ReactNode;
}) {
  return (
    <Link
      to={to}
      params={{ tenderId }}
      search={search as never}
      className={cn(
        'inline-flex min-h-8 items-center gap-1 rounded-sm text-sm font-medium text-primary hover:underline',
        'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none max-sm:min-h-11',
      )}
    >
      {children}
      <ArrowRight aria-hidden="true" className="size-3.5" />
    </Link>
  );
}

function NextStep({
  to,
  tenderId,
  search,
  children,
}: {
  to: OverviewTarget;
  tenderId: string;
  search: Record<string, undefined>;
  children: ReactNode;
}) {
  return (
    <li>
      <Link
        to={to}
        params={{ tenderId }}
        search={search as never}
        className={cn(
          'group flex min-h-11 items-center justify-between gap-3 rounded-lg border bg-card px-3 py-2 text-sm font-medium',
          'transition-colors hover:bg-surface-hover',
          'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
        )}
      >
        {children}
        <ArrowRight
          aria-hidden="true"
          className="size-4 shrink-0 text-muted-foreground group-hover:text-foreground"
        />
      </Link>
    </li>
  );
}

function isPlaced(document: DocumentResponse) {
  return document.kind === 'original' || document.amendment_order !== null;
}

// Same tree as the Documents list: amendments one level under the original, joined by an
// elbow rail only when their position is recorded.
function DocumentRow({
  document,
  joinedAbove,
  joinedBelow,
}: {
  document: DocumentResponse;
  joinedAbove: boolean;
  joinedBelow: boolean;
}) {
  const child = document.kind === 'amendment';
  const label =
    document.kind === 'original'
      ? 'Original'
      : document.amendment_order === null
        ? 'Amendment — order not confirmed'
        : `Amendment ${document.amendment_order}`;
  return (
    <li
      className={cn(
        'relative flex min-w-0 items-center gap-3 py-2 pr-4 text-sm',
        child ? 'pl-11' : 'pl-4',
      )}
    >
      {joinedAbove && (
        <>
          <span aria-hidden="true" className="absolute top-0 left-7.5 h-1/2 w-px bg-lineage-rail" />
          <span
            aria-hidden="true"
            className="absolute top-1/2 left-7.5 h-px w-3.5 bg-lineage-rail"
          />
        </>
      )}
      {joinedBelow && (
        <span
          aria-hidden="true"
          className={cn(
            'absolute bottom-0 left-7.5 w-px bg-lineage-rail',
            child ? 'top-1/2' : 'h-1/2',
          )}
        />
      )}
      <LineageMarker kind={document.kind} order={document.amendment_order} className="relative" />
      <span className="flex min-w-0 flex-1 flex-col sm:flex-row sm:gap-3">
        {/* The indent comes out of the label width so filenames stay in one column. */}
        <span className={cn('truncate sm:shrink-0', child ? 'sm:w-41' : 'sm:w-48')}>{label}</span>
        <span
          className="min-w-0 truncate font-mono text-xs text-muted-foreground"
          title={document.filename}
        >
          {document.filename}
        </span>
      </span>
    </li>
  );
}
