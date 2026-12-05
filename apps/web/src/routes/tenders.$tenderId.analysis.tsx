import { createFileRoute } from '@tanstack/react-router';
import { ComparisonWorkspace } from '@/features/analysis/ComparisonWorkspace';
function validateSearch(search: Record<string, unknown>) {
  return {
    from: typeof search.from === 'string' ? search.from : undefined,
    to: typeof search.to === 'string' ? search.to : undefined,
    inspect: typeof search.inspect === 'string' ? search.inspect : undefined,
    proposals: typeof search.proposals === 'string' ? search.proposals : undefined,
  };
}
export const Route = createFileRoute('/tenders/$tenderId/analysis')({
  validateSearch,
  component: AnalysisRoute,
});
function AnalysisRoute() {
  const { tenderId } = Route.useParams();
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
