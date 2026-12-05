import { useRef, useState, type ReactNode } from 'react';
import { Link } from '@tanstack/react-router';
import {
  ArrowUpDown,
  ChevronDown,
  ChevronRight,
  Circle,
  CircleCheck,
  CircleDashed,
  CircleDot,
  ListFilter,
  Search,
  Trash2,
  X,
  type LucideIcon,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { formatDate } from '@/components/workspace';
import { cn } from '@/lib/utils';
import type { TenderListItem, TenderStage } from '../types';

export const tenderSorts = { newest: 'Newest first', oldest: 'Oldest first', title: 'Title A–Z' };
export type TenderSort = keyof typeof tenderSorts;

/** Parses the URL's comma-separated status list into known stages, in display order. */
export const parseStatuses = (value: string | undefined): TenderStage[] => {
  const picked = new Set(value?.split(','));
  return (Object.keys(stages) as TenderStage[]).filter((stage) => picked.has(stage));
};

// Search, status filter, and sort run over the loaded pages only; the list contract has no
// server-side search or filtering.
export function visibleTenders(
  tenders: TenderListItem[],
  query: string,
  sort: TenderSort,
  statuses: TenderStage[] = [],
) {
  const needle = query.trim().toLocaleLowerCase();
  const matches = tenders.filter(
    (tender) =>
      (!statuses.length || statuses.includes(tender.stage)) &&
      (!needle ||
        `${tender.title}\n${tender.buyer ?? ''}\n${tender.solicitation_number ?? ''}`
          .toLocaleLowerCase()
          .includes(needle)),
  );
  // The API already returns newest first with a stable tie-breaker; keep that order untouched.
  if (sort === 'newest') return matches;
  return [...matches].sort((a, b) =>
    sort === 'oldest'
      ? a.created_at.localeCompare(b.created_at)
      : a.title.localeCompare(b.title, undefined, { numeric: true, sensitivity: 'base' }),
  );
}

// Stages describe workflow progress, not tender facts. Each stage has its own hue so the
// column scans at a glance; the icon and label always carry the meaning, so color is never
// the only signal.
const stageTones = {
  empty: 'bg-stage-empty-surface text-stage-empty',
  progress: 'bg-stage-progress-surface text-stage-progress',
  active: 'bg-stage-active-surface text-stage-active',
  attention: 'bg-stage-attention-surface font-medium text-stage-attention',
} as const;

const stages: Record<
  TenderStage,
  { label: string; icon: LucideIcon; tone: keyof typeof stageTones }
> = {
  no_documents: { label: 'No documents', icon: CircleDashed, tone: 'empty' },
  baseline_pending: { label: 'Baseline pending', icon: Circle, tone: 'progress' },
  open_issues: { label: 'Open issues', icon: CircleDot, tone: 'attention' },
  baseline_established: { label: 'Baseline established', icon: CircleCheck, tone: 'active' },
};

// Columns join as the workspace widens (the sidebar takes width from md), so the title
// always keeps most of the row. On phones the status moves under the buyer.
const rowGrid = cn(
  'grid grid-cols-[minmax(0,1fr)_1rem] gap-x-4',
  'sm:grid-cols-[minmax(0,1fr)_11rem_1rem]',
  'lg:grid-cols-[minmax(0,1fr)_11rem_6.5rem_1rem]',
  'xl:grid-cols-[minmax(0,1fr)_9rem_11rem_6.5rem_1rem]',
);

type TenderListProps = {
  tenders: TenderListItem[];
  query: string;
  sort: TenderSort;
  statuses: TenderStage[];
  partial: boolean;
  onQueryChange: (query: string) => void;
  onSortChange: (sort: TenderSort) => void;
  onStatusesChange: (statuses: TenderStage[]) => void;
};

export function TenderList({
  tenders,
  query,
  sort,
  statuses,
  partial,
  onQueryChange,
  onSortChange,
  onStatusesChange,
}: TenderListProps) {
  // Like a Notion filter, an added condition stays visible as a chip until it is removed,
  // even while no value is picked yet. Picked values live in the URL.
  const [filterAdded, setFilterAdded] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);
  const showFilter = filterAdded || statuses.length > 0;
  const rows = visibleTenders(tenders, query, sort, statuses);
  const noun = (count: number) => (count === 1 ? 'tender' : 'tenders');
  const filtered = !!query.trim() || statuses.length > 0;
  const statusNames = statuses.map((stage) => `“${stages[stage].label}”`).join(' or ');
  const removeFilter = () => {
    onStatusesChange([]);
    setFilterAdded(false);
    setFilterOpen(false);
  };
  const count = filtered
    ? `${rows.length} of ${tenders.length} ${partial ? 'loaded ' : ''}${noun(tenders.length)}`
    : `${tenders.length} ${noun(tenders.length)}${partial ? ' loaded' : ''}`;

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative w-full sm:w-80">
          <Search
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
          />
          <Input
            type="search"
            aria-label="Search tenders"
            placeholder="Search title, buyer, or solicitation no."
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Escape' && query) onQueryChange('');
            }}
            // The native clear control ignores the palette; a themed one replaces it.
            className="h-8 bg-card pr-8 pl-8 [&::-webkit-search-cancel-button]:appearance-none"
          />
          {query && (
            <Button
              variant="ghost"
              size="icon"
              aria-label="Clear search"
              onClick={() => onQueryChange('')}
              className="absolute top-1/2 right-1 size-6 -translate-y-1/2 text-muted-foreground"
            >
              <X aria-hidden="true" className="size-3.5" />
            </Button>
          )}
        </div>
        {/* View controls share one quiet style on the right; each turns primary while it
            changes the default view, so nothing stays highlighted without reason. */}
        <div className="ml-auto flex items-center gap-1">
          <p aria-live="polite" className="mr-2 text-xs text-muted-foreground tabular-nums">
            {count}
          </p>
          <Button
            variant="ghost"
            size="sm"
            aria-pressed={statuses.length > 0}
            onClick={() => {
              setFilterAdded(true);
              setFilterOpen(true);
            }}
            className={cn('h-8 gap-1.5 px-2', statuses.length > 0 && 'text-primary')}
          >
            <ListFilter aria-hidden="true" className="size-4" />
            Filter
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Sort: ${tenderSorts[sort]}`}
                className={cn('h-8 gap-1.5 px-2', sort !== 'newest' && 'text-primary')}
              >
                <ArrowUpDown aria-hidden="true" className="size-4" />
                {sort === 'newest' ? 'Sort' : tenderSorts[sort]}
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel>Sort by</DropdownMenuLabel>
              <DropdownMenuRadioGroup
                value={sort}
                onValueChange={(value) => onSortChange(value as TenderSort)}
              >
                {Object.entries(tenderSorts).map(([value, label]) => (
                  <DropdownMenuRadioItem key={value} value={value}>
                    {label}
                  </DropdownMenuRadioItem>
                ))}
              </DropdownMenuRadioGroup>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      {showFilter && (
        <div className="-mt-1 mb-4 flex flex-wrap items-center gap-2">
          <Popover open={filterOpen} onOpenChange={setFilterOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                className={cn(
                  'inline-flex h-7 max-w-full items-center gap-1 rounded-full border px-2.5 text-xs',
                  'transition-colors outline-none hover:bg-surface-hover focus-visible:ring-2 focus-visible:ring-ring',
                  statuses.length
                    ? 'border-primary/30 bg-accent text-accent-foreground'
                    : 'border-border text-foreground-secondary',
                )}
              >
                <span className="font-medium">Status{statuses.length > 0 && ':'}</span>
                {statuses.length > 0 && (
                  <span className="truncate">
                    {stages[statuses[0]].label}
                    {statuses.length > 1 && ` +${statuses.length - 1}`}
                  </span>
                )}
                <ChevronDown aria-hidden="true" className="size-3.5 shrink-0 opacity-70" />
              </button>
            </PopoverTrigger>
            <PopoverContent className="w-60 p-1">
              <div className="flex items-center justify-between py-1 pr-1 pl-2 text-xs text-muted-foreground">
                <span>
                  <span className="font-medium text-foreground-secondary">Status</span> is any of
                </span>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Remove status filter"
                  onClick={removeFilter}
                  className="size-6 text-muted-foreground"
                >
                  <Trash2 aria-hidden="true" className="size-3.5" />
                </Button>
              </div>
              <fieldset>
                <legend className="sr-only">Filter by status</legend>
                {(Object.keys(stages) as TenderStage[]).map((stage) => (
                  <label
                    key={stage}
                    className="flex h-8 cursor-pointer items-center gap-2 rounded-sm px-2 hover:bg-surface-hover has-focus-visible:bg-surface-hover"
                  >
                    <Checkbox
                      checked={statuses.includes(stage)}
                      onCheckedChange={(checked) =>
                        onStatusesChange(
                          checked
                            ? [...statuses, stage]
                            : statuses.filter((item) => item !== stage),
                        )
                      }
                    />
                    <StageLabel stage={stage} />
                  </label>
                ))}
              </fieldset>
            </PopoverContent>
          </Popover>
        </div>
      )}

      {rows.length ? (
        <>
          {/* Column labels name the metadata once instead of repeating it in every row. */}
          <div
            aria-hidden="true"
            className={cn(
              rowGrid,
              'hidden border-b border-border-subtle px-3 pb-2 text-xs font-medium text-muted-foreground sm:grid',
            )}
          >
            <span>Tender</span>
            <span className="hidden xl:block">Solicitation no.</span>
            <span>Status</span>
            <span className="hidden lg:block">Created</span>
          </div>
          <ul
            aria-label="Tenders"
            className="divide-y divide-border-subtle border-b border-border-subtle"
          >
            {rows.map((tender) => (
              <TenderRow key={tender.id} tender={tender} />
            ))}
          </ul>
        </>
      ) : (
        <section className="flex min-h-56 flex-col items-center justify-center rounded-lg border border-dashed px-6 py-10 text-center">
          <Search aria-hidden="true" className="mb-3 size-5 text-muted-foreground" />
          <h2 className="font-medium">No matching tenders</h2>
          <p className="mt-1 max-w-sm text-sm break-words text-muted-foreground">
            No {partial ? 'loaded ' : ''}tender
            {statuses.length > 0 && <> with status {statusNames}</>}
            {query.trim() && (
              <>
                {statuses.length ? ' and a' : ''} title, buyer, or solicitation number containing “
                {query.trim()}”
              </>
            )}
            .
          </p>
          <Button
            className="mt-4"
            variant="outline"
            size="sm"
            onClick={() => {
              onQueryChange('');
              removeFilter();
            }}
          >
            Clear filters
          </Button>
        </section>
      )}
    </>
  );
}

function TenderRow({ tender }: { tender: TenderListItem }) {
  return (
    <li
      className={cn(
        rowGrid,
        'group relative min-h-13 items-center px-3 py-2',
        'transition-colors hover:bg-surface-hover/60 has-focus-visible:bg-surface-hover/60',
      )}
    >
      <div className="min-w-0">
        <Link
          to="/tenders/$tenderId"
          params={{ tenderId: tender.id }}
          className={cn(
            'block text-sm leading-5 font-medium text-foreground focus-visible:outline-none',
            // The title link stretches over the row, so the whole row is one navigation target.
            'after:absolute after:inset-0 after:content-[""]',
            'focus-visible:after:rounded-sm focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset',
          )}
        >
          <TruncatedText className="break-words md:truncate">{tender.title}</TruncatedText>
        </Link>
        <span
          className={cn(
            'mt-0.5 block truncate text-xs leading-4',
            tender.buyer ? 'text-foreground-secondary' : 'text-muted-foreground',
          )}
        >
          {tender.buyer || 'Buyer not recorded'}
        </span>
      </div>
      <span className="hidden min-w-0 truncate font-mono text-xs text-foreground-secondary xl:block">
        {tender.solicitation_number ?? (
          <>
            <span aria-hidden="true" className="text-muted-foreground">
              —
            </span>
            <span className="sr-only">Solicitation number not recorded</span>
          </>
        )}
      </span>
      {/* One status element: on phones the grid places it under the buyer. */}
      <StageLabel
        stage={tender.stage}
        className="max-sm:col-start-1 max-sm:row-start-2 max-sm:mt-1.5"
      />
      <time
        dateTime={tender.created_at}
        className="hidden text-xs text-foreground-secondary tabular-nums lg:block"
      >
        {formatDate(tender.created_at)}
      </time>
      <ChevronRight
        aria-hidden="true"
        strokeWidth={1.75}
        className={cn(
          'size-4 text-muted-foreground/50 max-sm:col-start-2 max-sm:row-span-2 max-sm:row-start-1',
          'transition-[color,translate] group-hover:translate-x-0.5 group-hover:text-foreground-secondary motion-reduce:transition-none motion-reduce:group-hover:translate-x-0',
        )}
      />
    </li>
  );
}

function StageLabel({ stage, className }: { stage: TenderStage; className?: string }) {
  const item = stages[stage] ?? {
    label: 'Status unavailable',
    icon: CircleDashed,
    tone: 'empty',
  };
  const Icon = item.icon;
  return (
    <span
      className={cn(
        'inline-flex h-5 w-fit items-center gap-1 rounded-full px-2 text-xs whitespace-nowrap',
        stageTones[item.tone],
        className,
      )}
    >
      <Icon aria-hidden="true" strokeWidth={1.75} className="size-3.5 shrink-0" />
      {item.label}
    </span>
  );
}

/** Shows the full text in a tooltip only when it is actually cut off. */
function TruncatedText({ children, className }: { children: ReactNode; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <Tooltip
      delayDuration={500}
      open={open}
      onOpenChange={(next) =>
        setOpen(next && !!ref.current && ref.current.scrollWidth > ref.current.clientWidth)
      }
    >
      <TooltipTrigger asChild>
        {/* Raised above the stretched link overlay so it receives the hover; clicks still navigate. */}
        <span ref={ref} className={cn('relative z-10 block', className)}>
          {children}
        </span>
      </TooltipTrigger>
      <TooltipContent side="top" align="start" className="max-w-md">
        {children}
      </TooltipContent>
    </Tooltip>
  );
}
