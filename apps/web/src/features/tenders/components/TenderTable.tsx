import { Link } from '@tanstack/react-router';
import { formatDate, Identifier } from '@/components/workspace';
import { cn } from '@/lib/utils';
import type { Tender } from '../types';

export function TenderTable({ tenders }: { tenders: Tender[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border bg-card">
      <table className="w-full table-fixed border-collapse text-left text-sm">
        <thead>
          <tr>
            <th scope="col" className="pl-4">
              Tender
            </th>
            <th scope="col" className="w-32 md:w-56">
              Buyer
            </th>
            <th scope="col" className="hidden w-32 md:table-cell">
              Created
            </th>
            <th scope="col" className="hidden w-32 lg:table-cell">
              ID
            </th>
          </tr>
        </thead>
        <tbody>
          {tenders.map((tender) => (
            <tr
              key={tender.id}
              // The title link stretches over the row, so the whole row is one navigation target.
              className="relative h-11 transition-colors hover:bg-surface-hover/60 has-focus-visible:bg-surface-hover/60"
            >
              <th scope="row" className="py-2.5 pl-4 text-left font-medium">
                <Link
                  to="/tenders/$tenderId"
                  params={{ tenderId: tender.id }}
                  title={tender.title}
                  className={cn(
                    'block break-words focus-visible:outline-none md:truncate',
                    'after:absolute after:inset-0 after:content-[""]',
                    'focus-visible:after:rounded-lg focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset',
                  )}
                >
                  {tender.title}
                </Link>
              </th>
              <td
                className={cn(
                  'break-words md:truncate',
                  tender.buyer ? 'text-foreground-secondary' : 'text-muted-foreground',
                )}
                title={tender.buyer ?? undefined}
              >
                {tender.buyer || 'Buyer not recorded'}
              </td>
              <td className="hidden whitespace-nowrap text-foreground-secondary md:table-cell">
                <time dateTime={tender.created_at} title={tender.created_at}>
                  {formatDate(tender.created_at)}
                </time>
              </td>
              <td className="hidden lg:table-cell">
                <Identifier value={tender.id} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
