import { createRootRoute, Outlet } from '@tanstack/react-router';
import { FileDiff, Files } from 'lucide-react';
import { AppSidebar } from '@/components/layout/AppSidebar';
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar';

function RootLayout() {
  return (
    <SidebarProvider>
      <AppSidebar />
      <SidebarInset className="min-h-svh min-w-0 bg-background">
        {/* There is no shell header; on mobile the closed navigation sheet still needs a trigger. */}
        <div className="flex h-12 items-center gap-1 px-2 md:hidden">
          <SidebarTrigger aria-label="Open navigation" />
          <FileDiff aria-hidden="true" className="size-4 text-primary" />
          <span className="text-sm font-semibold tracking-tight">TenderDiff</span>
        </div>
        <div className="min-w-0 flex-1 px-4 pt-4 pb-8 sm:px-8 md:pt-10">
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
