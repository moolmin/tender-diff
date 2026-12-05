import { createFileRoute, Link, Outlet, useRouterState } from '@tanstack/react-router';
import { useEffect, useRef } from 'react';
import { PageContainer } from '@/components/layout/PageContainer';
import { Skeleton } from '@/components/ui/skeleton';
import { Button } from '@/components/ui/button';
import { useTender } from '@/features/tenders/api';
import { ApiError } from '@/lib/api/client';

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
      <h1
        ref={heading}
        tabIndex={-1}
        className="text-xl leading-7 font-semibold tracking-tight break-words focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        {item.title}
      </h1>
      <p className="mt-1 text-sm text-muted-foreground">{item.buyer || 'Buyer not recorded'}</p>
      <nav
        ref={tabNav}
        aria-label="Tender workspace"
        className="-mx-1 mt-6 overflow-x-auto border-b"
      >
        <ul className="flex min-w-max gap-1 pr-2 pl-1">
          {tabs.map(({ label, route }) => {
            return (
              <li key={label}>
                <Link
                  to={route}
                  params={{ tenderId }}
                  activeOptions={{ exact: true }}
                  activeProps={{ 'aria-current': 'page' }}
                  className="inline-flex h-10 items-center px-3 text-sm text-foreground-secondary hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset aria-[current=page]:border-b-2 aria-[current=page]:border-primary aria-[current=page]:font-medium aria-[current=page]:text-primary"
                >
                  {label}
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
