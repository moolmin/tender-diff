import { createFileRoute } from '@tanstack/react-router';
import { ClipboardCheck } from 'lucide-react';
import { cn } from '@/lib/utils';

function EvaluationsPage() {
  return (
    <div className="mx-auto w-full max-w-5xl">
      <div className="mb-7">
        <h1 className="text-xl font-semibold tracking-tight">Evaluations</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Internal datasets and reproducible runs for measuring extraction and reconciliation.
        </p>
      </div>
      <section
        className={cn(
          'flex min-h-56 flex-col items-center justify-center',
          'rounded-lg border border-dashed bg-card px-6 py-10 text-center',
        )}
      >
        <span className="mb-4 flex size-10 items-center justify-center rounded-lg bg-secondary text-secondary-foreground">
          <ClipboardCheck aria-hidden="true" className="size-5" />
        </span>
        <h2 className="text-base font-medium">Evaluation workspace</h2>
        <p className="mt-1 max-w-sm text-sm text-muted-foreground">
          Evaluation datasets and runs are not implemented yet.
        </p>
      </section>
    </div>
  );
}

export const Route = createFileRoute('/evaluations')({ component: EvaluationsPage });
