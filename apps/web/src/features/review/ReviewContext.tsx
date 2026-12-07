import { ConflictStatus } from './presentation';
import type { useCoverage, useIssues } from './api';
import type { ConflictRecord } from './types';
import { snapshotPaths } from './utils';
import { apiErrorMessage } from '@/lib/api/client';

export function ReviewContext({
  baselineConflicts,
  issues,
  coverage,
}: {
  baselineConflicts: ConflictRecord[];
  issues: ReturnType<typeof useIssues>;
  coverage: ReturnType<typeof useCoverage>;
}) {
  return (
    // Secondary context: columns under one rule, so only actionable units stay boxed.
    <div className="grid grid-cols-1 gap-x-10 gap-y-6 border-t pt-6 lg:grid-cols-3">
      <section className="min-w-0 space-y-2">
        <h2 className="font-semibold">Other baseline conflicts</h2>
        {baselineConflicts.length ? (
          <ul className="space-y-2 text-sm">
            {baselineConflicts.map((item) => (
              <li key={item.id} className="wrap-break-word">
                {String(item.snapshot.field_key ?? '')} · <ConflictStatus status={item.status} /> ·{' '}
                {snapshotPaths(item)}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No other baseline conflicts recorded.</p>
        )}
      </section>
      <section className="min-w-0 space-y-2">
        <h2 className="font-semibold">Unresolved review issues</h2>
        {issues.isError ? (
          <p role="alert" className="text-sm">
            {apiErrorMessage(issues.error, 'Review issues could not be loaded.')}
          </p>
        ) : (issues.data ?? []).length === 0 ? (
          <p className="text-sm text-muted-foreground">No unresolved review issues recorded</p>
        ) : (
          <ul className="divide-y divide-border-subtle text-sm">
            {issues.data!.map((item) => (
              <li key={item.id} className="space-y-0.5 py-2.5 first:pt-0">
                <p className="font-mono text-xs text-muted-foreground">{item.kind}</p>
                <p>{item.description}</p>
                <p className="text-xs break-all text-muted-foreground">
                  Source documents: {item.source_document_ids.join(', ')}
                </p>
                <p className="text-xs text-muted-foreground">
                  Evidence IDs: {item.evidence_ids.length}
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="min-w-0 space-y-2">
        <h2 className="font-semibold">Document coverage</h2>
        {coverage.isError ? (
          <p role="alert" className="text-sm">
            {apiErrorMessage(coverage.error, 'Coverage could not be loaded.')}
          </p>
        ) : (
          <ul className="space-y-1.5 text-sm">
            {(coverage.data ?? []).map((item) => (
              <li
                key={item.source_document_id}
                className="wrap-break-word text-foreground-secondary"
              >
                Coverage unknown · {item.source_document_id} · {item.reason}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
