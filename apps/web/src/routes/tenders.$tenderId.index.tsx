import { createFileRoute } from '@tanstack/react-router';
import { TenderOverview } from '@/features/tenders/TenderOverview';

function Overview() {
  const { tenderId } = Route.useParams();
  return <TenderOverview tenderId={tenderId} />;
}

export const Route = createFileRoute('/tenders/$tenderId/')({ component: Overview });
