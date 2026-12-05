import { Link } from '@tanstack/react-router';
import { formatDate, Identifier, TintedIcon } from '@/components/workspace';
import { cn } from '@/lib/utils';
import type { Tender } from '../types';

export function TenderTable({ tenders }: { tenders: Tender[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border bg-card">
      <table className="w-full table-fixed border-collapse text-left text-sm">
        <thead>
          <tr>
            <th scope="col" className="pl-5">
              Tender
            </th>
            <th scope="col" className="hidden w-32 md:table-cell">
              Created
            </th>
            <th scope="col" className="hidden w-32 pr-5 lg:table-cell">
              ID
            </th>
          </tr>
        </thead>
        <tbody>
          {tenders.map((tender) => (
            <tr
              key={tender.id}
              // The title link stretches over the row, so the whole row is one navigation target.
              className="relative transition-colors hover:bg-surface-hover/60 has-focus-visible:bg-surface-hover/60"
            >
              <th scope="row" className="py-3 pl-5 text-left font-normal">
                <div className="flex min-w-0 items-center gap-3">
                  <TintedIcon />
                  <div className="min-w-0">
                    <Link
                      to="/tenders/$tenderId"
                      params={{ tenderId: tender.id }}
                      title={tender.title}
                      className={cn(
                        'block font-medium break-words focus-visible:outline-none md:truncate',
                        'after:absolute after:inset-0 after:content-[""]',
                        'focus-visible:after:rounded-lg focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset',
                      )}
                    >
                      {tender.title}
                    </Link>
                    {/* The buyer stays with the title, so the row reads as one record. */}
                    <span
                      title={tender.buyer ?? undefined}
                      className={cn(
                        'mt-0.5 block truncate text-xs',
                        tender.buyer ? 'text-foreground-secondary' : 'text-muted-foreground',
                      )}
                    >
                      {tender.buyer || 'Buyer not recorded'}
                    </span>
                  </div>
                </div>
              </th>
              <td className="hidden whitespace-nowrap text-foreground-secondary md:table-cell">
                <time dateTime={tender.created_at} title={tender.created_at}>
                  {formatDate(tender.created_at)}
                </time>
              </td>
              <td className="hidden pr-5 lg:table-cell">
                <Identifier value={tender.id} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
