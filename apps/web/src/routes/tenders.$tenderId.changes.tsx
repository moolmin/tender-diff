import { createFileRoute } from '@tanstack/react-router';
import { optionalString } from '@/lib/search-params';
import { ComparisonWorkspace } from '@/features/analysis/ComparisonWorkspace';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';
function validateSearch(search: Record<string, unknown>) {
  return {
    from: optionalString(search.from),
    to: optionalString(search.to),
    inspect: optionalString(search.inspect),
  };
}
export const Route = createFileRoute('/tenders/$tenderId/changes')({
  validateSearch,
  component: ChangesRoute,
});
function ChangesRoute() {
  const { tenderId } = Route.useParams();
  useDocumentTitle('Changes', tenderId);
  const { from, to, inspect } = Route.useSearch();
  return (
    <ComparisonWorkspace tenderId={tenderId} from={from} to={to} inspect={inspect} view="changes" />
  );
}
