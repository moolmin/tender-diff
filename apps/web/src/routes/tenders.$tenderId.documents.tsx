import { createFileRoute } from '@tanstack/react-router';
import { DocumentsWorkspace } from '@/features/documents/DocumentsWorkspace';

const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function validateSearch(search: Record<string, unknown>) {
  return {
    document:
      typeof search.document === 'string' && uuidPattern.test(search.document)
        ? search.document
        : undefined,
  };
}

export const Route = createFileRoute('/tenders/$tenderId/documents')({
  validateSearch,
  component: DocumentsRoute,
});

function DocumentsRoute() {
  const { tenderId } = Route.useParams();
  const { document } = Route.useSearch();
  return <DocumentsWorkspace tenderId={tenderId} documentId={document} />;
}
