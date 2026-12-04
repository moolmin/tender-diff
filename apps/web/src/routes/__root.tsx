import { createRootRoute, Link, Outlet, useRouterState } from '@tanstack/react-router';
import { ChevronRight, Files } from 'lucide-react';
import { appNavigation, AppSidebar } from '@/components/layout/AppSidebar';
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar';
import { cn } from '@/lib/utils';

function RootLayout() {
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const title = pathname.startsWith('/tenders')
    ? 'Tenders'
    : appNavigation.find(({ to }) => to === pathname)?.label;

  return (
    <SidebarProvider>
      <AppSidebar />
      <SidebarInset className="min-h-[calc(100svh-1rem)] min-w-0 bg-card md:overflow-hidden">
        <header
          className={cn(
            'sticky top-0 z-(--z-sticky) flex h-12 shrink-0 items-center gap-2',
            'border-b border-border/70 bg-card px-4 sm:px-6',
          )}
        >
          <SidebarTrigger />
          <nav aria-label="Breadcrumb">
            <ol className="flex items-center gap-2 text-xs">
              <li className="text-muted-foreground">Workspace</li>
              {title ? (
                <>
                  <li aria-hidden="true" className="text-muted-foreground">
                    <ChevronRight className="size-3.5" />
                  </li>
                  {pathname.startsWith('/tenders/') ? (
                    <li>
                      <Link
                        to="/tenders"
                        activeOptions={{ exact: true }}
                        className="hover:underline"
                      >
                        Tenders
                      </Link>
                    </li>
                  ) : (
                    <li aria-current="page" className="font-medium">
                      {title}
                    </li>
                  )}
                </>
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
