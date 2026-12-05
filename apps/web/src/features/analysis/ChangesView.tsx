import type { State } from '@/features/review/types';
import { ArrowRightLeft, FileSearch, GitCommitVertical, Minus, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Identifier, Note } from '@/components/workspace';
import { cn } from '@/lib/utils';
import type { Analysis } from './types';

export function ChangesView({
  data,
  snapshots,
  onInspect,
}: {
  data: Analysis;
  snapshots: State[];
  onInspect: (id: string, b: HTMLButtonElement) => void;
}) {
  const events = data.applied_revision_events;
  const removals = data.findings.filter(
    (f) => f.operation === 'remove' && !events.some((e) => e.change_id === f.finding_id),
  );
  const rows = [
    ...events,
    ...removals.map((f) => ({ ...f, change_id: f.finding_id, evidence_ids: f.evidence_ids })),
  ];
  const grouped = new Map<string, typeof rows>();
  for (const row of rows) {
    const group = grouped.get(row.to_state_id) ?? [];
    group.push(row);
    grouped.set(row.to_state_id, group);
  }
  const transitions = [...grouped.entries()].sort((a, b) => {
    const av = snapshots.find((state) => state.id === a[0])?.version;
    const bv = snapshots.find((state) => state.id === b[0])?.version;
    return av === undefined ? (bv === undefined ? 0 : 1) : bv === undefined ? -1 : av - bv;
  });
  const find = (id: string) => data.findings.find((f) => f.finding_id === id);
  const value = (stateId: string, id: string) => {
    const r = snapshots.find((s) => s.id === stateId)?.requirements.find((x) => x.id === id);
    return r ? `${r.value.value} (${r.value.kind})` : 'Unavailable';
  };
  return (
    <section>
      <h3 className="font-semibold">{rows.length} recorded change rows</h3>
      <Note className="mt-1">
        Applied changes recorded between v{data.baseline_version} and v{data.target_version}; this
        is not a net difference or a complete amendment log. Coverage is unknown.
      </Note>
      <div className="mt-5 space-y-6">
        {transitions.map(([toStateId, groupRows]) => {
          const toVersion = snapshots.find((state) => state.id === toStateId)?.version;
          const fromVersion = snapshots.find(
            (state) => state.id === groupRows[0].from_state_id,
          )?.version;
          return (
            <section key={toStateId}>
              <h4 className="mb-2 flex items-center gap-2 font-medium tabular-nums">
                <GitCommitVertical aria-hidden="true" className="size-4 text-muted-foreground" />
                {fromVersion === undefined || toVersion === undefined
                  ? 'Unknown snapshot transition'
                  : `v${fromVersion} → v${toVersion}`}
              </h4>
              <div className="overflow-x-auto rounded-lg border bg-card">
                <table className="w-full min-w-[850px] table-fixed text-left text-sm">
                  <thead>
                    <tr>
                      {[
                        'Requirement',
                        'Operation',
                        'Earlier value',
                        'Later value',
                        'Classification',
                        'Evidence',
                      ].map((x) => (
                        <th key={x} className={columnWidths[x]}>
                          {x}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {groupRows.map((e) => {
                      const f = find(e.change_id);
                      const from = snapshots
                        .find((s) => s.id === e.from_state_id)
                        ?.requirements.find((r) => r.id === e.requirement_id);
                      const to = snapshots
                        .find((s) => s.id === e.to_state_id)
                        ?.requirements.find((r) => r.id === e.requirement_id);
                      const cls = f
                        ? e.operation === 'add' || e.operation === 'remove'
                          ? 'Not applicable (requirement added/removed)'
                          : `${f.semantic_status} · ${f.comparison_reason}`
                        : e.comparison_reason === 'metadata_only'
                          ? 'Metadata-only change — no canonical finding'
                          : e.comparison_reason === 'identical'
                            ? 'Stored value unchanged — no canonical finding'
                            : `No canonical finding returned${e.comparison_reason ? ` · ${e.comparison_reason}` : ''}`;
                      return (
                        <tr key={e.change_id}>
                          <th className="p-3 text-left align-top font-medium">
                            {to?.name ?? from?.name ?? 'Unavailable'}
                            <Identifier
                              value={e.requirement_id}
                              className="mt-0.5 block font-normal"
                            />
                          </th>
                          <td className="p-3 align-top">
                            <ChangeOperation operation={e.operation} />
                          </td>
                          <td
                            className={cn(
                              'p-3 align-top text-muted-foreground',
                              e.operation === 'update' && 'line-through decoration-foreground/30',
                            )}
                          >
                            {e.operation === 'add'
                              ? 'Not present'
                              : value(e.from_state_id, e.requirement_id)}
                          </td>
                          <td
                            className={cn(
                              'p-3 align-top',
                              e.operation === 'remove' ? 'text-muted-foreground' : 'font-medium',
                            )}
                          >
                            {e.operation === 'remove'
                              ? 'Removed'
                              : value(e.to_state_id, e.requirement_id)}
                          </td>
                          <td className="p-3 align-top text-xs text-foreground-secondary">{cls}</td>
                          <td className="p-2 text-right align-top">
                            <Button
                              variant="ghost"
                              size="sm"
                              className="text-foreground-secondary hover:text-foreground"
                              aria-label={`Inspect evidence for ${to?.name ?? from?.name ?? e.requirement_id} (${e.operation === 'add' ? 'added' : e.operation === 'remove' ? 'removed' : 'updated'}, v${snapshots.find((s) => s.id === e.from_state_id)?.version ?? 'unknown'} → v${snapshots.find((s) => s.id === e.to_state_id)?.version ?? 'unknown'})`}
                              onClick={(ev) => onInspect(e.change_id, ev.currentTarget)}
                            >
                              <FileSearch aria-hidden="true" className="size-4" />
                              Inspect evidence
                            </Button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          );
        })}
      </div>
    </section>
  );
}

const operations = {
  add: { label: 'Added', icon: Plus, className: 'bg-change-added-surface text-change-added' },
  remove: {
    label: 'Removed',
    icon: Minus,
    className: 'bg-change-removed-surface text-change-removed',
  },
  update: {
    label: 'Updated',
    icon: ArrowRightLeft,
    className: 'bg-change-modified-surface text-change-modified',
  },
};

// Change type is carried by the label and icon; color only reinforces it.
function ChangeOperation({ operation }: { operation: string }) {
  const item =
    operation === 'add'
      ? operations.add
      : operation === 'remove'
        ? operations.remove
        : operations.update;
  const Icon = item.icon;
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-xs font-medium',
        item.className,
      )}
    >
      <Icon aria-hidden="true" className="size-3" />
      {item.label}
    </span>
  );
}

// Fixed widths keep columns aligned across the per-transition tables.
const columnWidths: Record<string, string> = {
  Requirement: 'w-[24%]',
  Operation: 'w-28',
  'Earlier value': 'w-[17%]',
  'Later value': 'w-[17%]',
  Classification: '',
  Evidence: 'w-40',
};
