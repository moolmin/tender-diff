import { useMemo, useState } from 'react';
import { Search } from 'lucide-react';
import { TenderPreviewRows } from './TenderPreviewRows';
import { TenderTableControls } from './TenderTableControls';
import { previewTenders } from '../data/previewTenders';
import {
  emptyFilters,
  getViewCounts,
  getVisibleTenders,
  type Filters,
  type SortDirection,
  type SortState,
  type View,
} from '../model/tableModel';

export function TenderPreviewTable() {
  const [view, setView] = useState<View>('All tenders');
  const [search, setSearch] = useState('');
  const [filters, setFilters] = useState<Filters>(emptyFilters);
  const [sort, setSort] = useState<SortState>('default');
  const [direction, setDirection] = useState<SortDirection>('asc');
  const counts = useMemo(() => getViewCounts(previewTenders), []);
  const results = useMemo(
    () => getVisibleTenders(previewTenders, { view, search, filters, sort, direction }),
    [view, search, filters, sort, direction],
  );

  return (
    <section
      aria-label="Development fixture preview"
      className="overflow-hidden rounded-lg border bg-card"
    >
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 border-b px-4 py-2.5 text-xs">
        <span className="font-medium text-foreground">Development preview</span>
        <span className="text-muted-foreground">Fictional sample data for layout review</span>
      </div>
      <TenderTableControls
        view={view}
        onViewChange={setView}
        counts={counts}
        search={search}
        onSearchChange={setSearch}
        filters={filters}
        onFiltersChange={setFilters}
        sort={sort}
        onSortChange={setSort}
        direction={direction}
        onDirectionChange={setDirection}
      />
      <div className="overflow-x-auto">
        <table className="w-full min-w-280 table-fixed border-collapse text-left text-sm">
          <thead className="bg-muted/50 text-xs font-medium text-muted-foreground">
            <tr className="h-10 border-y">
              <th scope="col" className="w-[32%] px-4 font-medium whitespace-nowrap">
                Tender
              </th>
              <th scope="col" className="px-3 text-right font-medium whitespace-nowrap">
                Deadline
              </th>
              <th scope="col" className="px-3 text-right font-medium whitespace-nowrap">
                Est. value
              </th>
              <th scope="col" className="px-3 text-right font-medium whitespace-nowrap">
                Amendments
              </th>
              <th scope="col" className="px-3 font-medium whitespace-nowrap">
                Human review
              </th>
              <th scope="col" className="px-3 font-medium whitespace-nowrap">
                Evidence
              </th>
              <th scope="col" className="px-3 font-medium whitespace-nowrap">
                Tracking
              </th>
            </tr>
          </thead>
          <TenderPreviewRows tenders={results} />
        </table>
        {results.length === 0 && (
          <div className="flex min-h-36 flex-col items-center justify-center px-4 text-center">
            <span className="flex size-9 items-center justify-center rounded-md bg-muted text-muted-foreground">
              <Search aria-hidden="true" className="size-4" />
            </span>
            <h2 className="mt-3 text-sm font-medium">No tenders match</h2>
            <p className="mt-1 text-xs text-muted-foreground">
              Try a different search or clear the active filters.
            </p>
            <button
              type="button"
              onClick={() => {
                setSearch('');
                setFilters(emptyFilters);
                setView('All tenders');
              }}
              className="mt-2 text-xs font-medium text-accent-foreground underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring"
            >
              Clear search and filters
            </button>
          </div>
        )}
      </div>
      <div className="border-t px-4 py-2.5 text-xs text-muted-foreground">
        Showing <span className="font-mono text-foreground tabular-nums">{results.length}</span> of{' '}
        <span className="font-mono text-foreground tabular-nums">{previewTenders.length}</span>{' '}
        fictional tenders
      </div>
    </section>
  );
}
