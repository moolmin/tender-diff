import { createFileRoute } from '@tanstack/react-router';
import { optionalUuid } from '@/lib/search-params';
import { VerificationWorkspace } from '@/features/verification/VerificationWorkspace';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';

function validateSearch(search: Record<string, unknown>) {
  return {
    document: optionalUuid(search.document),
    run: optionalUuid(search.run),
    parse: optionalUuid(search.parse),
    execution: optionalUuid(search.execution),
    location:
      typeof search.location === 'number' &&
      Number.isInteger(search.location) &&
      search.location >= 0
        ? search.location
        : typeof search.location === 'string' && /^\d+$/.test(search.location)
          ? Number(search.location)
          : undefined,
    inspect:
      search.inspect === true || search.inspect === 'true' || search.inspect === '1'
        ? true
        : undefined,
    currentState: ['current', 'unordered', 'none'].includes(String(search.currentState))
      ? (search.currentState as 'current' | 'unordered' | 'none')
      : undefined,
    sourceMatch: ['unique', 'ambiguous', 'not_matched', 'unassessed'].includes(
      String(search.sourceMatch),
    )
      ? (search.sourceMatch as 'unique' | 'ambiguous' | 'not_matched' | 'unassessed')
      : undefined,
  };
}

export const Route = createFileRoute('/tenders/$tenderId/review')({
  validateSearch,
  component: ReviewRoute,
});

function ReviewRoute() {
  const { tenderId } = Route.useParams();
  useDocumentTitle('Review', tenderId);
  return <VerificationWorkspace tenderId={tenderId} search={Route.useSearch()} />;
}
