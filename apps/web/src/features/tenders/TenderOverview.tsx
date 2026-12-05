import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { documentKeys, listDocuments } from '@/features/documents/api';
import type { DocumentResponse } from '@/features/documents/types';
import { getHistory } from '@/features/state/api';
import { getCoverage, getIssues, getState, reviewKeys } from '@/features/review/api';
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

  return (
    <div className="min-w-0 space-y-6 py-6">
      <section className="min-w-0" aria-labelledby="overview-identity">
        <h2 id="overview-identity" className="font-semibold">
          Identity
        </h2>
        <dl className="mt-3 grid gap-3 sm:grid-cols-2">
          <div>
            <dt className="text-xs text-muted-foreground">Title</dt>
            <dd className="break-words">{tender.data.title}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Buyer</dt>
            <dd>{tender.data.buyer || 'Not recorded'}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Created</dt>
            <dd>
              <time dateTime={tender.data.created_at}>{tender.data.created_at}</time>
            </dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">ID</dt>
            <dd className="font-mono text-xs break-all">{tender.data.id}</dd>
          </div>
        </dl>
      </section>

      <section className="space-y-2" aria-labelledby="overview-state">
        <h2 id="overview-state" className="font-semibold">
          Authoritative state
        </h2>
        {state.isPending ? (
          <Skeleton className="h-16 w-full" />
        ) : state.isError ? (
          baselineMissing ? (
            <p>No baseline established yet.</p>
          ) : (
            <div role="alert" className="space-y-2">
              <p>Authoritative state could not be loaded. {state.error.message}</p>
              <Button variant="outline" onClick={() => void state.refetch()}>
                Retry state
              </Button>
            </div>
          )
        ) : (
          <div className="space-y-1">
            <p>
              Current revision v{state.data.version} · as-of order {state.data.as_of_order} · state
              ID <span className="font-mono text-xs break-all">{state.data.id}</span>
            </p>
            <p>
              {state.data.requirements.length}{' '}
              {state.data.requirements.length === 1 ? 'requirement' : 'requirements'} ·{' '}
              {state.data.accepted_facts.length}{' '}
              {state.data.accepted_facts.length === 1 ? 'accepted fact' : 'accepted facts'}
            </p>
            <p className="text-sm text-muted-foreground">Coverage and completeness are unknown.</p>
            <Link
              className="inline-flex min-h-11 items-center rounded-sm underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              to="/tenders/$tenderId/current-state"
              params={{ tenderId }}
              search={{ revision: undefined, item: undefined }}
            >
              Open current state
            </Link>
          </div>
        )}
        {history.isPending ? (
          <p role="status">Loading revision history…</p>
        ) : history.isError ? (
          <div role="alert">
            <p>Revision history could not be loaded. {history.error.message}</p>
            <Button variant="outline" onClick={() => void history.refetch()}>
              Retry history
            </Button>
          </div>
        ) : (
          <p>
            {history.data.length} {history.data.length === 1 ? 'revision' : 'revisions'}
          </p>
        )}
      </section>

      <section className="space-y-2" aria-labelledby="overview-documents">
        <h2 id="overview-documents" className="font-semibold">
          Documents
        </h2>
        {documents.isPending ? (
          <Skeleton className="h-20 w-full" />
        ) : documents.isError ? (
          <div role="alert">
            <p>Documents could not be loaded. {documents.error.message}</p>
            <Button variant="outline" onClick={() => void documents.refetch()}>
              Retry documents
            </Button>
          </div>
        ) : (
          <>
            <p>
              {originals.length} {originals.length === 1 ? 'original' : 'originals'} in the loaded
              list · {amendments.length} {amendments.length === 1 ? 'amendment' : 'amendments'} in
              the loaded list
            </p>
            {documents.hasNextPage && (
              <p className="text-sm text-muted-foreground">More documents may exist.</p>
            )}
            {rows.length === 0 && !documents.hasNextPage ? (
              <p>No documents registered.</p>
            ) : (
              <ul className="space-y-1">
                {rows.slice(0, 5).map((item) => (
                  <DocumentRow key={item.id} document={item} />
                ))}
              </ul>
            )}
            <Link
              className="inline-flex min-h-11 items-center rounded-sm underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              to="/tenders/$tenderId/documents"
              params={{ tenderId }}
              search={{ document: undefined }}
            >
              View all in Documents
            </Link>
          </>
        )}
      </section>

      <section className="space-y-2" aria-labelledby="overview-review">
        <h2 id="overview-review" className="font-semibold">
          Open review items
        </h2>
        {issues.isPending ? (
          <Skeleton className="h-8 w-40" />
        ) : issues.isError ? (
          <p role="alert">Unresolved issues could not be loaded. {issues.error.message}</p>
        ) : (
          <p>
            {issues.data.length} unresolved {issues.data.length === 1 ? 'issue' : 'issues'}
          </p>
        )}
        <Link
          className="inline-flex min-h-11 items-center rounded-sm underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          to="/tenders/$tenderId/review"
          params={{ tenderId }}
          search={{
            document: undefined,
            run: undefined,
            parse: undefined,
            execution: undefined,
            location: undefined,
            inspect: undefined,
          }}
        >
          Open Review
        </Link>
        {coverage.isPending ? (
          <Skeleton className="h-6 w-64" />
        ) : coverage.isError ? (
          <div role="alert">
            <p>Document coverage could not be loaded. {coverage.error.message}</p>
            <Button variant="outline" onClick={() => void coverage.refetch()}>
              Retry coverage
            </Button>
          </div>
        ) : coverageSummary?.length ? (
          <ul>
            {coverageSummary.map(({ status, reason, count }) => (
              <li key={`${status}:${reason}`}>
                Coverage {status} for {count} {count === 1 ? 'document' : 'documents'} · {reason}
              </li>
            ))}
          </ul>
        ) : (
          <p>No document coverage records were returned.</p>
        )}
      </section>

      <section className="space-y-2 border-t pt-4" aria-labelledby="overview-next-step">
        <h2 id="overview-next-step" className="font-semibold">
          Suggested next step
        </h2>
        <ul className="space-y-1">
          {noDocuments && (
            <li>
              <Link
                className="inline-flex min-h-11 items-center underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                to="/tenders/$tenderId/documents"
                params={{ tenderId }}
                search={{ document: undefined }}
              >
                Register the original document
              </Link>
            </li>
          )}
          {baselineMissing && originals.length > 0 && (
            <li>
              <Link
                className="inline-flex min-h-11 items-center underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                to="/tenders/$tenderId/review"
                params={{ tenderId }}
                search={{
                  document: undefined,
                  run: undefined,
                  parse: undefined,
                  execution: undefined,
                  location: undefined,
                  inspect: undefined,
                }}
              >
                Review the original document and establish the baseline
              </Link>
            </li>
          )}
          {state.isSuccess && amendments.length > 0 && (
            <li>
              <Link
                className="inline-flex min-h-11 items-center underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                to="/tenders/$tenderId/review"
                params={{ tenderId }}
                search={{
                  document: undefined,
                  run: undefined,
                  parse: undefined,
                  execution: undefined,
                  location: undefined,
                  inspect: undefined,
                }}
              >
                Reconcile amendments in Review
              </Link>
            </li>
          )}
          {compareAvailable && (
            <li>
              <Link
                className="inline-flex min-h-11 items-center underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                to="/tenders/$tenderId/changes"
                params={{ tenderId }}
                search={{ from: undefined, to: undefined, inspect: undefined }}
              >
                Compare revisions
              </Link>
            </li>
          )}
        </ul>
      </section>
    </div>
  );
}

function DocumentRow({ document }: { document: DocumentResponse }) {
  return (
    <li className="min-w-0 text-sm break-words">
      {document.filename} · {document.kind}
      {document.amendment_order === null ? '' : ` · order ${document.amendment_order}`}
    </li>
  );
}
