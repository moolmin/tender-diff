import { createFileRoute, notFound, Outlet, useRouterState } from '@tanstack/react-router';
import { EvaluationsModePage } from '@/features/evaluations/EvaluationsWorkspace';
import type { Mode } from '@/features/evaluations/types';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';

export const Route = createFileRoute('/evaluations/$mode')({
  validateSearch: (search: Record<string, unknown>) => ({
    run: typeof search.run === 'string' ? search.run : undefined,
  }),
  beforeLoad: ({ params }) => {
    if (params.mode !== 'extraction' && params.mode !== 'end-to-end') throw notFound();
  },
  component: ModeRoute,
});
function ModeRoute() {
  const { mode } = Route.useParams();
  const isCaseRoute = useRouterState({
    select: (state) => state.location.pathname.includes('/runs/'),
  });
  if (isCaseRoute) return <Outlet />;
  return <ModePage mode={mode} />;
}
function ModePage({ mode }: { mode: string }) {
  useDocumentTitle(mode === 'extraction' ? 'Extraction Strategy' : 'End-to-End Comparison');
  return (
    <EvaluationsModePage mode={mode === 'extraction' ? 'extraction' : ('end_to_end' as Mode)} />
  );
}
