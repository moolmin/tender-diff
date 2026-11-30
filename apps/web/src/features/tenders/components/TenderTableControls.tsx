import {
  ArrowDownUp,
  ChevronDown,
  CircleHelp,
  FileDiff,
  Filter,
  Search,
  ShieldCheck,
  Clock3,
  X,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Input } from '@/components/ui/input';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { cn } from '@/lib/utils';
import {
  emptyFilters,
  type Filters,
  type SortDirection,
  type SortState,
  type View,
  views,
} from '../model/tableModel';

type Props = {
  view: View;
  onViewChange: (view: View) => void;
  counts: Record<View, number>;
  search: string;
  onSearchChange: (search: string) => void;
  filters: Filters;
  onFiltersChange: (filters: Filters) => void;
  sort: SortState;
  onSortChange: (sort: SortState) => void;
  direction: SortDirection;
  onDirectionChange: (direction: SortDirection) => void;
};

const filterOptions: { key: keyof Filters; label: string; options: string[] }[] = [
  { key: 'reviewStatus', label: 'Human review', options: ['Needs review', 'Unknown'] },
  { key: 'evidenceStatus', label: 'Evidence', options: ['Source checked', 'Conflict', 'Unknown'] },
  { key: 'trackingStatus', label: 'Tracking', options: ['Monitoring', 'Unknown'] },
  { key: 'amendments', label: 'Amendments', options: ['Has amendments', 'No amendments'] },
];
const filterIcons = {
  reviewStatus: CircleHelp,
  evidenceStatus: ShieldCheck,
  trackingStatus: Clock3,
  amendments: FileDiff,
};

export function TenderTableControls({
  view,
  onViewChange,
  counts,
  search,
  onSearchChange,
  filters,
  onFiltersChange,
  sort,
  onSortChange,
  direction,
  onDirectionChange,
}: Props) {
  const activeFilters = Object.entries(filters).filter(([, value]) => value) as [
    keyof Filters,
    string,
  ][];
  const updateFilter = (key: keyof Filters, value: string) =>
    onFiltersChange({ ...filters, [key]: value });

  return (
    <div className="px-4 pt-3">
      <div role="tablist" aria-label="Tender views" className="flex gap-5 overflow-x-auto border-b">
        {views.map((item) => (
          <button
            key={item}
            type="button"
            role="tab"
            aria-selected={view === item}
            onClick={() => onViewChange(item)}
            className={cn(
              'relative -mb-px flex h-10 shrink-0 items-center gap-2 border-b-2 px-0.5 text-[13px] transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
              view === item
                ? 'border-primary font-medium text-foreground'
                : 'border-transparent text-muted-foreground hover:text-foreground',
            )}
          >
            {item}
            <span
              className={cn(
                'font-mono text-xs tabular-nums',
                view === item ? 'text-accent-foreground' : 'text-muted-foreground',
              )}
            >
              {counts[item]}
            </span>
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2 py-3">
        <label className="relative min-w-44 flex-1 sm:max-w-xs">
          <Search
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
          />
          <Input
            aria-label="Search tenders"
            placeholder="Search tenders"
            value={search}
            onChange={(event) => onSearchChange(event.target.value)}
            className="h-9 pl-9"
          />
          {search && (
            <button
              type="button"
              aria-label="Clear search"
              onClick={() => onSearchChange('')}
              className="absolute top-1/2 right-2 -translate-y-1/2 rounded-sm text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <X className="size-3.5" />
            </button>
          )}
        </label>

        <Popover>
          <PopoverTrigger asChild>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className={cn(
                'h-9 gap-2 px-3',
                activeFilters.length > 0 && 'border-primary/30 bg-accent/50 text-accent-foreground',
              )}
            >
              <Filter aria-hidden="true" className="size-3.5" />
              Filter
              {activeFilters.length > 0 && (
                <span className="rounded-sm bg-accent px-1.5 text-xs text-accent-foreground">
                  {activeFilters.length}
                </span>
              )}
              <ChevronDown aria-hidden="true" className="size-3.5 text-muted-foreground" />
            </Button>
          </PopoverTrigger>
          <PopoverContent aria-label="Filter tenders" className="w-[min(24rem,calc(100vw-1.5rem))]">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-sm font-medium">Filter tenders</span>
              {activeFilters.length > 0 && (
                <button
                  type="button"
                  onClick={() => onFiltersChange(emptyFilters)}
                  className="text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                >
                  Clear all
                </button>
              )}
            </div>
            <div className="space-y-1">
              {filterOptions.map(({ key, label, options }) => {
                const Icon = filterIcons[key];
                return (
                  <div
                    key={key}
                    className="grid grid-cols-[minmax(7rem,1fr)_minmax(9rem,1.25fr)] items-center gap-2 rounded-sm px-1 py-1 hover:bg-muted/40"
                  >
                    <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                      <span className="flex size-6 items-center justify-center rounded-sm border bg-background">
                        <Icon aria-hidden="true" className="size-3.5" />
                      </span>
                      {label}
                    </span>
                    <Select
                      value={filters[key] || 'any'}
                      onValueChange={(value) => updateFilter(key, value === 'any' ? '' : value)}
                    >
                      <SelectTrigger aria-label={`${label} filter`} className="h-8 px-2 text-xs">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent align="end">
                        <SelectItem value="any">Any</SelectItem>
                        {options.map((option) => (
                          <SelectItem
                            key={option}
                            value={
                              key === 'amendments'
                                ? option === 'Has amendments'
                                  ? 'true'
                                  : 'false'
                                : option
                            }
                          >
                            {option}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                );
              })}
            </div>
          </PopoverContent>
        </Popover>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button type="button" variant="outline" size="sm" className="h-9 gap-2 px-3">
              <ArrowDownUp aria-hidden="true" className="size-3.5" />
              <span>Sort</span>
              <ChevronDown aria-hidden="true" className="size-3.5 text-muted-foreground" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-52">
            <DropdownMenuLabel>Sort by</DropdownMenuLabel>
            <DropdownMenuRadioGroup
              value={sort}
              onValueChange={(value) => onSortChange(value as SortState)}
            >
              <DropdownMenuRadioItem value="default">Default order</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="title">Name</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="deadline">Deadline</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="value">Est. value</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="changes">Amendments</DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
            {sort !== 'default' && (
              <>
                <div className="my-1 h-px bg-border" />
                <DropdownMenuLabel>Direction</DropdownMenuLabel>
                <DropdownMenuRadioGroup
                  value={direction}
                  onValueChange={(value) => onDirectionChange(value as SortDirection)}
                >
                  <DropdownMenuRadioItem value="asc">
                    {directionLabel(sort, 'asc')}
                  </DropdownMenuRadioItem>
                  <DropdownMenuRadioItem value="desc">
                    {directionLabel(sort, 'desc')}
                  </DropdownMenuRadioItem>
                </DropdownMenuRadioGroup>
              </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {activeFilters.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 pb-3">
          {activeFilters.map(([key, value]) => {
            const label = filterOptions.find((item) => item.key === key)?.label;
            const shown =
              key === 'amendments'
                ? value === 'true'
                  ? 'Has amendments'
                  : 'No amendments'
                : value;
            return (
              <span
                key={key}
                className="inline-flex h-7 items-center gap-1.5 rounded-md border bg-muted/50 px-2 text-xs text-muted-foreground"
              >
                {label}: <span className="text-foreground">{shown}</span>
                <button
                  type="button"
                  aria-label={`Remove ${label} filter`}
                  onClick={() => updateFilter(key, '')}
                  className="rounded-sm hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <X className="size-3" />
                </button>
              </span>
            );
          })}
          <button
            type="button"
            onClick={() => onFiltersChange(emptyFilters)}
            className="px-1 text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring"
          >
            Clear all
          </button>
        </div>
      )}
    </div>
  );
}

function directionLabel(sort: Exclude<SortState, 'default'>, direction: SortDirection) {
  if (sort === 'title') return direction === 'asc' ? 'A to Z' : 'Z to A';
  if (sort === 'deadline') return direction === 'asc' ? 'Earliest first' : 'Latest first';
  if (sort === 'value') return direction === 'asc' ? 'Lowest first' : 'Highest first';
  return direction === 'asc' ? 'Fewest first' : 'Most first';
}
