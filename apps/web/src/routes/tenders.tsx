import { createFileRoute } from '@tanstack/react-router';
import { Files } from 'lucide-react';
import { PageContainer } from '@/components/layout/PageContainer';
import { PageHeader } from '@/components/layout/PageHeader';
import { TenderPreviewTable } from '@/features/tenders/components/TenderPreviewTable';
import { cn } from '@/lib/utils';

function TendersPage() {
  return (
    <PageContainer>
      <PageHeader title="Tenders" />
      {import.meta.env.DEV ? (
        <TenderPreviewTable />
      ) : (
        <section
          className={cn(
            'flex-col-center min-h-72',
            'rounded-lg border border-dashed bg-card px-6 py-12 text-center',
          )}
        >
          <span className="mb-4 flex-center size-10 rounded-lg bg-accent text-accent-foreground">
            <Files aria-hidden="true" className="size-5" />
          </span>
          <h2 className="text-base font-medium">No tenders yet</h2>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground">
            Tender intake is not available yet. Once implemented, tenders will appear here with
            their source documents and amendment history.
          </p>
          <p className="mt-4 text-xs font-medium text-muted-foreground">
            Tender management · Not implemented
          </p>
        </section>
      )}
    </PageContainer>
  );
}

export const Route = createFileRoute('/tenders')({ component: TendersPage });
