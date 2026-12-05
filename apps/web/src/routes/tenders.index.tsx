import { createFileRoute } from '@tanstack/react-router';
import { Files } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { PageContainer } from '@/components/layout/PageContainer';
import { PageHeader } from '@/components/layout/PageHeader';
import { Skeleton } from '@/components/ui/skeleton';
import { CreateTenderDialog } from '@/features/tenders/components/CreateTenderDialog';
import { TenderTable } from '@/features/tenders/components/TenderTable';
import { useTenders } from '@/features/tenders/api';
import { ApiError } from '@/lib/api/client';

function TendersPage() {
  const tenders = useTenders();
  const tenderRows = tenders.data?.pages.flat() ?? [];
  const hasMoreTenders = tenders.hasNextPage;
  return (
    <PageContainer>
      <div className="flex items-start justify-between gap-4">
        <PageHeader title="Tenders" />
        <CreateTenderDialog />
      </div>
      <p className="mb-4 text-sm text-muted-foreground">
        Each tender workspace keeps its documents, reviews, and changes together.
      </p>
      {tenders.isPending ? (
        <div aria-label="Loading tenders" className="space-y-2">
          {[0, 1, 2, 3].map((row) => (
            <Skeleton key={row} className="h-16 w-full" />
          ))}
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
          {hasMoreTenders && (
            <p className="mb-3 text-xs text-muted-foreground">More tenders may exist.</p>
          )}
          <TenderTable tenders={tenderRows} />
          <p className="mt-2 text-xs text-muted-foreground">
            {tenderRows.length} {tenderRows.length === 1 ? 'tender' : 'tenders'} loaded
          </p>
          {hasMoreTenders && (
            <Button
              className="mt-4"
              variant="outline"
              disabled={tenders.isFetchingNextPage}
              onClick={() => void tenders.fetchNextPage()}
            >
              {tenders.isFetchingNextPage ? 'Loading…' : 'Load more'}
            </Button>
          )}
        </>
      ) : (
        <section className="flex min-h-72 flex-col items-center justify-center rounded-lg border border-dashed bg-card px-6 py-12 text-center">
          <span className="mb-4 flex-center size-10 rounded-lg bg-accent text-accent-foreground">
            <Files aria-hidden="true" className="size-5" />
          </span>
          <h2 className="text-base font-medium">No tenders yet</h2>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground">
            Create a tender to keep its documents, reviews, and changes together.
          </p>
          <div className="mt-4">
            <CreateTenderDialog />
          </div>
        </section>
      )}
      {!tenders.isPending && !tenders.isError && tenderRows.length === 0 && (
        <p className="mt-2 text-center text-xs text-muted-foreground">0 tenders loaded</p>
      )}
    </PageContainer>
  );
}

export const Route = createFileRoute('/tenders/')({ component: TendersPage });
