import { createFileRoute } from '@tanstack/react-router';
import { UnavailableTab } from '@/features/tenders/components/UnavailableTab';
export const Route = createFileRoute('/tenders/$tenderId/documents')({
  component: () => (
    <UnavailableTab
      name="Documents"
      description="Source documents and processing history will appear here."
    />
  ),
});
