import { Link } from '@tanstack/react-router';
import type { Tender } from '../types';

export function TenderTable({ tenders }: { tenders: Tender[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border bg-card">
      <table className="w-full min-w-160 border-collapse text-left text-sm">
        <thead className="bg-muted/50 text-xs font-medium text-muted-foreground">
          <tr className="h-10 border-b">
            <th scope="col" className="px-4 font-medium">
              Tender
            </th>
            <th scope="col" className="px-3 font-medium">
              Buyer
            </th>
            <th scope="col" className="px-3 font-medium">
              Created
            </th>
            <th scope="col" className="px-3 font-medium">
              ID
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border/70">
          {tenders.map((tender) => (
            <tr key={tender.id} className="h-16">
              <th scope="row" className="px-4 py-2 text-left font-medium">
                <Link
                  to="/tenders/$tenderId"
                  params={{ tenderId: tender.id }}
                  className="rounded-sm underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                >
                  {tender.title}
                </Link>
              </th>
              <td className="px-3 break-words text-muted-foreground">
                {tender.buyer || 'Buyer not recorded'}
              </td>
              <td className="px-3 whitespace-nowrap text-muted-foreground">
                <time dateTime={tender.created_at}>
                  {new Date(tender.created_at).toLocaleDateString()}
                </time>
              </td>
              <td className="max-w-48 px-3 font-mono text-xs" title={tender.id}>
                <span className="block truncate">{tender.id}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
