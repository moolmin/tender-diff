import { CircleCheck, CircleHelp, Clock3, TriangleAlert } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { PreviewTender } from '../model/tableModel';

const reviewPresentation = {
  'Needs review': { icon: CircleHelp, className: 'text-verification-review' },
  Unknown: { icon: CircleHelp, className: 'text-muted-foreground' },
} as const;
const evidencePresentation = {
  'Source checked': { icon: CircleCheck, className: 'text-muted-foreground' },
  Unknown: { icon: CircleHelp, className: 'text-muted-foreground' },
  Conflict: { icon: TriangleAlert, className: 'text-verification-conflict' },
} as const;
const trackingPresentation = {
  Monitoring: { icon: Clock3, className: 'text-muted-foreground' },
  Unknown: { icon: CircleHelp, className: 'text-muted-foreground' },
} as const;

export function TenderPreviewRows({ tenders }: { tenders: readonly PreviewTender[] }) {
  return (
    <tbody className="divide-y divide-border/70">
      {tenders.map((tender) => {
        const statuses = [
          reviewPresentation[tender.reviewStatus],
          evidencePresentation[tender.evidenceStatus],
          trackingPresentation[tender.trackingStatus],
        ];
        return (
          <tr
            key={tender.id}
            className="h-16 transition-colors focus-within:bg-muted/30 hover:bg-muted/30"
          >
            <td className="px-4 py-2.5">
              <div className="min-w-0">
                <div className="line-clamp-2 leading-5 font-medium" title={tender.title}>
                  {tender.title}
                </div>
                <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
                  <span className="shrink-0 font-mono">{tender.id}</span>
                  <span aria-hidden="true">·</span>
                  <span className="min-w-0 truncate" title={tender.authority}>
                    {tender.authority}
                  </span>
                </div>
              </div>
            </td>
            <td className="px-3 text-right whitespace-nowrap text-muted-foreground tabular-nums">
              {tender.deadline}
            </td>
            <td className="px-3 text-right font-mono text-[13px] whitespace-nowrap tabular-nums">
              {tender.value}
            </td>
            <td className="px-3 text-right whitespace-nowrap text-muted-foreground tabular-nums">
              {tender.changes}
            </td>
            {statuses.map(({ icon: Icon, className }, index) => (
              <td key={index} className="px-3 whitespace-nowrap">
                <span className={cn('inline-flex items-center gap-1.5 text-xs', className)}>
                  <Icon aria-hidden="true" className="size-3.5 shrink-0" />
                  {[tender.reviewStatus, tender.evidenceStatus, tender.trackingStatus][index]}
                </span>
              </td>
            ))}
          </tr>
        );
      })}
    </tbody>
  );
}
