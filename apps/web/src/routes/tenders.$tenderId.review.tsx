import { createFileRoute } from '@tanstack/react-router';
import { UnavailableTab } from '@/features/tenders/components/UnavailableTab';
export const Route = createFileRoute('/tenders/$tenderId/review')({
  component: () => (
    <UnavailableTab
      name="Review"
      description="Verification outcomes and review decisions will appear here."
    />
  ),
});
