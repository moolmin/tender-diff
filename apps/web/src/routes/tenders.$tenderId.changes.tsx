import { createFileRoute } from '@tanstack/react-router';
import { ComparisonWorkspace } from '@/features/analysis/ComparisonWorkspace';
function validateSearch(search: Record<string, unknown>) {
  return {
    from: typeof search.from === 'string' ? search.from : undefined,
    to: typeof search.to === 'string' ? search.to : undefined,
    inspect: typeof search.inspect === 'string' ? search.inspect : undefined,
  };
}
export const Route = createFileRoute('/tenders/$tenderId/changes')({
  validateSearch,
  component: ChangesRoute,
});
function ChangesRoute() {
  const { tenderId } = Route.useParams();
  const { from, to, inspect } = Route.useSearch();
  return (
    <ComparisonWorkspace tenderId={tenderId} from={from} to={to} inspect={inspect} view="changes" />
  );
}
