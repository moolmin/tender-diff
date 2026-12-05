import type { State } from '@/features/review/types';
import { Button } from '@/components/ui/button';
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
      <p className="my-2 text-sm text-muted-foreground">
        Applied changes recorded between v{data.baseline_version} and v{data.target_version}; this
        is not a net difference or a complete amendment log. Coverage is unknown.
      </p>
      <div className="mt-4 space-y-4">
        {transitions.map(([toStateId, groupRows]) => {
          const toVersion = snapshots.find((state) => state.id === toStateId)?.version;
          const fromVersion = snapshots.find(
            (state) => state.id === groupRows[0].from_state_id,
          )?.version;
          return (
            <section key={toStateId}>
              <h4 className="mb-2 font-medium">
                {fromVersion === undefined || toVersion === undefined
                  ? 'Unknown snapshot transition'
                  : `v${fromVersion} → v${toVersion}`}
              </h4>
              <div className="overflow-x-auto rounded-md border">
                <table className="w-full min-w-[850px] text-left text-sm">
                  <thead className="border-b bg-muted/50">
                    <tr>
                      {[
                        'Requirement',
                        'Operation',
                        'Earlier value',
                        'Later value',
                        'Classification',
                        'Evidence',
                      ].map((x) => (
                        <th key={x} className="p-2">
                          {x}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y">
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
                          <th className="p-2">
                            {to?.name ?? from?.name ?? 'Unavailable'}
                            <span className="block font-mono text-xs break-all">
                              {e.requirement_id}
                            </span>
                          </th>
                          <td className="p-2">
                            {e.operation === 'add'
                              ? 'Added'
                              : e.operation === 'remove'
                                ? 'Removed'
                                : 'Updated'}
                          </td>
                          <td className="p-2">
                            {e.operation === 'add'
                              ? 'Not present'
                              : value(e.from_state_id, e.requirement_id)}
                          </td>
                          <td className="p-2">
                            {e.operation === 'remove'
                              ? 'Removed'
                              : value(e.to_state_id, e.requirement_id)}
                          </td>
                          <td className="p-2">{cls}</td>
                          <td className="p-2">
                            <Button
                              variant="outline"
                              size="sm"
                              aria-label={`Inspect evidence for ${to?.name ?? from?.name ?? e.requirement_id} (${e.operation === 'add' ? 'added' : e.operation === 'remove' ? 'removed' : 'updated'}, v${snapshots.find((s) => s.id === e.from_state_id)?.version ?? 'unknown'} → v${snapshots.find((s) => s.id === e.to_state_id)?.version ?? 'unknown'})`}
                              onClick={(ev) => onInspect(e.change_id, ev.currentTarget)}
                            >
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
