import { Checkbox } from '@/components/ui/checkbox';
import { isDemoMode } from '@/components/demo/DemoRestricted';
import type { AmendmentApplication, AmendmentBlockers } from './types';

export function BlockingDecisions({
  blockers,
  application,
  appliedSupersededIds,
  executionId,
  ids,
  supersede,
  supersedeDisabled,
  blockerSetChanged,
  onSupersedeChange,
}: {
  blockers: AmendmentBlockers;
  application: AmendmentApplication | undefined;
  appliedSupersededIds: Set<string>;
  executionId: string;
  ids: string[];
  supersede: boolean;
  supersedeDisabled: boolean;
  blockerSetChanged: boolean;
  onSupersedeChange: (selected: boolean) => void;
}) {
  return (
    <div className="space-y-2">
      <p>
        {application?.status === 'applied'
          ? 'Recorded review decisions:'
          : 'Effective review decisions block application:'}
      </p>
      {(blockers.blocking_decisions ?? []).map((decision) => (
        <article key={decision.id} className="rounded-md border bg-card p-2">
          {appliedSupersededIds.has(decision.id) ? (
            <p>Superseded by the applied decision.</p>
          ) : application?.status === 'applied' ? (
            <p>Recorded review decision; not superseded by the applied decision.</p>
          ) : null}
          <p>Type: {decision.decision.decision}</p>
          <p>Rationale: {decision.decision.rationale}</p>
          <p>Decided at: {decision.decision.decided_at}</p>
          <p className="break-all">Decision ID: {decision.id}</p>
          <p className="break-all">Execution ID: {decision.verification_execution_id}</p>
          {decision.verification_execution_id !== executionId && (
            <p>Recorded on another execution with identical inputs.</p>
          )}
        </article>
      ))}
      {!isDemoMode() && application?.status !== 'applied' && (
        <label className="flex items-start gap-2">
          <Checkbox
            aria-label={`Supersede these ${ids.length} decisions for this application only; history is kept`}
            checked={supersede}
            disabled={supersedeDisabled}
            onCheckedChange={(checked) => onSupersedeChange(checked === true)}
          />
          <span>
            Supersede these {ids.length} decisions for this application only; history is kept
          </span>
        </label>
      )}
      {blockerSetChanged && <p role="alert">The blocker set changed and must be reviewed again.</p>}
    </div>
  );
}
