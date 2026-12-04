import { createFileRoute } from '@tanstack/react-router';
import { UnavailableTab } from '@/features/tenders/components/UnavailableTab';
export const Route = createFileRoute('/tenders/$tenderId/current-state')({
  component: () => (
    <UnavailableTab
      name="Current state"
      description="The authoritative tender state will appear here."
    />
  ),
});
