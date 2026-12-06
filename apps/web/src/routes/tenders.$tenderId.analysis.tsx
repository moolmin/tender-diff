import { createFileRoute } from '@tanstack/react-router';
import { optionalString } from '@/lib/search-params';
import { ComparisonWorkspace } from '@/features/analysis/ComparisonWorkspace';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';
function validateSearch(search: Record<string, unknown>) {
  return {
    from: optionalString(search.from),
    to: optionalString(search.to),
    inspect: optionalString(search.inspect),
    proposals: optionalString(search.proposals),
  };
}
export const Route = createFileRoute('/tenders/$tenderId/analysis')({
  validateSearch,
  component: AnalysisRoute,
});
function AnalysisRoute() {
  const { tenderId } = Route.useParams();
  useDocumentTitle('Analysis', tenderId);
  const { from, to, inspect, proposals } = Route.useSearch();
  return (
    <ComparisonWorkspace
      tenderId={tenderId}
      from={from}
      to={to}
      inspect={inspect}
      proposals={proposals}
      view="analysis"
    />
  );
}
