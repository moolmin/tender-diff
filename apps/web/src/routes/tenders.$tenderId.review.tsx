import { createFileRoute } from '@tanstack/react-router';
import { VerificationWorkspace } from '@/features/verification/VerificationWorkspace';

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function validateSearch(search: Record<string, unknown>) {
  return {
    document:
      typeof search.document === 'string' && uuid.test(search.document)
        ? search.document
        : undefined,
    run: typeof search.run === 'string' && uuid.test(search.run) ? search.run : undefined,
    parse: typeof search.parse === 'string' && uuid.test(search.parse) ? search.parse : undefined,
    execution:
      typeof search.execution === 'string' && uuid.test(search.execution)
        ? search.execution
        : undefined,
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
  };
}

export const Route = createFileRoute('/tenders/$tenderId/review')({
  validateSearch,
  component: ReviewRoute,
});

function ReviewRoute() {
  const { tenderId } = Route.useParams();
  return <VerificationWorkspace tenderId={tenderId} search={Route.useSearch()} />;
}
