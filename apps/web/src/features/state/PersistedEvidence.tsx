import { useQueries, useQuery } from '@tanstack/react-query';
import { ExternalLink } from 'lucide-react';
import type { ReactNode } from 'react';
import { Button } from '@/components/ui/button';
import { LineageMarker } from '@/components/workspace';
import { cn } from '@/lib/utils';
import { Skeleton } from '@/components/ui/skeleton';
import { documentContentUrl } from '@/features/documents/api';
import { getEvidence, getEvidenceExcerpts, getSourceDocument } from './api';
import { apiErrorMessage } from '@/lib/api/client';

const unknown = (x: string | number | null) => (x === null ? 'unknown' : String(x));

export function PersistedEvidence({
  tenderId,
  groups,
}: {
  tenderId: string;
  groups: { label: string; ids: string[]; message?: string }[];
}) {
  const ids = [...new Set(groups.flatMap((group) => group.ids))];
  const evidence = useQuery({
    queryKey: ['tenders', tenderId, 'evidence', ids],
    queryFn: () => getEvidence(tenderId, ids),
    enabled: ids.length > 0,
  });
  const spans = (evidence.data?.evidence ?? []).filter(
    (span) => ids.includes(span.id) && span.tender_id === tenderId,
  );
  const excerpts = useQuery({
    queryKey: ['tenders', tenderId, 'evidence-excerpts', ids],
    queryFn: () => getEvidenceExcerpts(tenderId, ids),
    enabled: ids.length > 0,
    retry: false,
  });
  const documents = useQueries({
    queries: spans.map((span) => ({
      queryKey: ['documents', span.source_document_id],
      queryFn: () => getSourceDocument(span.source_document_id),
    })),
  });
  if (!ids.length)
    return (
      <div className="space-y-4">
        {groups.map((group) => (
          <section key={group.label}>
            {group.message ? (
              <p>{group.message}</p>
            ) : (
              <>
                <h3 className="font-medium">{group.label}</h3>
                <p>No persisted evidence IDs are recorded.</p>
              </>
            )}
          </section>
        ))}
      </div>
    );
  if (evidence.isPending) return <Skeleton className="h-20 w-full" />;
  if (evidence.isError)
    return (
      <div role="alert" className="space-y-2">
        <p>Evidence unavailable: {apiErrorMessage(evidence.error, evidence.error.message)}</p>
        <Button variant="outline" size="sm" onClick={() => void evidence.refetch()}>
          Retry
        </Button>
      </div>
    );
  return (
    <div className="space-y-4">
      {groups.map((group) => {
        const matching = spans.filter((span) => group.ids.includes(span.id));
        return (
          <section key={group.label} className="space-y-3">
            {group.message ? (
              <p>{group.message}</p>
            ) : (
              <>
                <h3 className="mb-2 font-medium">{group.label}</h3>
                {matching.length === 0 ? (
                  <p className="text-muted-foreground">No persisted evidence IDs are recorded.</p>
                ) : (
                  matching.map((span) => {
                    const index = spans.indexOf(span);
                    const doc = documents[index];
                    const location = span.location;
                    const contentUrl = documentContentUrl(
                      span.source_document_id,
                      location.page ?? undefined,
                    );
                    const excerpt = excerpts.data?.items.find(
                      (item) => item.evidence.id === span.id,
                    )?.excerpt;
                    const excerptText = excerpt?.text;
                    const quoteStart = excerpt?.quote_start;
                    const quoteEnd = excerpt?.quote_end;
                    const hasExcerpt =
                      excerptText !== null &&
                      excerptText !== undefined &&
                      quoteStart !== null &&
                      quoteStart !== undefined &&
                      quoteEnd !== null &&
                      quoteEnd !== undefined;
                    return (
                      <article key={span.id} className="overflow-hidden rounded-lg border bg-card">
                        <figure className="border-b bg-muted/50 px-4 py-3">
                          <figcaption className="mb-1.5 text-xs text-muted-foreground">
                            Stored evidence quote
                          </figcaption>
                          <blockquote className="text-sm leading-6 wrap-break-word whitespace-pre-wrap">
                            {span.quote}
                          </blockquote>
                        </figure>
                        {hasExcerpt && (
                          <figure className="border-b px-4 py-3">
                            <figcaption className="mb-1.5 text-xs text-muted-foreground">
                              Parsed source excerpt
                            </figcaption>
                            <blockquote className="text-sm leading-6 wrap-break-word whitespace-pre-wrap text-foreground-secondary">
                              {excerptText.slice(0, quoteStart)}
                              <mark className="rounded-xs bg-accent px-0.5 font-medium text-foreground">
                                {excerptText.slice(quoteStart, quoteEnd)}
                              </mark>
                              {excerptText.slice(quoteEnd)}
                            </blockquote>
                          </figure>
                        )}
                        <dl className="space-y-1.5 px-4 py-3 text-xs">
                          <EvidenceProperty label="Source">
                            {doc?.isPending ? (
                              <span className="text-muted-foreground">
                                Loading document details…
                              </span>
                            ) : doc?.isError ? (
                              <span className="text-muted-foreground">
                                {apiErrorMessage(doc.error, 'Document details are unavailable.')}
                              </span>
                            ) : (
                              doc?.data && (
                                <span className="flex min-w-0 items-center gap-2">
                                  <LineageMarker
                                    kind={doc.data.kind}
                                    order={doc.data.amendment_order}
                                  />
                                  <span className="min-w-0 wrap-break-word">
                                    {doc.data.filename} · {doc.data.kind}
                                  </span>
                                </span>
                              )
                            )}
                          </EvidenceProperty>
                          <EvidenceProperty label="Location">
                            Page {unknown(location.page)}
                            {excerpt?.table_cell && (
                              <>
                                {' · '}Table {excerpt.table_cell.table_index + 1}, row{' '}
                                {excerpt.table_cell.row_index + 1}, column{' '}
                                {excerpt.table_cell.column_index + 1} ·{' '}
                                {excerpt.table_cell.basis === 'verification_lineage'
                                  ? 'location from the accepted verification'
                                  : 'located again in the current parse; not the verified location'}
                              </>
                            )}
                            {location.section !== null && ` · Section ${location.section}`}
                            {location.paragraph !== null && ` · Paragraph ${location.paragraph}`}
                            {location.start_offset !== null &&
                              location.end_offset !== null &&
                              ` · Offsets ${location.start_offset}–${location.end_offset}`}
                          </EvidenceProperty>
                          <EvidenceProperty label="Evidence ID">
                            <span className="font-mono break-all">{span.id}</span>
                          </EvidenceProperty>
                          <EvidenceProperty label="Document ID">
                            <span className="font-mono break-all">{span.source_document_id}</span>
                          </EvidenceProperty>
                        </dl>
                        <div className="border-t px-4 py-2.5">
                          {contentUrl ? (
                            <a
                              className={cn(
                                'inline-flex min-h-8 items-center gap-1.5 rounded-sm text-sm font-medium text-primary hover:underline',
                                'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                              )}
                              target="_blank"
                              rel="noreferrer"
                              aria-label={`Open source PDF${location.page === null ? '' : `, page ${location.page}`}`}
                              href={contentUrl}
                            >
                              <ExternalLink aria-hidden="true" className="size-3.5" />
                              Open source PDF
                              {location.page === null ? '' : ` (page ${location.page})`}
                            </a>
                          ) : (
                            <span className="text-sm text-muted-foreground">
                              Source PDF unavailable
                            </span>
                          )}
                        </div>
                      </article>
                    );
                  })
                )}
              </>
            )}
          </section>
        );
      })}
      {evidence.data.missing_ids
        .filter((id) => ids.includes(id))
        .map((id) => (
          <p key={id} className="rounded-lg border border-dashed px-4 py-3 text-muted-foreground">
            Evidence not found for this tender: <span className="font-mono break-all">{id}</span>
          </p>
        ))}
    </div>
  );
}

function EvidenceProperty({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-2">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-foreground-secondary">{children}</dd>
    </div>
  );
}
