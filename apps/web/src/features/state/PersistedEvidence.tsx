import { useQueries, useQuery } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { documentContentUrl } from '@/features/documents/api';
import { getEvidence, getSourceDocument } from './api';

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
      <div role="alert">
        Evidence unavailable: {evidence.error.message}
        <Button variant="outline" onClick={() => void evidence.refetch()}>
          Retry
        </Button>
      </div>
    );
  return (
    <div className="space-y-4">
      {groups.map((group) => {
        const matching = spans.filter((span) => group.ids.includes(span.id));
        return (
          <section key={group.label}>
            {group.message ? (
              <p>{group.message}</p>
            ) : (
              <>
                <h3 className="font-medium">{group.label}</h3>
                {matching.length === 0 ? (
                  <p>No persisted evidence IDs are recorded.</p>
                ) : (
                  matching.map((span) => {
                    const index = spans.indexOf(span);
                    const doc = documents[index];
                    const location = span.location;
                    return (
                      <article key={span.id} className="border-t pt-3">
                        <p>Stored evidence quote</p>
                        <blockquote className="whitespace-pre-wrap">{span.quote}</blockquote>
                        <p>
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
                          className="underline"
                          target="_blank"
                          rel="noreferrer"
                          aria-label={`Open source PDF${location.page === null ? '' : `, page ${location.page}`}`}
                          href={documentContentUrl(
                            span.source_document_id,
                            location.page ?? undefined,
                          )}
                        >
                          Open source PDF{location.page === null ? '' : ` (page ${location.page})`}
                        </a>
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
          <p key={id}>
            Evidence not found for this tender: <span className="font-mono">{id}</span>
          </p>
        ))}
    </div>
  );
}
