import { createFileRoute } from '@tanstack/react-router';
import { optionalUuid } from '@/lib/search-params';
import { DocumentsWorkspace } from '@/features/documents/DocumentsWorkspace';

function validateSearch(search: Record<string, unknown>) {
  return {
    document: optionalUuid(search.document),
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
