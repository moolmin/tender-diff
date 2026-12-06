import { CheckCircle2, CircleAlert, CircleDashed, CircleHelp, CircleX } from 'lucide-react';
import { cn } from '@/lib/utils';

export function StatusBadge({ value }: { value: string }) {
  const labels: Record<string, string> = {
    completed: 'Completed',
    partial: 'Partial',
    failed: 'Failed',
    unavailable: 'Unavailable',
    unknown: 'Unknown status',
  };
  const Icon =
    (
      {
        completed: CheckCircle2,
        partial: CircleAlert,
        failed: CircleX,
        unavailable: CircleDashed,
      } as Record<string, typeof CircleHelp>
    )[value] ?? CircleHelp;
  const tone =
    {
      completed: 'border-status-connected/20 bg-status-connected/8 text-status-connected',
      partial: 'border-status-pending/25 bg-status-pending/10 text-status-pending',
      failed: 'border-status-unavailable/25 bg-status-unavailable/8 text-status-unavailable',
      unavailable: 'border-border bg-muted text-status-unknown',
    }[value] ?? 'border-border bg-muted text-status-unknown';
  return (
    <span
      className={cn(
        'inline-flex w-max min-w-max flex-nowrap items-center gap-1.5 whitespace-nowrap',
        'rounded-md border px-2 py-0.5 text-xs font-medium',
        tone,
      )}
    >
      <Icon aria-hidden="true" className="size-3.5 shrink-0" strokeWidth={2.25} />
      {labels[value] ?? labels.unknown}
    </span>
  );
}
