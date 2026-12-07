import { Note } from '@/components/workspace';
import type { Candidate, ExtractionArtifact, ExtractionRunResponse, Proposal } from './types';

export function CandidatePanel({
  artifact,
  run,
}: {
  artifact: ExtractionArtifact;
  run: ExtractionRunResponse;
}) {
  const candidates: (Candidate | Proposal)[] =
    artifact.output.document_kind === 'amendment'
      ? [...(artifact.output.proposals ?? []), ...(artifact.output.instructions ?? [])]
      : [...(artifact.output.metadata ?? []), ...(artifact.output.requirements ?? [])];
  return (
    <section className="mt-4 rounded-lg border bg-card">
      <div className="border-b px-4 py-3">
        <h4 className="flex flex-wrap items-center gap-2 font-semibold">
          Extracted candidates — unverified
        </h4>
        <p className="mt-0.5 font-mono text-xs text-muted-foreground">
          Run {run.id} · {run.started_at}
        </p>
        <Note className="mt-2">
          These candidates are not verified, not reviewed, and are not tender state.
        </Note>
      </div>
      <ul className="divide-y divide-border-subtle">
        {candidates.map((candidate, index) => (
          <li key={`${candidate.category}-${index}`} className="px-4 py-3 text-sm">
            <p className="font-medium">
              {'name' in candidate
                ? candidate.name
                : (candidate.target_description ?? candidate.category)}
            </p>
            <p className="mt-0.5 font-mono text-xs text-muted-foreground">
              {candidate.category} · {'status' in candidate ? candidate.status : candidate.intent}
            </p>
            {'extracted_value' in candidate && candidate.extracted_value !== null && (
              <p className="mt-2">
                Value: <span className="font-mono">{candidate.extracted_value}</span>
              </p>
            )}
            {'previous_value' in candidate && candidate.previous_value !== null && (
              <p className="mt-2">
                Previous: <span className="font-mono">{candidate.previous_value}</span>
              </p>
            )}
            {'proposed_value' in candidate && candidate.proposed_value !== null && (
              <p className="mt-1">
                Proposed: <span className="font-mono">{candidate.proposed_value}</span>
              </p>
            )}
            {candidate.issue && <p className="mt-2">Issue: {candidate.issue}</p>}
            {candidate.evidence.map((evidence, evidenceIndex) => (
              <p key={evidenceIndex} className="mt-2 text-xs leading-5 text-muted-foreground">
                {evidence.page_number ? `Page ${evidence.page_number}` : 'Source clue'}
                {evidence.quote ? ` · “${evidence.quote}”` : ''}
              </p>
            ))}
          </li>
        ))}
      </ul>
      {candidates.length === 0 && (
        <p className="px-4 py-3 text-sm text-muted-foreground">
          No candidate details were returned.
        </p>
      )}
    </section>
  );
}
