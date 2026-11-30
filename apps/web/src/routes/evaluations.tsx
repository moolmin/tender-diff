import { createFileRoute } from '@tanstack/react-router';
import { ClipboardCheck } from 'lucide-react';
import { PageContainer } from '@/components/layout/PageContainer';
import { PageHeader } from '@/components/layout/PageHeader';
import { cn } from '@/lib/utils';

function EvaluationsPage() {
  return (
    <PageContainer>
      <PageHeader
        title="Evaluations"
        description="Datasets and runs for extraction and reconciliation."
      />
      <section
        className={cn(
          'flex-col-center min-h-56',
          'rounded-lg border border-dashed bg-card px-6 py-10 text-center',
        )}
      >
        <span className="mb-4 flex-center size-10 rounded-lg bg-secondary text-secondary-foreground">
          <ClipboardCheck aria-hidden="true" className="size-5" />
        </span>
        <h2 className="text-base font-medium">Evaluation workspace</h2>
        <p className="mt-1 max-w-sm text-sm text-muted-foreground">
          Evaluation datasets and runs are not implemented yet.
        </p>
      </section>
    </PageContainer>
  );
}

export const Route = createFileRoute('/evaluations')({ component: EvaluationsPage });
