import { Link, useRouterState } from '@tanstack/react-router';
import { ClipboardCheck, Files, PanelLeft } from 'lucide-react';
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from '@/components/ui/sidebar';
import { cn } from '@/lib/utils';

const appNavigation = [
  { label: 'Tenders', to: '/tenders', icon: Files },
  { label: 'Evaluations', to: '/evaluations', icon: ClipboardCheck },
] as const;

export function AppSidebar() {
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const { isMobile, open, setOpenMobile, toggleSidebar } = useSidebar();
  const toggleLabel = open ? 'Collapse sidebar' : 'Expand sidebar';

  return (
    <Sidebar collapsible="icon" variant="sidebar">
      <SidebarHeader className="h-12 justify-center px-3 group-data-[collapsible=icon]:px-2">
        <Link
          to="/tenders"
          className={cn(
            'flex h-8 items-center gap-2 rounded-md px-2',
            'focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:outline-none',
          )}
        >
          <img
            src={`${import.meta.env.BASE_URL}brand/mark.svg`}
            alt="TenderDiff"
            className="hidden size-6 shrink-0 group-data-[collapsible=icon]:block"
          />
          <img
            src={`${import.meta.env.BASE_URL}brand/wordmark.svg`}
            alt="TenderDiff"
            className="h-5 w-32 shrink-0 group-data-[collapsible=icon]:hidden"
          />
        </Link>
      </SidebarHeader>
      <SidebarContent className="pt-2">
        <SidebarGroup>
          <SidebarGroupLabel className="h-7 px-3 text-xs font-medium text-muted-foreground">
            Workspace
          </SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {appNavigation.map(({ label, to, icon: Icon }) => (
                <SidebarMenuItem key={to}>
                  <SidebarMenuButton
                    asChild
                    isActive={
                      to === '/tenders'
                        ? pathname.startsWith('/tenders')
                        : pathname.startsWith('/evaluations')
                    }
                    tooltip={label}
                    className={cn(
                      'px-3 text-muted-foreground',
                      'hover:bg-surface-hover hover:text-sidebar-foreground',
                      'data-[active=true]:bg-sidebar-accent data-[active=true]:font-semibold data-[active=true]:text-sidebar-accent-foreground',
                    )}
                  >
                    <Link
                      to={to}
                      activeOptions={{ exact: true }}
                      aria-current={
                        (
                          to === '/tenders'
                            ? pathname.startsWith('/tenders')
                            : pathname.startsWith('/evaluations')
                        )
                          ? 'page'
                          : undefined
                      }
                      onClick={() => {
                        if (isMobile) setOpenMobile(false);
                      }}
                    >
                      <Icon aria-hidden="true" className="stroke-[1.75]" />
                      <span>{label}</span>
                    </Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
      {/* The mobile sheet has its own close button, so the collapse control is desktop-only. */}
      {!isMobile && (
        <SidebarFooter className="border-t border-sidebar-border p-2">
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton
                tooltip={toggleLabel}
                aria-label={toggleLabel}
                onClick={toggleSidebar}
                className="px-3 text-muted-foreground hover:bg-surface-hover hover:text-sidebar-foreground"
              >
                <PanelLeft aria-hidden="true" className="stroke-[1.75]" />
                <span>{toggleLabel}</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarFooter>
      )}
    </Sidebar>
  );
}
