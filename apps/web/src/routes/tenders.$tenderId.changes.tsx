import { createFileRoute } from '@tanstack/react-router';
import { UnavailableTab } from '@/features/tenders/components/UnavailableTab';
export const Route = createFileRoute('/tenders/$tenderId/changes')({
  component: () => (
    <UnavailableTab
      name="Changes"
      description="Applied changes and unresolved proposals will appear here."
    />
  ),
});
