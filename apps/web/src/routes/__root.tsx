import { createRootRoute, Outlet, useRouterState } from '@tanstack/react-router';
import { Files } from 'lucide-react';
import { AppSidebar } from '@/components/layout/app-sidebar';
import { Separator } from '@/components/ui/separator';
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar';
import { TooltipProvider } from '@/components/ui/tooltip';

const pageTitles: Record<string, string> = {
  '/tenders': 'Tenders',
  '/evaluations': 'Evaluations',
};

function RootLayout() {
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const title = pageTitles[pathname];

  return (
    <TooltipProvider>
      <SidebarProvider defaultOpen>
        <AppSidebar />
        <SidebarInset className="min-w-0">
          <header className="sticky top-0 z-10 flex h-14 shrink-0 items-center gap-3 border-b bg-background/95 px-4 backdrop-blur supports-[backdrop-filter]:bg-background/80 sm:px-6">
            <SidebarTrigger />
            <Separator orientation="vertical" className="h-5" />
            <nav aria-label="Breadcrumb">
              <ol className="flex items-center gap-2 text-sm">
                <li className="text-muted-foreground">Workspace</li>
                {title ? (
                  <>
                    <li aria-hidden="true" className="text-muted-foreground">
                      /
                    </li>
                    <li aria-current="page" className="font-medium">
                      {title}
                    </li>
                  </>
                ) : null}
              </ol>
            </nav>
          </header>
          <main className="min-w-0 flex-1 px-4 py-7 sm:px-6 sm:py-8">
            <Outlet />
          </main>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  );
}

function NotFound() {
  return (
    <section className="mx-auto flex max-w-lg flex-col items-center py-20 text-center">
      <Files aria-hidden="true" className="mb-4 size-8 text-muted-foreground" />
      <h1 className="text-lg font-semibold">Page not found</h1>
      <p className="mt-1 text-sm text-muted-foreground">This workspace page does not exist.</p>
    </section>
  );
}

export const Route = createRootRoute({ component: RootLayout, notFoundComponent: NotFound });
