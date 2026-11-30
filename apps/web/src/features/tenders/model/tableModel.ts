import { previewTenders } from '../data/previewTenders';

export type PreviewTender = (typeof previewTenders)[number];
export type View = 'All tenders' | 'Needs review' | 'Evidence conflicts' | 'Monitoring';
export type SortState = 'default' | 'title' | 'deadline' | 'value' | 'changes';
export type SortDirection = 'asc' | 'desc';
export type Filters = {
  reviewStatus: string;
  evidenceStatus: string;
  trackingStatus: string;
  amendments: string;
};

export const views: View[] = ['All tenders', 'Needs review', 'Evidence conflicts', 'Monitoring'];
export const emptyFilters: Filters = {
  reviewStatus: '',
  evidenceStatus: '',
  trackingStatus: '',
  amendments: '',
};

export function hasAmendments(tender: PreviewTender) {
  return tender.changes !== 'No changes';
}

function compareTenders(a: PreviewTender, b: PreviewTender, sort: Exclude<SortState, 'default'>) {
  if (sort === 'deadline') return Date.parse(a.deadline) - Date.parse(b.deadline);
  if (sort === 'value') {
    const amount = (value: string) =>
      Number(value.replace(/[₩,]/g, '').match(/[\d.]+/)?.[0] ?? 0) *
      (value.endsWith('B') ? 1_000_000_000 : value.endsWith('M') ? 1_000_000 : 1);
    return amount(a.value) - amount(b.value);
  }
  if (sort === 'changes') {
    const count = (tender: PreviewTender) => Number(tender.changes.match(/\d+/)?.[0] ?? 0);
    return count(a) - count(b);
  }
  return a.title.localeCompare(b.title);
}

export function matchesView(tender: PreviewTender, view: View) {
  if (view === 'Needs review') return tender.reviewStatus === 'Needs review';
  if (view === 'Evidence conflicts') return tender.evidenceStatus === 'Conflict';
  if (view === 'Monitoring') return tender.trackingStatus === 'Monitoring';
  return true;
}

type Query = {
  view: View;
  search: string;
  filters: Filters;
  sort: SortState;
  direction: SortDirection;
};

export function getVisibleTenders(tenders: readonly PreviewTender[], query: Query) {
  const search = query.search.trim().toLocaleLowerCase();
  const filtered = tenders.filter(
    (tender) =>
      matchesView(tender, query.view) &&
      (!search ||
        [tender.title, tender.id, tender.authority, tender.deadline].some((value) =>
          value.toLocaleLowerCase().includes(search),
        )) &&
      (!query.filters.reviewStatus || tender.reviewStatus === query.filters.reviewStatus) &&
      (!query.filters.evidenceStatus || tender.evidenceStatus === query.filters.evidenceStatus) &&
      (!query.filters.trackingStatus || tender.trackingStatus === query.filters.trackingStatus) &&
      (!query.filters.amendments || String(hasAmendments(tender)) === query.filters.amendments),
  );
  if (query.sort === 'default') return filtered;
  const sort = query.sort;
  return [...filtered].sort(
    (a, b) => compareTenders(a, b, sort) * (query.direction === 'asc' ? 1 : -1),
  );
}

export function getViewCounts(tenders: readonly PreviewTender[]) {
  return Object.fromEntries(
    views.map((view) => [view, tenders.filter((tender) => matchesView(tender, view)).length]),
  ) as Record<View, number>;
}
