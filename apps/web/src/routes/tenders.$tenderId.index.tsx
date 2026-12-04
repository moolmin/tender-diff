import { createFileRoute } from '@tanstack/react-router';
import { useTender } from '@/features/tenders/api';

function Overview() {
  const { tenderId } = Route.useParams();
  const { data: tender } = useTender(tenderId);
  return (
    <section className="mt-6">
      <h2 className="text-base font-semibold">Tender identity</h2>
      <dl className="mt-4 grid gap-4 sm:grid-cols-2">
        <div>
          <dt className="text-xs text-muted-foreground">Title</dt>
          <dd className="mt-1 text-sm">{tender?.title}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Buyer</dt>
          <dd className="mt-1 text-sm">{tender?.buyer || 'Not recorded'}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Created</dt>
          <dd className="mt-1 text-sm">
            <time dateTime={tender?.created_at}>
              {tender?.created_at && new Date(tender.created_at).toLocaleString()}
            </time>
          </dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">ID</dt>
          <dd className="mt-1 font-mono text-xs break-all">{tender?.id}</dd>
        </div>
      </dl>
    </section>
  );
}

export const Route = createFileRoute('/tenders/$tenderId/')({ component: Overview });
