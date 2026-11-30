import { createFileRoute } from '@tanstack/react-router';
import { Files } from 'lucide-react';
import { cn } from '@/lib/utils';

const previewTenders = [
  {
    id: 'TD-2026-0148',
    title: 'Regional flood control modernization',
    authority: 'Ministry of Land and Infrastructure',
    deadline: 'Dec 18, 2026',
    value: '₩4.82B',
    changes: '3 changes',
    status: 'Review needed',
  },
  {
    id: 'TD-2026-0139',
    title: 'Public hospital imaging equipment supply',
    authority: 'National Medical Center',
    deadline: 'Dec 12, 2026',
    value: '₩1.26B',
    changes: '1 change',
    status: 'Source checked',
  },
  {
    id: 'TD-2026-0121',
    title: 'Seoul north district transit hub design',
    authority: 'Seoul Metropolitan Government',
    deadline: 'Dec 09, 2026',
    value: '₩860M',
    changes: 'No changes',
    status: 'Monitoring',
  },
  {
    id: 'TD-2026-0115',
    title: 'Integrated school meal services platform',
    authority: 'Korea School Safety Association',
    deadline: 'Dec 04, 2026',
    value: '₩312M',
    changes: '2 changes',
    status: 'Conflicting evidence',
  },
  {
    id: 'TD-2026-0102',
    title: 'Coastal observation sensor network',
    authority: 'Korea Hydrographic and Oceanographic Agency',
    deadline: 'Nov 28, 2026',
    value: '₩2.14B',
    changes: '1 change',
    status: 'Review needed',
  },
] as const;

function TendersPage() {
  return (
    <div className="mx-auto w-full max-w-6xl">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Tenders</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Review current tender information and changes across amendments.
          </p>
        </div>
      </div>
      {import.meta.env.DEV ? (
        <section
          aria-label="Development fixture preview"
          className="overflow-hidden rounded-lg border bg-card"
        >
          <div
            className={cn(
              'flex items-center gap-2 border-b bg-muted/40 px-4 py-2.5',
              'text-xs text-muted-foreground',
            )}
          >
            <span className="size-1.5 rounded-full bg-primary" />
            Development preview · fictional sample data for layout review
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-190 border-collapse text-left text-sm">
              <thead className="bg-card text-xs font-medium text-muted-foreground">
                <tr className="h-10 border-b">
                  <th scope="col" className="w-[42%] px-4 font-medium">
                    Tender
                  </th>
                  <th scope="col" className="px-3 font-medium">
                    Deadline
                  </th>
                  <th scope="col" className="px-3 text-right font-medium">
                    Est. value
                  </th>
                  <th scope="col" className="px-3 font-medium">
                    Amendments
                  </th>
                  <th scope="col" className="px-4 font-medium">
                    Review status
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {previewTenders.map((tender) => (
                  <tr key={tender.id} className="h-17 transition-colors hover:bg-muted/35">
                    <td className="px-4 py-2">
                      <div className="flex min-w-0 items-center gap-3">
                        <span className="flex size-8 shrink-0 items-center justify-center rounded-md border bg-background text-muted-foreground">
                          <Files aria-hidden="true" className="size-4 stroke-[1.75]" />
                        </span>
                        <div className="min-w-0">
                          <div className="truncate font-medium">{tender.title}</div>
                          <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
                            <span className="shrink-0 font-mono">{tender.id}</span>
                            <span aria-hidden="true">·</span>
                            <span className="truncate">{tender.authority}</span>
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="px-3 whitespace-nowrap text-muted-foreground">
                      {tender.deadline}
                    </td>
                    <td className="px-3 text-right font-mono text-[13px] whitespace-nowrap tabular-nums">
                      {tender.value}
                    </td>
                    <td className="px-3 whitespace-nowrap text-muted-foreground">
                      {tender.changes}
                    </td>
                    <td className="px-4 whitespace-nowrap">
                      <span className="inline-flex items-center gap-1.5 text-xs text-foreground/80">
                        <span className="size-1.5 rounded-full bg-muted-foreground/60" />
                        {tender.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : (
        <section
          className={cn(
            'flex min-h-72 flex-col items-center justify-center',
            'rounded-lg border border-dashed bg-card px-6 py-12 text-center',
          )}
        >
          <span className="mb-4 flex size-10 items-center justify-center rounded-lg bg-accent text-accent-foreground">
            <Files aria-hidden="true" className="size-5" />
          </span>
          <h2 className="text-base font-medium">No tenders yet</h2>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground">
            Tender intake is not available yet. Once implemented, tenders will appear here with
            their source documents and amendment history.
          </p>
          <p className="mt-4 text-xs font-medium text-muted-foreground">
            Tender management · Not implemented
          </p>
        </section>
      )}
    </div>
  );
}

export const Route = createFileRoute('/tenders')({ component: TendersPage });
