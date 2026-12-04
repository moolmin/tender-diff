import { createFileRoute } from '@tanstack/react-router';
import { CurrentStateWorkspace } from '@/features/state/CurrentStateWorkspace';

function validateSearch(search: Record<string, unknown>) {
  return {
    revision: typeof search.revision === 'string' ? search.revision : undefined,
    item: typeof search.item === 'string' ? search.item : undefined,
  };
}

export const Route = createFileRoute('/tenders/$tenderId/current-state')({
  validateSearch,
  component: CurrentStateRoute,
});

function CurrentStateRoute() {
  const { tenderId } = Route.useParams();
  const { revision, item } = Route.useSearch();
  return <CurrentStateWorkspace tenderId={tenderId} revision={revision} itemId={item} />;
}
