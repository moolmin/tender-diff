import { createFileRoute } from '@tanstack/react-router';
import { optionalString } from '@/lib/search-params';
import { CurrentStateWorkspace } from '@/features/state/CurrentStateWorkspace';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';

function validateSearch(search: Record<string, unknown>) {
  return {
    revision: optionalString(search.revision),
    item: optionalString(search.item),
  };
}

export const Route = createFileRoute('/tenders/$tenderId/current-state')({
  validateSearch,
  component: CurrentStateRoute,
});

function CurrentStateRoute() {
  const { tenderId } = Route.useParams();
  useDocumentTitle('Current state', tenderId);
  const { revision, item } = Route.useSearch();
  return <CurrentStateWorkspace tenderId={tenderId} revision={revision} itemId={item} />;
}
