import { createFileRoute, Link, Outlet, useRouterState } from '@tanstack/react-router';
import { useEffect, useRef } from 'react';
import { Building2 } from 'lucide-react';
import { PageContainer } from '@/components/layout/PageContainer';
import { Skeleton } from '@/components/ui/skeleton';
import { Button } from '@/components/ui/button';
import { useTender } from '@/features/tenders/api';
import { ApiError } from '@/lib/api/client';
import { CopyButton, formatDate, Identifier } from '@/components/workspace';
import { cn } from '@/lib/utils';

const tabs = [
  { label: 'Overview', route: '/tenders/$tenderId/' },
  { label: 'Documents', route: '/tenders/$tenderId/documents' },
  { label: 'Review', route: '/tenders/$tenderId/review' },
  { label: 'Current state', route: '/tenders/$tenderId/current-state' },
  { label: 'Changes', route: '/tenders/$tenderId/changes' },
  { label: 'Analysis', route: '/tenders/$tenderId/analysis' },
];

function TenderWorkspace() {
  const { tenderId } = Route.useParams();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const tender = useTender(tenderId);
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
      <header className="min-w-0">
        <h1
          ref={heading}
          tabIndex={-1}
          className="text-xl leading-7 font-semibold tracking-tight break-words"
        >
          {item.title}
        </h1>
        <dl className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
          <div className="flex min-w-0 items-center gap-1.5">
            <dt className="sr-only">Buyer</dt>
            <Building2 aria-hidden="true" className="size-3.5 shrink-0 text-muted-foreground" />
            <dd className={item.buyer ? 'text-foreground-secondary' : 'text-muted-foreground'}>
              {item.buyer || 'Buyer not recorded'}
            </dd>
          </div>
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
      </header>
      <nav
        ref={tabNav}
        aria-label="Tender workspace"
        className={cn(
          'sticky top-12 z-(--z-sticky) -mx-4 mt-4 overflow-x-auto sm:-mx-8',
          'border-b bg-card px-1 sm:px-5',
        )}
      >
        <ul className="flex min-w-max gap-0.5">
          {tabs.map(({ label, route }) => {
            return (
              <li key={label}>
                <Link
                  to={route}
                  params={{ tenderId }}
                  activeOptions={{ exact: true }}
                  activeProps={{ 'aria-current': 'page' }}
                  className={cn(
                    'relative inline-flex h-10 items-center px-1.5 text-sm text-muted-foreground',
                    'after:absolute after:inset-x-1.5 after:-bottom-px after:h-0.5 after:rounded-full',
                    'hover:text-foreground',
                    'focus-visible:outline-none focus-visible:before:absolute focus-visible:before:inset-x-0 focus-visible:before:inset-y-1.5 focus-visible:before:rounded-md focus-visible:before:ring-2 focus-visible:before:ring-ring',
                    'aria-[current=page]:font-medium aria-[current=page]:text-foreground aria-[current=page]:after:bg-primary',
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
