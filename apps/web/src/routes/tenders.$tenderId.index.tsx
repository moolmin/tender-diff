import { createFileRoute } from '@tanstack/react-router';
import { TenderOverview } from '@/features/tenders/TenderOverview';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';

function Overview() {
  const { tenderId } = Route.useParams();
  useDocumentTitle('Overview', tenderId);
  return <TenderOverview tenderId={tenderId} />;
}

export const Route = createFileRoute('/tenders/$tenderId/')({ component: Overview });
