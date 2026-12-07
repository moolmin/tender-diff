import { CircleHelp } from 'lucide-react';
import { Button } from '@/components/ui/button';
import type { ExtractionArtifact } from '@/features/documents/types';
import { DecisionForm } from '@/features/review/DecisionForm';
import { DecisionHistory } from '@/features/review/DecisionHistory';
import type { ExecutionDecision, VerificationExecution } from './types';
import {
  asPresentation,
  humanJudgmentReasons,
  locationDescription,
  matchMethodLabel,
  policyPresentation,
  type Presentation,
  resolutionPresentation,
  semanticPresentation,
  sourceLimitationText,
  sourceMatchPresentation,
} from './status';

export function ExecutionPanel({
  tenderId,
  execution,
  parsedArtifact,
  artifact,
  decisions,
  decisionsLoading,
  decisionsError,
  onInspect,
}: {
  tenderId: string;
  execution: VerificationExecution;
  parsedArtifact?: import('@/features/documents/types').ParsedDocumentArtifact;
  artifact?: ExtractionArtifact;
  decisions: ExecutionDecision[];
  decisionsLoading: boolean;
  decisionsError: string;
  onInspect: (index: number, event: React.MouseEvent<HTMLButtonElement>) => void;
}) {
  const v = execution.verification;
  const locations = v.source_match.locations;
  return (
    <section
      className="space-y-4 rounded-md border bg-card p-4"
      aria-label={`Execution ${execution.id}`}
    >
      <h2 className="font-semibold">Verification outcome</h2>
      <p className="font-mono text-xs break-all">{execution.id}</p>
      <p className="text-sm">Verification does not accept the candidate or change tender state.</p>
      <div className="grid gap-4 sm:grid-cols-2">
        {[
          [
            'Evidence resolution',
            resolutionPresentation(v.resolution.status),
            v.resolution.diagnostic,
          ],
          [
            'Source match',
            sourceMatchPresentation(v.source_match.status),
            v.source_match.method
              ? matchMethodLabel(v.source_match.method, locations)
              : v.source_match.diagnostic,
          ],
          ['Semantic', semanticPresentation(v.semantic.status), v.semantic.diagnostic],
          [
            'Acceptance policy',
            policyPresentation(execution.policy.status),
            humanJudgmentReasons[execution.policy.reason] ?? execution.policy.reason,
          ],
        ].map(([label, presentation, diagnostic]) => (
          <div key={String(label)}>
            <h3 className="text-xs font-medium">{String(label)}</h3>
            {asPresentation(presentation as Presentation)}
            <p>{String(diagnostic ?? 'No diagnostic recorded')}</p>
            {label === 'Source match' &&
              (v.source_match.source_text_limitations ?? []).map((limitation) => (
                <p key={limitation} className="flex items-start gap-1.5">
                  <CircleHelp aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                  {sourceLimitationText(limitation)}
                </p>
              ))}
            {label === 'Semantic' && <p>Rule ID: {v.semantic.rule_id ?? 'Unknown'}</p>}
            {label === 'Acceptance policy' && (
              <p>Policy version: {execution.policy.verification_policy_version}</p>
            )}
          </div>
        ))}
      </div>
      <h3 className="font-medium">Matched locations</h3>
      {locations.length === 0 ? (
        <p>Location unknown — no verified page or offsets</p>
      ) : (
        <ul>
          {locations.map((loc, index) => (
            <li key={`${loc.parse_run_id}-${index}`}>
              Location {index + 1}: {locationDescription(loc, parsedArtifact)}
              <Button size="sm" variant="outline" onClick={(event) => onInspect(index, event)}>
                Inspect evidence
              </Button>
            </li>
          ))}
        </ul>
      )}
      <h3 className="font-medium">Recorded review decisions</h3>
      <DecisionHistory decisions={decisions} loading={decisionsLoading} error={decisionsError} />
      {!decisionsLoading && !decisionsError && (
        <DecisionForm
          key={execution.id}
          tenderId={tenderId}
          execution={execution}
          artifact={artifact}
        />
      )}
    </section>
  );
}
