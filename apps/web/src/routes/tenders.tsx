import { createFileRoute } from '@tanstack/react-router';
import { Files } from 'lucide-react';

function TendersPage() {
  return (
    <div className="mx-auto w-full max-w-5xl">
      <div className="mb-7">
        <h1 className="text-xl font-semibold tracking-tight">Tenders</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Review current tender information and changes across amendments.
        </p>
      </div>
      <section className="flex min-h-72 flex-col items-center justify-center rounded-lg border border-dashed bg-card px-6 py-12 text-center">
        <span className="mb-4 flex size-10 items-center justify-center rounded-lg bg-accent text-accent-foreground">
          <Files aria-hidden="true" className="size-5" />
        </span>
        <h2 className="text-base font-medium">No tenders yet</h2>
        <p className="mt-1 max-w-sm text-sm text-muted-foreground">
          Tender intake is not available yet. Once implemented, tenders will appear here with their
          source documents and amendment history.
        </p>
        <p className="mt-4 text-xs font-medium text-muted-foreground">
          Tender management · Not implemented
        </p>
      </section>
    </div>
  );
}

export const Route = createFileRoute('/tenders')({ component: TendersPage });
