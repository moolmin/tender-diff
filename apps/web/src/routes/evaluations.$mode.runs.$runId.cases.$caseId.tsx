import { createFileRoute, notFound } from '@tanstack/react-router';
import { EvaluationCasePage } from '@/features/evaluations/components/CaseDetail';
import type { Mode } from '@/features/evaluations/types';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';

export const Route = createFileRoute('/evaluations/$mode/runs/$runId/cases/$caseId')({
  beforeLoad: ({ params }) => {
    if (params.mode !== 'extraction' && params.mode !== 'end-to-end') throw notFound();
  },
  component: CaseRoute,
});
function CaseRoute() {
  const { mode, runId, caseId } = Route.useParams();
  useDocumentTitle(
    `Case details · ${mode === 'extraction' ? 'Extraction Strategy' : 'End-to-End Comparison'}`,
  );
  return (
    <EvaluationCasePage
      mode={(mode === 'extraction' ? 'extraction' : 'end_to_end') as Mode}
      runId={runId}
      caseId={caseId}
    />
  );
}
