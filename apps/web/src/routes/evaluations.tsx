import { createFileRoute, Outlet, redirect } from '@tanstack/react-router';
import { PageContainer } from '@/components/layout/PageContainer';

function EvaluationsLayout() {
  return (
    <PageContainer>
      <Outlet />
    </PageContainer>
  );
}
export const Route = createFileRoute('/evaluations')({
  beforeLoad: ({ location }) => {
    if (location.pathname === '/evaluations')
      throw redirect({
        to: '/evaluations/$mode',
        params: { mode: 'extraction' },
        search: { run: undefined },
      });
  },
  component: EvaluationsLayout,
});
