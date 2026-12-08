import { Link, useNavigate, useRouterState } from '@tanstack/react-router';
import { ClipboardCheck, ExternalLink, Files, FlaskConical, Info, PanelLeft } from 'lucide-react';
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
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { isDemoMode } from '@/components/demo/DemoRestricted';
import { setDemoIntroDismissed } from '@/components/demo/demo-intro';
import { cn } from '@/lib/utils';

const appNavigation = [
  { label: 'Tenders', to: '/tenders', icon: Files },
  { label: 'Evaluations', to: '/evaluations', icon: ClipboardCheck },
] as const;

export function AppSidebar() {
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const { isMobile, open, setOpenMobile, toggleSidebar } = useSidebar();
  const demo = isDemoMode();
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
        {demo && (
          <SidebarGroup>
            <SidebarGroupLabel className="h-7 px-3 text-xs font-medium text-muted-foreground">
              Resources
            </SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                <SidebarMenuItem>
                  <SidebarMenuButton
                    asChild
                    tooltip="GitHub (opens in a new tab)"
                    className="px-3 text-muted-foreground hover:bg-surface-hover hover:text-sidebar-foreground"
                  >
                    <a href={REPOSITORY_URL} target="_blank" rel="noreferrer">
                      <GitHubMark />
                      <span className="flex-1">GitHub</span>
                      <ExternalLink aria-hidden="true" className="size-3.5! stroke-[1.75]" />
                      <span className="sr-only">(opens in a new tab)</span>
                    </a>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        )}
      </SidebarContent>
      {/* The mobile sheet has its own close button, so the collapse control is desktop-only. */}
      {(!isMobile || demo) && (
        <SidebarFooter className="gap-1 border-t border-sidebar-border p-2">
          {demo && <DemoEnvironmentControl />}
          {!isMobile && (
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
          )}
        </SidebarFooter>
      )}
    </Sidebar>
  );
}

const REPOSITORY_URL = 'https://github.com/moolmin/tender-diff';

// Environment indicator for the public demo. Selecting it reopens the Tenders introduction.
function DemoEnvironmentControl() {
  const navigate = useNavigate();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const { isMobile, setOpenMobile } = useSidebar();
  const showIntroduction = () => {
    setDemoIntroDismissed(false);
    if (isMobile) setOpenMobile(false);
    if (pathname !== '/tenders') void navigate({ to: '/tenders' });
  };
  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <Tooltip>
          <TooltipTrigger asChild>
            <SidebarMenuButton
              size="lg"
              onClick={showIntroduction}
              className={cn(
                'h-11 gap-2.5 px-1.5',
                'hover:bg-surface-hover hover:text-sidebar-foreground',
                'active:bg-surface-hover active:text-sidebar-foreground',
              )}
            >
              <span
                aria-hidden="true"
                className="flex size-8 shrink-0 items-center justify-center rounded-md bg-surface-hover text-foreground-secondary"
              >
                <FlaskConical className="size-4 stroke-[1.75]" />
              </span>
              <span className="grid min-w-0 flex-1 leading-tight">
                <span className="truncate text-sm font-medium">Public demo</span>
                <span className="truncate text-xs text-muted-foreground">
                  Experimental workspace
                </span>
              </span>
              <Info aria-hidden="true" className="size-3.5! stroke-[1.75] text-muted-foreground" />
              <span className="sr-only">, show introduction</span>
            </SidebarMenuButton>
          </TooltipTrigger>
          <TooltipContent side={isMobile ? 'top' : 'right'} className="max-w-xs text-pretty">
            This demo replays recorded results of the TenderDiff pipeline on public procurement
            documents. Processing, review, and other changes are unavailable.
          </TooltipContent>
        </Tooltip>
      </SidebarMenuItem>
    </SidebarMenu>
  );
}

// GitHub's mark from primer/octicons (mark-github-16, MIT); Lucide has no brand icons.
function GitHubMark() {
  return (
    <svg aria-hidden="true" viewBox="0 0 16 16" fill="currentColor" className="size-4 shrink-0">
      <path d="M6.766 11.328c-2.063-.25-3.516-1.734-3.516-3.656 0-.781.281-1.625.75-2.188-.203-.515-.172-1.609.063-2.062.625-.078 1.468.25 1.968.703.594-.187 1.219-.281 1.985-.281.765 0 1.39.094 1.953.265.484-.437 1.344-.765 1.969-.687.218.422.25 1.515.046 2.047.5.593.766 1.39.766 2.203 0 1.922-1.453 3.375-3.547 3.64.531.344.89 1.094.89 1.954v1.625c0 .468.391.734.86.547C13.781 14.359 16 11.53 16 8.03 16 3.61 12.406 0 7.984 0 3.563 0 0 3.61 0 8.031a7.88 7.88 0 0 0 5.172 7.422c.422.156.828-.125.828-.547v-1.25c-.219.094-.5.156-.75.156-1.031 0-1.64-.562-2.078-1.609-.172-.422-.36-.672-.719-.719-.187-.015-.25-.093-.25-.187 0-.188.313-.328.625-.328.453 0 .844.281 1.25.86.313.452.64.655 1.031.655s.641-.14 1-.5c.266-.265.47-.5.657-.656" />
    </svg>
  );
}
