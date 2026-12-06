import { Fragment, useMemo, useRef, useState } from 'react';
import { ArrowRight, GitCompareArrows } from 'lucide-react';
import { EmptyState, Identifier } from '@/components/workspace';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { Link, useNavigate } from '@tanstack/react-router';
import { Button } from '@/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import { Skeleton } from '@/components/ui/skeleton';
import { documentKeys, listDocuments } from '@/features/documents/api';
import { PersistedEvidence } from '@/features/state/PersistedEvidence';
import { getHistory } from '@/features/state/api';
import { ApiError } from '@/lib/api/client';
import { getState, reviewKeys } from '@/features/review/api';
import { ReviewLink } from '@/features/review/presentation';
import { cn } from '@/lib/utils';
import type { State } from '@/features/review/types';
import type { Analysis } from './types';
import { analysisKeys, analyze } from './api';
import { ChangesView } from './ChangesView';
import { AnalysisView } from './AnalysisView';

export function ComparisonWorkspace({
  tenderId,
  from,
  to,
  inspect,
  proposals,
  view,
}: {
  tenderId: string;
  from?: string;
  to?: string;
  inspect?: string;
  proposals?: string;
  view: 'changes' | 'analysis';
}) {
  const nav = useNavigate();
  const trigger = useRef<HTMLButtonElement | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [draft, setDraft] = useState<{
    urlPair: string;
    from: string;
    to: string;
  } | null>(null);
  const urlPair = `${from ?? ''}\u0000${to ?? ''}`;
  const draftFrom = draft?.urlPair === urlPair ? draft.from : (from ?? '');
  const draftTo = draft?.urlPair === urlPair ? draft.to : (to ?? '');
  const state = useQuery({
    queryKey: reviewKeys.state(tenderId),
    queryFn: () => getState(tenderId),
  });
  const history = useQuery({
    queryKey: reviewKeys.history(tenderId),
    queryFn: () => getHistory(tenderId),
  });
  const ids = useMemo(() => (proposals ?? '').split(',').filter(Boolean).sort(), [proposals]);
  const pairValid =
    !!from &&
    !!to &&
    from !== to &&
    !!history.data?.some((x) => x.id === from) &&
    !!history.data?.some((x) => x.id === to);
  const query = useQuery({
    queryKey: [...analysisKeys.prefix(tenderId), from, to, ids, state.data?.id],
    queryFn: () => analyze(tenderId, from!, to!, ids),
    enabled: pairValid && !!state.data,
  });
  const docs = useInfiniteQuery({
    queryKey: documentKeys.list(tenderId),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => listDocuments(tenderId, pageParam),
    getNextPageParam: (lastPage, _pages, offset) =>
      lastPage.length === 100 ? offset + 100 : undefined,
    enabled: view === 'analysis',
  });
  const amendments = (docs.data?.pages.flat() ?? []).filter((d) => d.kind === 'amendment');
  const selected = query.data;
  const inspectionGroups =
    selected && inspect ? evidenceGroups(selected, history.data ?? [], inspect) : null;
  const set = (patch: Record<string, string | undefined>) =>
    void nav({ search: (old: Record<string, unknown>) => ({ ...old, ...patch }) as never });
  if (state.isPending || history.isPending)
    return (
      <div className="space-y-3 py-6">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-32 w-full" />
      </div>
    );
  if (state.isError) {
    if (state.error instanceof ApiError && state.error.code === 'baseline_missing')
      return (
        <EmptyState
          icon={GitCompareArrows}
          title="No baseline yet"
          className="my-6"
          action={<ReviewLink tenderId={tenderId} />}
        >
          Comparisons start from a baseline: facts accepted from the original document. Establish it
          in Review, then reconcile an amendment to create a revision to compare.
        </EmptyState>
      );
    const disabled =
      state.error instanceof ApiError &&
      state.error.status === 404 &&
      state.error.code === 'http_error';
    return (
      <section role="alert" className="py-8">
        <h2 className="font-semibold">{disabled ? 'API unavailable' : 'Comparison unavailable'}</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          {disabled ? 'The current state API is not enabled.' : state.error.message}
        </p>
        <Button className="mt-3" variant="outline" onClick={() => void state.refetch()}>
          Retry
        </Button>
      </section>
    );
  }
  if (history.isError)
    return (
      <section role="alert">
        Revision history unavailable: {history.error.message}
        <Button onClick={() => void history.refetch()}>Retry</Button>
      </section>
    );
  const snapshots = history.data ?? [];
  if (snapshots.length < 2)
    return (
      <EmptyState
        icon={GitCompareArrows}
        title="Nothing to compare yet"
        className="my-6"
        action={<ReviewLink tenderId={tenderId} />}
      >
        Only one authoritative revision exists; comparison needs two. Reconcile an amendment in
        Review to create the next revision.
      </EmptyState>
    );
  // as-of order 0 is the original; n means amendments through order n are applied.
  const stage = (s: State) => (s.as_of_order === 0 ? 'Original' : `Amendment ${s.as_of_order}`);
  const revision = (s: State) => (
    <span className="flex min-w-0 items-center gap-1.5">
      <span className="font-medium tabular-nums">v{s.version}</span>
      <span className="truncate">{stage(s)}</span>
      {s.id === state.data?.id && (
        <span className="rounded-sm bg-accent px-1 text-xs font-medium text-accent-foreground">
          Current
        </span>
      )}
      <Identifier value={s.id} className="ml-1" />
    </span>
  );
  const compare = () => {
    set({ from: draftFrom || undefined, to: draftTo || undefined, inspect: undefined });
  };
  const validPair =
    !!from &&
    !!to &&
    from !== to &&
    snapshots.some((s) => s.id === from) &&
    snapshots.some((s) => s.id === to);
  const linkSearch = { from, to, inspect: undefined, proposals };
  return (
    <div className="space-y-6 py-6">
      <header>
        <h2 ref={heading} tabIndex={-1} className="font-semibold">
          {view === 'changes' ? 'Changes' : 'Analysis'}
        </h2>
        <p className="mt-0.5 text-sm text-muted-foreground">
          Choose two authoritative revisions to compare. No pair is selected automatically.
        </p>
      </header>
      <section className="flex flex-wrap items-end gap-2" aria-label="Comparison selection">
        {(['from', 'to'] as const).map((side) => (
          <Fragment key={side}>
            {side === 'to' && (
              <ArrowRight
                aria-hidden="true"
                className="mb-2.5 hidden size-4 shrink-0 text-muted-foreground sm:block"
              />
            )}
            <label className="grid w-full min-w-0 gap-1.5 text-xs font-medium text-muted-foreground sm:w-72">
              {side === 'from' ? 'Earlier revision' : 'Later revision'}
              <Select
                value={(side === 'from' ? draftFrom : draftTo) || 'none'}
                onValueChange={(value) => {
                  const picked = value === 'none' ? '' : value;
                  setDraft({
                    urlPair,
                    from: side === 'from' ? picked : draftFrom,
                    to: side === 'to' ? picked : draftTo,
                  });
                }}
              >
                <SelectTrigger
                  id={side === 'from' ? 'from-state' : 'to-state'}
                  aria-label={side === 'from' ? 'Earlier revision' : 'Later revision'}
                  className="min-w-0 text-foreground"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">
                    Choose {side === 'from' ? 'earlier' : 'later'} revision
                  </SelectItem>
                  {snapshots.map((s) => (
                    <SelectItem key={s.id} value={s.id}>
                      {revision(s)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </label>
          </Fragment>
        ))}
        <Button onClick={compare} className="max-sm:w-full">
          Compare
        </Button>
      </section>
      {!from && !to && (
        <p role="status" className="text-sm text-muted-foreground">
          Choose an earlier and later revision to compare.
        </p>
      )}
      {!!from !== !!to && <p role="status">Choose both revisions.</p>}
      {from && to && from === to && <p role="status">Choose two distinct revisions.</p>}
      {(from && to && !snapshots.some((s) => s.id === from)) ||
      (from && to && !snapshots.some((s) => s.id === to)) ? (
        <p role="status">A selected revision is not in this tender&apos;s history.</p>
      ) : null}
      {validPair && query.isPending && <Skeleton className="h-24 w-full" />}
      {validPair && (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-md bg-muted/50 px-3 py-2 text-sm">
          <p className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-foreground-secondary">
            <span className="text-muted-foreground">Comparing</span>
            {revision(snapshots.find((s) => s.id === from)!)}
            <ArrowRight aria-label="to" className="size-3.5 shrink-0 text-muted-foreground" />
            {revision(snapshots.find((s) => s.id === to)!)}
          </p>
          {selected && (
            <Link
              to={view === 'changes' ? '/tenders/$tenderId/analysis' : '/tenders/$tenderId/changes'}
              params={{ tenderId }}
              search={linkSearch}
              className={cn(
                'inline-flex min-h-8 items-center gap-1 rounded-sm font-medium text-primary',
                'hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
              )}
            >
              View {view === 'changes' ? 'analysis' : 'changes'}
              <ArrowRight aria-hidden="true" className="size-3.5" />
            </Link>
          )}
        </div>
      )}
      {validPair && query.isError && (
        <div role="alert">
          <p>
            {query.error instanceof ApiError
              ? `${query.error.code}: ${query.error.message}`
              : query.error.message}
          </p>
          {query.error instanceof ApiError && query.error.code === 'invalid_snapshot_range' ? (
            <p>This comparison direction is unsupported.</p>
          ) : (
            <Button variant="outline" onClick={() => void query.refetch()}>
              Retry
            </Button>
          )}
        </div>
      )}
      {selected && (
        <>
          {selected.finding_scope === 'historical' ? (
            <p role="status">
              Historical comparison — v{selected.target_version} is not the current state.
            </p>
          ) : selected.target_state_id !== state.data.id ? (
            <p role="status">Current status could not be confirmed.</p>
          ) : null}
          {view === 'changes' ? (
            <ChangesView
              tenderId={tenderId}
              data={selected}
              snapshots={snapshots}
              onInspect={(id, b) => {
                trigger.current = b;
                set({ inspect: id });
              }}
            />
          ) : (
            <AnalysisView
              data={selected}
              snapshots={snapshots}
              onInspect={(id, b) => {
                trigger.current = b;
                set({ inspect: id });
              }}
              documents={amendments.map((d) => ({
                id: d.id,
                filename: d.filename,
              }))}
              selected={ids}
              onProposalsChange={(v) => set({ proposals: v.length ? v.join(',') : undefined })}
            />
          )}
          {view === 'analysis' && docs.isError && (
            <div role="alert">
              Proposal documents unavailable: {docs.error.message}
              <Button variant="outline" onClick={() => void docs.refetch()}>
                Retry
              </Button>
            </div>
          )}
          {view === 'analysis' && docs.hasNextPage && (
            <p className="text-xs text-muted-foreground">
              More documents may exist in the loaded list.
            </p>
          )}
          {view === 'analysis' && docs.hasNextPage && (
            <Button
              variant="outline"
              onClick={() => void docs.fetchNextPage()}
              disabled={docs.isFetchingNextPage}
            >
              Load more documents
            </Button>
          )}
          <Sheet
            open={!!inspect}
            onOpenChange={(open) => {
              if (!open) set({ inspect: undefined });
            }}
          >
            <SheetContent
              onCloseAutoFocus={(e) => {
                e.preventDefault();
                (trigger.current?.isConnected ? trigger.current : heading.current)?.focus();
              }}
            >
              <SheetHeader>
                <SheetTitle>Evidence inspection</SheetTitle>
                <SheetDescription>
                  Persisted evidence references; source match and semantic support are not
                  re-checked here.
                </SheetDescription>
              </SheetHeader>
              <div className="space-y-4 overflow-y-auto px-4 pb-6 text-sm">
                {!inspectionGroups ? (
                  <p role="status">This item is not in the displayed comparison.</p>
                ) : (
                  <PersistedEvidence tenderId={tenderId} groups={inspectionGroups} />
                )}
              </div>
            </SheetContent>
          </Sheet>
        </>
      )}
    </div>
  );
}

function evidenceGroups(
  data: Analysis,
  snapshots: State[],
  id: string,
): { label: string; ids: string[]; message?: string }[] | null {
  const issue = data.current_issues.find((item) => item.id === id);
  if (issue) return [{ label: 'Issue evidence', ids: issue.evidence_ids }];
  const event = data.applied_revision_events.find((item) => item.change_id === id);
  const finding = data.findings.find((item) => item.finding_id === id);
  const item = event ?? finding;
  if (!item) return null;
  const fromState = snapshots.find((state) => state.id === item.from_state_id);
  const toState = snapshots.find((state) => state.id === item.to_state_id);
  const from = fromState?.requirements.find((row) => row.id === item.requirement_id);
  const to = toState?.requirements.find((row) => row.id === item.requirement_id);
  const valueGroup = (
    side: 'earlier' | 'later',
    state: State | undefined,
    requirement: State['requirements'][number] | undefined,
  ) => {
    const label = `${side === 'earlier' ? 'Earlier' : 'Later'} value evidence`;
    if (side === 'earlier' && item.operation === 'add')
      return { label, ids: [], message: 'Not applicable: requirement added' };
    if (side === 'later' && item.operation === 'remove')
      return { label, ids: [], message: 'Not applicable: requirement removed' };
    if (!state || !requirement)
      return {
        label,
        ids: [],
        message: state
          ? `Unavailable: v${state.version} snapshot does not contain this requirement`
          : `Unavailable: unknown-version snapshot does not contain this requirement`,
      };
    return {
      label: `${side === 'earlier' ? 'Earlier' : 'Later'} value evidence (v${state.version})`,
      ids: requirement.evidence_ids,
    };
  };
  return [
    { label: 'Recorded change evidence', ids: item.evidence_ids },
    valueGroup('earlier', fromState, from),
    valueGroup('later', toState, to),
  ];
}
