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
        description="Evaluate TenderDiff's evidence-first approach against an LLM-only baseline."
      />
      <section
        className={cn(
          'flex-col-center min-h-56',
          'rounded-lg border border-dashed px-6 py-10 text-center',
        )}
      >
        <ClipboardCheck aria-hidden="true" className="mb-3 size-5 text-muted-foreground" />
        <h2 className="font-medium">Evaluation workspace</h2>
        <p className="mt-1 max-w-sm text-sm text-muted-foreground">
          Evaluation datasets and runs are not implemented yet.
        </p>
      </section>
    </PageContainer>
  );
}

export const Route = createFileRoute('/evaluations')({ component: EvaluationsPage });
