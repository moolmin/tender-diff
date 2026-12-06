import type { ReactNode } from 'react';
import { Info } from 'lucide-react';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';

type PageHeaderProps = {
  title: string;
  /** Page context shown on demand from an info icon beside the title. */
  description?: string;
  actions?: ReactNode;
};

export function PageHeader({ title, description, actions }: PageHeaderProps) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
      {/* The title row matches the 36px action height so both share one center line. The info
          trigger sits outside the heading so the heading's accessible name stays the title. */}
      <div className="flex min-h-9 min-w-0 items-center gap-2">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description && (
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                aria-label={`About ${title}`}
                className={cn(
                  'rounded-sm',
                  'cursor-help text-muted-foreground transition-colors',
                  'hover:text-foreground-secondary focus-visible:text-foreground-secondary',
                  'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                )}
              >
                <Info aria-hidden="true" className="size-4" />
              </button>
            </TooltipTrigger>
            <TooltipContent side="bottom" align="start" className="max-w-xs text-pretty">
              {description}
            </TooltipContent>
          </Tooltip>
        )}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}
