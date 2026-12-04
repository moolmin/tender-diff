import { useQueries, useQuery } from '@tanstack/react-query';
import { Link, useNavigate } from '@tanstack/react-router';
import { useRef } from 'react';
import { Button } from '@/components/ui/button';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import { Skeleton } from '@/components/ui/skeleton';
import { documentContentUrl } from '@/features/documents/api';
import { ApiError } from '@/lib/api/client';
import { getState, reviewKeys } from '@/features/review/api';
import type { State, StateFact, StateRequirement, StateValue } from '@/features/review/types';
import { getEvidence, getHistory, getSourceDocument } from './api';

const stateKeys = {
  evidence: (t: string, ids: string[]) => ['tenders', t, 'evidence', ids] as const,
};
const displayValue = (v: StateValue) => String(v.value);
const unknown = (x: string | number | null) => (x === null ? 'unknown' : String(x));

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
  const evidence = useQuery({
    queryKey: stateKeys.evidence(tenderId, evidenceIds),
    queryFn: () => getEvidence(tenderId, evidenceIds),
    enabled: !!selectedItem,
  });
  const displayedSpans = (evidence.data?.evidence ?? []).filter(
    (span) => evidenceIds.includes(span.id) && span.tender_id === tenderId,
  );
  const docs = useQueries({
    queries: displayedSpans.map((span) => ({
      queryKey: ['documents', span.source_document_id],
      queryFn: () => getSourceDocument(span.source_document_id),
    })),
  });
  const docById = new Map(displayedSpans.map((span, i) => [span.source_document_id, docs[i]]));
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
        <div className="border-l-2 border-border pl-3" role="status">
          <p className="font-medium">
            {currentStatusUnknown
              ? `Revision v${snapshot.version} (current status could not be confirmed)`
              : `Historical revision v${snapshot.version} — not the current state`}
          </p>
          <ReturnLink />
        </div>
      )}
      <header>
        <h2 ref={heading} tabIndex={-1} className="text-lg font-semibold">
          {historicalView ? `Revision v${snapshot.version}` : 'Current state'}
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Version {snapshot.version} · As-of order {snapshot.as_of_order} · State ID{' '}
          <span className="font-mono">{snapshot.id}</span>
        </p>
        <p className="mt-2 text-sm text-muted-foreground">
          Document coverage and completeness are unknown; this snapshot does not imply that all
          tender information is included.
        </p>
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
      {history.data && (
        <section aria-labelledby="history-title">
          <h3 id="history-title" className="mb-2 font-semibold">
            Revision history
          </h3>
          {history.data.length === 0 ? (
            <p role="status">History is inconsistent with the current state.</p>
          ) : (
            <ol className="divide-y rounded-md border">
              {history.data.map((row) => {
                const viewing = row.id === snapshot.id;
                return (
                  <li
                    key={row.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-3 py-2 text-sm"
                    aria-current={viewing ? 'page' : undefined}
                  >
                    <span>
                      Version {row.version} · As-of order {row.as_of_order} ·{' '}
                      {row.applied_change_ids.length} applied change IDs ·{' '}
                      <span className="font-mono">{row.id}</span>{' '}
                      {row.id === current.data?.id && <strong className="ml-2">Current</strong>}
                      {viewing && <strong className="ml-2">Viewing</strong>}
                    </span>
                    <Link
                      className="underline"
                      to="."
                      search={(old: Record<string, unknown>) =>
                        ({
                          ...old,
                          revision: row.id === current.data?.id ? undefined : row.id,
                          item: undefined,
                        }) as never
                      }
                    >
                      View revision {row.version}
                    </Link>
                  </li>
                );
              })}
            </ol>
          )}
        </section>
      )}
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
              ) : evidence.isPending ? (
                <Skeleton className="h-20 w-full" />
              ) : evidence.isError ? (
                <div role="alert">
                  Evidence unavailable: {evidence.error.message}
                  <Button variant="outline" onClick={() => void evidence.refetch()}>
                    Retry
                  </Button>
                </div>
              ) : (
                <>
                  <div className="space-y-4">
                    {displayedSpans.map((span) => {
                      const doc = docById.get(span.source_document_id);
                      const location = span.location;
                      return (
                        <article key={span.id} className="border-t pt-3">
                          <p className="font-medium">Stored evidence quote</p>
                          <blockquote className="mt-1 whitespace-pre-wrap">{span.quote}</blockquote>
                          <p className="mt-2">
                            Evidence ID <span className="font-mono">{span.id}</span>
                          </p>
                          <p>
                            Source document{' '}
                            <span className="font-mono">{span.source_document_id}</span>
                          </p>
                          {doc?.isPending ? (
                            <p>Loading document details…</p>
                          ) : doc?.isError ? (
                            <p>Document details are unavailable.</p>
                          ) : (
                            doc?.data && (
                              <p>
                                {doc.data.filename} · {doc.data.kind}
                              </p>
                            )
                          )}
                          <p>
                            Page {unknown(location.page)} · Section {unknown(location.section)} ·
                            Paragraph {unknown(location.paragraph)} · Offsets{' '}
                            {unknown(location.start_offset)}–{unknown(location.end_offset)}
                          </p>
                          <a
                            className="mt-2 inline-block underline"
                            target="_blank"
                            rel="noreferrer"
                            aria-label={`Open source PDF${location.page === null ? '' : `, page ${location.page}`}`}
                            href={documentContentUrl(
                              span.source_document_id,
                              location.page ?? undefined,
                            )}
                          >
                            Open source PDF
                            {location.page === null ? '' : ` (page ${location.page})`}
                          </a>
                        </article>
                      );
                    })}
                  </div>
                  {evidence.data.missing_ids.map((id) => (
                    <p className="mt-3" key={id}>
                      Evidence not found for this tender: <span className="font-mono">{id}</span>
                    </p>
                  ))}
                </>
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
      className="mt-2 inline-block text-sm underline"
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
      <h3 id={`${title}-heading`} className="mb-2 font-semibold">
        {title}
      </h3>
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">None in this snapshot</p>
      ) : (
        <div className="overflow-x-auto rounded-md border">
          <table className="w-full min-w-[720px] text-left text-sm">
            <thead className="border-b bg-muted/50">
              <tr>
                {['Name', 'Value', 'Value kind', 'ID', 'Evidence'].map((x) => (
                  <th key={x} className="px-3 py-2 font-medium">
                    {x}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y">
              {rows.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className="px-3 py-2 font-medium">
                    {name(row)}
                  </th>
                  <td className="px-3 py-2">{displayValue(row.value)}</td>
                  <td className="px-3 py-2">{row.value.kind}</td>
                  <td className="px-3 py-2 font-mono">{row.id}</td>
                  <td className="px-3 py-2">
                    <Button
                      variant="outline"
                      size="sm"
                      aria-label={`Inspect evidence for ${name(row)}`}
                      id={`state-item-${row.id}`}
                      onClick={(e) => onInspect(row.id, e.currentTarget)}
                    >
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
