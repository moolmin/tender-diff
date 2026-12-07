import { createFileRoute } from '@tanstack/react-router';
import { useEffect, useState } from 'react';
import { Files } from 'lucide-react';
import { Link } from '@tanstack/react-router';
import { Button, buttonVariants } from '@/components/ui/button';
import { PageContainer } from '@/components/layout/PageContainer';
import { PageHeader } from '@/components/layout/PageHeader';
import { Skeleton } from '@/components/ui/skeleton';
import { Note } from '@/components/workspace';
import { CreateTenderDialog } from '@/features/tenders/components/CreateTenderDialog';
import {
  parseStatuses,
  TenderList,
  tenderSorts,
  type TenderSort,
} from '@/features/tenders/components/TenderList';
import type { TenderStage } from '@/features/tenders/types';
import { useTenders } from '@/features/tenders/api';
import { ApiError } from '@/lib/api/client';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';
import { isDemoMode } from '@/components/demo/DemoRestricted';

// `status` is a comma-separated stage list, e.g. `open_issues,baseline_pending`.
type TendersSearch = { q?: string; sort?: TenderSort; status?: string };

// Search, filter, and sort live in the URL so returning from a tender restores the same view.
function validateSearch(search: Record<string, unknown>): TendersSearch {
  const { sort, status } = search;
  return {
    q: typeof search.q === 'string' && search.q ? search.q : undefined,
    sort:
      typeof sort === 'string' && sort !== 'newest' && Object.hasOwn(tenderSorts, sort)
        ? (sort as TenderSort)
        : undefined,
    status: typeof status === 'string' ? parseStatuses(status).join(',') || undefined : undefined,
  };
}

function TendersPage() {
  useDocumentTitle('Tenders');
  const [primaryDemoTender, setPrimaryDemoTender] = useState<
    { id: string; title: string } | undefined
  >();
  useEffect(() => {
    if (isDemoMode())
      void import('@/demo/replay').then(({ primaryDemoTender: tender }) => {
        if (tender) setPrimaryDemoTender({ id: tender.tender_id, title: tender.title });
      });
  }, []);
  const tenders = useTenders();
  const { q = '', sort = 'newest', status } = Route.useSearch();
  const statuses = parseStatuses(status);
  const navigate = Route.useNavigate();
  const setSearch = (next: TendersSearch) =>
    void navigate({
      search: (old) => validateSearch({ ...old, ...next }),
      replace: true,
    });
  const tenderRows = tenders.data?.pages.flat() ?? [];
  const hasMoreTenders = tenders.hasNextPage;
  return (
    <PageContainer>
      <PageHeader
        title="Tenders"
        description="Manage procurement opportunities, track amendments, and review evidence-backed changes."
        actions={<CreateTenderDialog />}
      />
      {isDemoMode() && (
        <section
          aria-labelledby="demo-intro-heading"
          className="mb-5 space-y-2 rounded-md border border-dashed bg-muted/30 p-4"
        >
          <h2 id="demo-intro-heading" className="font-semibold">
            Explore TenderDiff
          </h2>
          <p className="max-w-3xl text-sm text-muted-foreground">
            This interactive demo uses precomputed results from the TenderDiff pipeline. You can
            explore procurement documents, evidence, amendments, and change analysis without running
            live document processing.
          </p>
          {primaryDemoTender && (
            <Link
              to="/tenders/$tenderId"
              params={{ tenderId: primaryDemoTender.id }}
              className={buttonVariants({ variant: 'outline', size: 'sm' })}
            >
              Open {primaryDemoTender.title}
            </Link>
          )}
          <p className="text-xs text-muted-foreground">
            Public municipal RFPs with their addenda. Extraction was recorded from a live model;
            review decisions were scripted, not made by a human reviewer.
          </p>
        </section>
      )}
      {tenders.isPending ? (
        <div aria-label="Loading tenders">
          <Skeleton className="mb-4 h-8 w-full sm:w-80" />
          <div className="space-y-1">
            {[0, 1, 2, 3, 4].map((row) => (
              <Skeleton key={row} className="h-13 w-full" />
            ))}
          </div>
        </div>
      ) : tenders.isError ? (
        <section role="alert" className="py-12 text-center">
          <h2 className="font-medium">
            {tenders.error instanceof ApiError &&
            tenders.error.status === 404 &&
            tenders.error.code === 'http_error'
              ? 'Tender API is not enabled'
              : 'Tenders could not be loaded'}
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {tenders.error instanceof ApiError &&
            tenders.error.status === 404 &&
            tenders.error.code === 'http_error'
              ? 'Start the API with DOCUMENT_API_ENABLED=true.'
              : tenders.error.message}
          </p>
          <p className="mt-1 font-mono text-xs text-muted-foreground">
            {tenders.error instanceof ApiError ? tenders.error.code : 'request_error'}
          </p>
          <Button className="mt-4" variant="outline" onClick={() => void tenders.refetch()}>
            Retry
          </Button>
        </section>
      ) : tenderRows.length ? (
        <>
          <TenderList
            tenders={tenderRows}
            query={q}
            sort={sort}
            statuses={statuses}
            partial={!!hasMoreTenders}
            onQueryChange={(value) => setSearch({ q: value })}
            onSortChange={(value) => setSearch({ sort: value })}
            onStatusesChange={(value: TenderStage[]) => setSearch({ status: value.join(',') })}
          />
          {hasMoreTenders && <Note className="mt-3">More tenders may exist.</Note>}
          {hasMoreTenders && (
            <Button
              className="mt-3"
              variant="outline"
              size="sm"
              disabled={tenders.isFetchingNextPage}
              onClick={() => void tenders.fetchNextPage()}
            >
              {tenders.isFetchingNextPage ? 'Loading…' : 'Load more'}
            </Button>
          )}
        </>
      ) : (
        <section className="flex min-h-72 flex-col items-center justify-center rounded-lg border border-dashed px-6 py-12 text-center">
          <Files aria-hidden="true" className="mb-3 size-5 text-muted-foreground" />
          <h2 className="font-medium">No tenders yet</h2>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground">
            Create a tender to keep its documents, reviews, and changes together.
          </p>
          <div className="mt-4">
            <CreateTenderDialog />
          </div>
        </section>
      )}
    </PageContainer>
  );
}

export const Route = createFileRoute('/tenders/')({ validateSearch, component: TendersPage });
