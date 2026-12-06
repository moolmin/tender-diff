import { createFileRoute, Link, Outlet, useRouterState } from '@tanstack/react-router';
import { useEffect, useRef } from 'react';
import { ArrowLeft, Building2 } from 'lucide-react';
import { PageContainer } from '@/components/layout/PageContainer';
import { Skeleton } from '@/components/ui/skeleton';
import { Button } from '@/components/ui/button';
import { useTender } from '@/features/tenders/api';
import { ApiError } from '@/lib/api/client';
import { CopyButton, Identifier, TintedIcon } from '@/components/workspace';
import { formatDate } from '@/lib/format';
import { cn } from '@/lib/utils';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';

const tabs = [
  { label: 'Overview', route: '/tenders/$tenderId/' },
  { label: 'Documents', route: '/tenders/$tenderId/documents' },
  { label: 'Review', route: '/tenders/$tenderId/review' },
  { label: 'Current state', route: '/tenders/$tenderId/current-state' },
  { label: 'Changes', route: '/tenders/$tenderId/changes' },
  { label: 'Analysis', route: '/tenders/$tenderId/analysis' },
];

const tabLabels: Record<string, string> = {
  analysis: 'Analysis',
  changes: 'Changes',
  'current-state': 'Current state',
  documents: 'Documents',
  review: 'Review',
};

/** Back to the list plus the record path: Tenders / tender title / current tab. */
function TenderBreadcrumb({ tenderId, title }: { tenderId: string; title?: string }) {
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const tab = tabLabels[pathname.split('/').at(-1) ?? ''] ?? 'Overview';
  const separator = (
    <li aria-hidden="true" className="text-border">
      /
    </li>
  );
  return (
    <div className="mb-5 flex min-w-0 items-center gap-2">
      <Link
        to="/tenders"
        aria-label="Go back to Tenders"
        title="Back to Tenders"
        className={cn(
          'inline-flex size-7 shrink-0 items-center justify-center rounded-md border bg-card shadow-control',
          'text-muted-foreground hover:bg-surface-hover hover:text-foreground',
          'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none max-sm:size-9',
        )}
      >
        <ArrowLeft aria-hidden="true" className="size-4" />
      </Link>
      <nav aria-label="Breadcrumb" className="min-w-0 flex-1 overflow-hidden">
        <ol className="flex min-w-0 items-center gap-2 text-sm">
          <li className="shrink-0">
            <Link
              to="/tenders"
              activeOptions={{ exact: true }}
              className="text-muted-foreground transition-colors hover:text-foreground"
            >
              Tenders
            </Link>
          </li>
          {separator}
          {title ? (
            <>
              <li className="min-w-0">
                <Link
                  to="/tenders/$tenderId"
                  params={{ tenderId }}
                  title={title}
                  className="block max-w-80 truncate text-muted-foreground transition-colors hover:text-foreground"
                >
                  {title}
                </Link>
              </li>
              {separator}
            </>
          ) : null}
          <li aria-current="page" className="shrink-0 font-medium text-foreground">
            {tab}
          </li>
        </ol>
      </nav>
    </div>
  );
}

function TenderWorkspace() {
  const { tenderId } = Route.useParams();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const tender = useTender(tenderId);
  const tab = tabLabels[pathname.split('/').at(-1) ?? ''] ?? 'Overview';
  useDocumentTitle(tab, undefined, !tender.isSuccess);
  const heading = useRef<HTMLHeadingElement>(null);
  const tabNav = useRef<HTMLElement>(null);
  useEffect(() => {
    const revealActiveTab = () => {
      const nav = tabNav.current;
      const active = nav?.querySelector<HTMLAnchorElement>('[aria-current="page"]');
      if (!nav || !active) return;

      const navBounds = nav.getBoundingClientRect();
      const activeBounds = active.getBoundingClientRect();
      if (activeBounds.right > navBounds.right)
        nav.scrollLeft += activeBounds.right - navBounds.right + 1;
      else if (activeBounds.left < navBounds.left)
        nav.scrollLeft -= navBounds.left - activeBounds.left + 1;
    };

    revealActiveTab();
    window.addEventListener('resize', revealActiveTab);
    return () => window.removeEventListener('resize', revealActiveTab);
  }, [pathname, tender.isSuccess]);
  useEffect(() => {
    if (tender.isSuccess) heading.current?.focus();
  }, [tender.isSuccess, tender.data?.id]);
  if (tender.isPending)
    return (
      <PageContainer>
        <TenderBreadcrumb tenderId={tenderId} />
        <Skeleton className="h-8 w-72" />
        <Skeleton className="mt-5 h-10 w-full" />
        <Skeleton className="mt-6 h-36 w-full" />
      </PageContainer>
    );
  if (tender.isError) {
    const missing =
      tender.error instanceof ApiError &&
      ((tender.error.status === 404 && tender.error.code === 'tender_not_found') ||
        tender.error.status === 422);
    return (
      <PageContainer>
        <TenderBreadcrumb tenderId={tenderId} />
        <section className="py-16 text-center">
          <h1 className="text-lg font-semibold">
            {missing ? 'Tender not found' : 'Tender could not be loaded'}
          </h1>
          <p className="mt-2 text-sm text-muted-foreground">
            {missing
              ? 'This tender does not exist or its identifier is invalid.'
              : tender.error.message}
          </p>
          {!missing && (
            <Button className="mt-4" variant="outline" onClick={() => void tender.refetch()}>
              Retry
            </Button>
          )}
          <div>
            <Link to="/tenders" className="mt-4 inline-block text-sm underline">
              Back to Tenders
            </Link>
          </div>
        </section>
      </PageContainer>
    );
  }
  const item = tender.data;
  return (
    <PageContainer>
      <TenderBreadcrumb tenderId={tenderId} title={item.title} />
      <header className="flex min-w-0 items-start gap-3.5">
        <TintedIcon className="mt-0.5 size-10 rounded-xl max-sm:hidden" />
        <div className="min-w-0">
          <h1
            ref={heading}
            tabIndex={-1}
            className="text-2xl font-semibold tracking-tight wrap-break-word"
          >
            {item.title}
          </h1>
          <dl className="mt-1.5 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
            <div className="flex min-w-0 items-center gap-1.5">
              <dt className="sr-only">Buyer</dt>
              <Building2 aria-hidden="true" className="size-3.5 shrink-0 text-muted-foreground" />
              <dd className={item.buyer ? 'text-foreground-secondary' : 'text-muted-foreground'}>
                {item.buyer || 'Buyer not recorded'}
              </dd>
            </div>
            {item.solicitation_number && (
              <div className="flex min-w-0 items-center gap-1.5">
                <dt className="text-muted-foreground">Solicitation no.</dt>
                <dd className="font-mono text-xs text-foreground-secondary">
                  {item.solicitation_number}
                </dd>
              </div>
            )}
            <div className="flex items-center gap-1.5">
              <dt className="text-muted-foreground">Created</dt>
              <dd className="text-foreground-secondary">
                <time dateTime={item.created_at} title={item.created_at}>
                  {formatDate(item.created_at)}
                </time>
              </dd>
            </div>
            <div className="flex items-center gap-1">
              <dt className="text-muted-foreground">ID</dt>
              <dd className="flex items-center gap-0.5 pl-0.5">
                <Identifier value={tenderId} />
                <CopyButton value={tenderId} label="tender ID" />
              </dd>
            </div>
          </dl>
        </div>
      </header>
      <nav
        ref={tabNav}
        aria-label="Tender workspace"
        className={cn(
          'sticky top-0 z-(--z-sticky) -mx-4 mt-5 overflow-x-auto sm:-mx-8',
          'border-b bg-background px-1 sm:px-5',
        )}
      >
        <ul className="flex min-w-max gap-0.5">
          {tabs.map(({ label, route }) => {
            return (
              <li key={label}>
                <Link
                  to={route}
                  params={{ tenderId }}
                  // Tabs own the path only; in-tab state such as ?document= must not unmark them.
                  activeOptions={{ exact: true, includeSearch: false }}
                  activeProps={{ 'aria-current': 'page' }}
                  className={cn(
                    'relative inline-flex h-10 items-center px-1.5 text-sm text-muted-foreground',
                    'after:absolute after:inset-x-1.5 after:-bottom-px after:h-0.5 after:rounded-full',
                    'hover:text-foreground',
                    'focus-visible:outline-none focus-visible:before:absolute focus-visible:before:inset-x-0 focus-visible:before:inset-y-1.5 focus-visible:before:rounded-md focus-visible:before:ring-2 focus-visible:before:ring-ring',
                    'aria-[current=page]:font-semibold aria-[current=page]:text-accent-foreground aria-[current=page]:after:bg-primary',
                  )}
                >
                  <span className="rounded-md px-1.5 py-1">{label}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      <Outlet />
    </PageContainer>
  );
}

export const Route = createFileRoute('/tenders/$tenderId')({ component: TenderWorkspace });
