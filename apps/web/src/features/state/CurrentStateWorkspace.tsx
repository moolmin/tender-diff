import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate } from '@tanstack/react-router';
import { useRef } from 'react';
import { FileSearch, History } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { CopyButton, Identifier, Note } from '@/components/workspace';
import { cn } from '@/lib/utils';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import { Skeleton } from '@/components/ui/skeleton';
import { ApiError } from '@/lib/api/client';
import { getState, reviewKeys } from '@/features/review/api';
import type { State, StateFact, StateRequirement, StateValue } from '@/features/review/types';
import { getHistory } from './api';
import { PersistedEvidence } from './PersistedEvidence';
const displayValue = (v: StateValue) => String(v.value);

export function CurrentStateWorkspace({
  tenderId,
  revision,
  itemId,
}: {
  tenderId: string;
  revision?: string;
  itemId?: string;
}) {
  const navigate = useNavigate();
  const trigger = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const current = useQuery({
    queryKey: reviewKeys.state(tenderId),
    queryFn: () => getState(tenderId),
  });
  const history = useQuery({
    queryKey: reviewKeys.history(tenderId),
    queryFn: () => getHistory(tenderId),
  });
  const selected = revision ? history.data?.find((s) => s.id === revision) : current.data;
  const currentStatusUnknown = !!revision && current.isError;
  const markerMissing =
    current.data && history.data && !history.data.some((s) => s.id === current.data.id);
  const selectedItem =
    selected && itemId
      ? [...selected.accepted_facts, ...selected.requirements].find((x) => x.id === itemId)
      : undefined;
  const evidenceIds = selectedItem?.evidence_ids ?? [];
  const setSearch = (nextRevision: string | undefined, nextItem: string | undefined) =>
    navigate({
      to: '.',
      search: (old: Record<string, unknown>) =>
        ({ ...old, revision: nextRevision, item: nextItem }) as never,
    });
  const retry = () => {
    if (revision) void history.refetch();
    else {
      void current.refetch();
      void history.refetch();
    }
  };

  if (current.isPending || (!!revision && history.isPending))
    return (
      <div className="space-y-4 py-6">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-32 w-full" />
      </div>
    );
  const currentError = current.error;
  const currentMissing =
    currentError instanceof ApiError &&
    currentError.status === 404 &&
    currentError.code === 'baseline_missing';
  const apiDisabled =
    currentError instanceof ApiError &&
    currentError.status === 404 &&
    currentError.code === 'http_error';
  if (!revision && current.isError)
    return (
      <section className="py-8" role="alert">
        <h2 className="font-semibold">
          {currentMissing
            ? 'No baseline established'
            : apiDisabled
              ? 'Current state API unavailable'
              : 'Current state unavailable'}
        </h2>
        <p className="mt-2 text-sm text-muted-foreground">
          {currentMissing
            ? 'Establish a baseline in Review before a current state can be shown.'
            : apiDisabled
              ? 'The current state endpoint is not enabled.'
              : current.error.message}
        </p>
        {currentMissing ? (
          <Link
            className="mt-3 inline-block underline"
            to="/tenders/$tenderId/review"
            params={{ tenderId }}
            search={{
              document: undefined,
              run: undefined,
              parse: undefined,
              execution: undefined,
              location: undefined,
              inspect: undefined,
            }}
          >
            Go to Review
          </Link>
        ) : (
          <Button className="mt-3" variant="outline" onClick={retry}>
            Retry
          </Button>
        )}
      </section>
    );
  if (revision && history.isError)
    return (
      <section className="py-8" role="alert">
        <h2 className="font-semibold">Revision history unavailable</h2>
        <p className="mt-2 text-sm text-muted-foreground">{history.error.message}</p>
        <Button className="mt-3" variant="outline" onClick={retry}>
          Retry
        </Button>
        <ReturnLink />
      </section>
    );
  if (revision && !selected)
    return (
      <section className="py-8">
        <h2 className="font-semibold">Revision not found in this tender&apos;s history</h2>
        <ReturnLink />
      </section>
    );

  const snapshot = selected as State;
  const historicalView = !!revision && snapshot.id !== current.data?.id;
  const title = itemId
    ? selectedItem
      ? itemName(selectedItem)
      : 'This item is not in the displayed revision'
    : '';
  const invalidAssociation = !!itemId && !selectedItem;
  const historyError = !revision && history.isError;
  return (
    <div className="space-y-6 py-6">
      {historicalView && (
        <div
          className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 rounded-lg border bg-muted/60 px-4 py-2.5"
          role="status"
        >
          <p className="flex items-center gap-2 font-medium">
            <History aria-hidden="true" className="size-4 text-muted-foreground" />
            {currentStatusUnknown
              ? `Revision v${snapshot.version} (current status could not be confirmed)`
              : `Historical revision v${snapshot.version} — not the current state`}
          </p>
          <ReturnLink />
        </div>
      )}
      <header className="space-y-2">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 ref={heading} tabIndex={-1} className="font-semibold">
            {historicalView ? `Revision v${snapshot.version}` : 'Current state'}
          </h2>
          <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground tabular-nums">
            <span>Version {snapshot.version}</span>
            <span aria-hidden="true">·</span>
            <span>As-of order {snapshot.as_of_order}</span>
            <span aria-hidden="true">·</span>
            <span className="flex items-center gap-1">
              State ID <Identifier value={snapshot.id} />
              <CopyButton value={snapshot.id} label="state ID" />
            </span>
          </p>
        </div>
        <Note>
          Document coverage and completeness are unknown; this snapshot does not imply that all
          tender information is included.
        </Note>
      </header>
      {historyError ? (
        <div role="alert">
          <p>History unavailable: {history.error.message}</p>
          <Button variant="outline" onClick={() => void history.refetch()}>
            Retry history
          </Button>
        </div>
      ) : markerMissing ? (
        <div role="status">
          Current state could not be matched to a history entry.{' '}
          <Button variant="outline" onClick={retry}>
            Refresh
          </Button>
        </div>
      ) : null}
      <div className="grid grid-cols-1 gap-x-10 gap-y-8 xl:grid-cols-[minmax(0,1fr)_17rem]">
        <div className="min-w-0 space-y-8">
          <StateTable
            title="Procurement information"
            rows={snapshot.accepted_facts}
            name={(x) => (x as StateFact).field_name}
            onInspect={(id, button) => {
              trigger.current = button;
              setSearch(revision, id);
            }}
          />
          <StateTable
            title="Requirements"
            rows={snapshot.requirements}
            name={(x) => (x as StateRequirement).name}
            onInspect={(id, button) => {
              trigger.current = button;
              setSearch(revision, id);
            }}
          />
        </div>
        {history.data && (
          <aside aria-labelledby="history-title" className="min-w-0">
            <h3 id="history-title" className="mb-3 font-semibold">
              Revision history
            </h3>
            {history.data.length === 0 ? (
              <p role="status" className="text-sm text-muted-foreground">
                History is inconsistent with the current state.
              </p>
            ) : (
              <ol className="relative">
                {history.data.map((row, index) => {
                  const viewing = row.id === snapshot.id;
                  const isCurrent = row.id === current.data?.id;
                  const last = index === history.data.length - 1;
                  return (
                    <li
                      key={row.id}
                      className={cn(
                        'relative grid grid-cols-[1.25rem_minmax(0,1fr)_auto] gap-x-2 rounded-md py-2 pr-2 pl-1',
                        viewing && 'bg-accent/60',
                      )}
                      aria-current={viewing ? 'page' : undefined}
                    >
                      {!last && (
                        <span
                          aria-hidden="true"
                          className="absolute top-5 bottom-0 left-3.5 w-px translate-y-1 bg-border"
                        />
                      )}
                      <span
                        aria-hidden="true"
                        className={cn(
                          'relative mt-1 ml-1 size-2.5 rounded-full border-2 bg-card',
                          isCurrent ? 'border-primary bg-primary' : 'border-foreground/30',
                        )}
                      />
                      <span className="min-w-0">
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span className="font-medium">Version {row.version}</span>
                          {isCurrent && (
                            <strong className="rounded-sm bg-primary/10 px-1.5 text-xs font-medium text-primary">
                              Current
                            </strong>
                          )}
                          {viewing && (
                            <strong className="rounded-sm bg-muted px-1.5 text-xs font-medium text-foreground-secondary">
                              Viewing
                            </strong>
                          )}
                        </span>
                        <span className="mt-0.5 block text-xs text-muted-foreground tabular-nums">
                          As-of order {row.as_of_order} · {row.applied_change_ids.length} applied
                          change IDs
                        </span>
                        <Identifier value={row.id} className="mt-0.5 block" />
                      </span>
                      <Link
                        className={cn(
                          'self-start rounded-sm text-xs font-medium text-primary hover:underline',
                          'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                        )}
                        aria-label={`View revision ${row.version}`}
                        to="."
                        search={(old: Record<string, unknown>) =>
                          ({
                            ...old,
                            revision: row.id === current.data?.id ? undefined : row.id,
                            item: undefined,
                          }) as never
                        }
                      >
                        View
                      </Link>
                    </li>
                  );
                })}
              </ol>
            )}
          </aside>
        )}
      </div>
      {itemId && (
        <Sheet
          open
          onOpenChange={(open) => {
            if (!open) setSearch(revision, undefined);
          }}
        >
          <SheetContent
            onCloseAutoFocus={(e) => {
              e.preventDefault();
              const opener = trigger.current?.isConnected
                ? trigger.current
                : document.getElementById(`state-item-${itemId}`);
              (opener ?? heading.current)?.focus();
            }}
          >
            <SheetHeader>
              <SheetTitle>{invalidAssociation ? title : `Evidence for ${title}`}</SheetTitle>
              <SheetDescription>
                Persisted evidence spans recorded with this tender state. They are not verification
                outcomes or model clues; source match and semantic support are not re-checked here.
              </SheetDescription>
            </SheetHeader>
            <div className="overflow-y-auto px-4 pb-6 text-sm">
              {invalidAssociation ? (
                <p role="status">This item is not in the displayed revision.</p>
              ) : (
                <PersistedEvidence
                  tenderId={tenderId}
                  groups={[{ label: 'Recorded evidence', ids: evidenceIds }]}
                />
              )}
            </div>
          </SheetContent>
        </Sheet>
      )}
    </div>
  );
}
function itemName(item: StateFact | StateRequirement) {
  return 'field_name' in item ? item.field_name : item.name;
}
function ReturnLink() {
  return (
    <Link
      className="text-sm font-medium text-primary hover:underline"
      to="."
      search={{ revision: undefined, item: undefined }}
    >
      Return to current state
    </Link>
  );
}
function StateTable({
  title,
  rows,
  name,
  onInspect,
}: {
  title: string;
  rows: (StateFact | StateRequirement)[];
  name: (row: StateFact | StateRequirement) => string;
  onInspect: (id: string, button: HTMLButtonElement) => void;
}) {
  return (
    <section aria-labelledby={`${title}-heading`}>
      <div className="mb-2 flex items-baseline gap-2">
        <h3 id={`${title}-heading`} className="font-semibold">
          {title}
        </h3>
        <span className="text-xs text-muted-foreground tabular-nums">{rows.length}</span>
      </div>
      {rows.length === 0 ? (
        <p className="rounded-lg border border-dashed px-4 py-3 text-sm text-muted-foreground">
          None in this snapshot
        </p>
      ) : (
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full min-w-180 text-left text-sm">
            <thead>
              <tr>
                <th className="w-[30%] pl-4">Name</th>
                <th>Value</th>
                <th className="w-24">Value kind</th>
                <th className="w-28">ID</th>
                <th className="w-36">
                  <span className="sr-only">Evidence</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="hover:bg-surface-hover/50">
                  <th scope="row" className="pl-4 text-left font-medium">
                    {name(row)}
                  </th>
                  <td className="break-words">{displayValue(row.value)}</td>
                  <td className="text-xs text-muted-foreground">{row.value.kind}</td>
                  <td>
                    <Identifier value={row.id} />
                  </td>
                  <td className="py-1.5 text-right">
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-foreground-secondary hover:text-foreground"
                      aria-label={`Inspect evidence for ${name(row)}`}
                      id={`state-item-${row.id}`}
                      onClick={(e) => onInspect(row.id, e.currentTarget)}
                    >
                      <FileSearch aria-hidden="true" className="size-4" />
                      Inspect evidence
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
