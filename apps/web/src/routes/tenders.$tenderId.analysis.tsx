import { createFileRoute } from '@tanstack/react-router';
import { UnavailableTab } from '@/features/tenders/components/UnavailableTab';
export const Route = createFileRoute('/tenders/$tenderId/analysis')({
  component: () => (
    <UnavailableTab
      name="Analysis"
      description="Evidence-backed findings and derived actions will appear here."
    />
  ),
});
