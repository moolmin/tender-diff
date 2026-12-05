import { createRootRoute, Link, Outlet, useRouterState } from '@tanstack/react-router';
import { ChevronRight, Files } from 'lucide-react';
import { useTender } from '@/features/tenders/api';
import { appNavigation, AppSidebar } from '@/components/layout/AppSidebar';
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar';
import { cn } from '@/lib/utils';

const tenderTabs: Record<string, string> = {
  analysis: 'Analysis',
  changes: 'Changes',
  'current-state': 'Current state',
  documents: 'Documents',
  review: 'Review',
};

function TenderBreadcrumb({ tenderId, pathname }: { tenderId: string; pathname: string }) {
  const tender = useTender(tenderId);
  const title = tender.isSuccess ? tender.data.title : undefined;
  const tab = tenderTabs[pathname.split('/').at(-1) ?? ''] ?? 'Overview';
  return (
    <>
      <li className="hidden sm:block">
        <Link to="/tenders" activeOptions={{ exact: true }} className="hover:underline">
          Tenders
        </Link>
      </li>
      <li aria-hidden="true" className="hidden text-muted-foreground sm:block">
        <ChevronRight className="size-3.5" />
      </li>
      {title ? (
        <>
          <li className="hidden min-w-0 sm:block">
            <Link
              to="/tenders/$tenderId"
              params={{ tenderId }}
              title={title}
              className="block max-w-64 truncate hover:underline"
            >
              {title}
            </Link>
          </li>
          <li aria-hidden="true" className="hidden text-muted-foreground sm:block">
            <ChevronRight className="size-3.5" />
          </li>
        </>
      ) : null}
      <li aria-current="page" className="truncate font-medium">
        {tab}
      </li>
    </>
  );
}

function RootLayout() {
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const tenderId = useRouterState({
    select: (state) =>
      state.matches.find((match) => match.routeId === '/tenders/$tenderId')?.params.tenderId,
  });
  const isTenderList = pathname === '/tenders' || pathname === '/tenders/';
  const pageTitle = isTenderList
    ? 'Tenders'
    : appNavigation.find(({ to }) => to === pathname)?.label;

  return (
    <SidebarProvider>
      <AppSidebar />
      <SidebarInset className="min-h-svh min-w-0 bg-card">
        <header
          className={cn(
            'sticky top-0 z-(--z-sticky) flex h-12 shrink-0 items-center gap-2',
            'border-b border-border-subtle bg-card px-4 sm:px-6',
          )}
        >
          <SidebarTrigger aria-label="Toggle sidebar" />
          <nav aria-label="Breadcrumb" className="min-w-0 flex-1 overflow-hidden">
            <ol className="flex min-w-0 items-center gap-2 text-xs">
              {tenderId ? (
                <TenderBreadcrumb tenderId={tenderId} pathname={pathname} />
              ) : pageTitle ? (
                <li aria-current="page" className="truncate font-medium">
                  {pageTitle}
                </li>
              ) : null}
            </ol>
          </nav>
        </header>
        <div className="min-w-0 flex-1 px-4 py-6 sm:px-7">
          <Outlet />
        </div>
      </SidebarInset>
    </SidebarProvider>
  );
}

function NotFound() {
  return (
    <section className="mx-auto flex-col-center max-w-lg py-20 text-center">
      <Files aria-hidden="true" className="mb-4 size-8 text-muted-foreground" />
      <h1 className="text-lg font-semibold">Page not found</h1>
      <p className="mt-1 text-sm text-muted-foreground">This workspace page does not exist.</p>
    </section>
  );
}

export const Route = createRootRoute({ component: RootLayout, notFoundComponent: NotFound });
