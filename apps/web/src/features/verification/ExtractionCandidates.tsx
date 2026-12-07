import { Button } from '@/components/ui/button';
import { clueCollections as collections, sameInputs } from './api';
import type { Candidate, ExtractionArtifact, ParseRunResponse } from '@/features/documents/types';
import type { Clue, VerificationExecution, VerificationInputs } from './types';

export function ExtractionCandidates({
  artifact,
  artifactError,
  busy,
  verifying,
  progress,
  unverified,
  historyRows,
  artifactMatches,
  inputsFor,
  selectedParse,
  onVerify,
  onLoadArtifact,
}: {
  artifact: ExtractionArtifact | undefined;
  artifactError: string;
  busy: boolean;
  verifying: boolean;
  progress: { done: number; total: number } | undefined;
  unverified: VerificationInputs[];
  historyRows: VerificationExecution[];
  artifactMatches: (item: VerificationExecution) => boolean;
  inputsFor: (clue: Clue) => VerificationInputs | undefined;
  selectedParse: ParseRunResponse | undefined;
  onVerify: (batch: VerificationInputs[]) => void;
  onLoadArtifact: () => void;
}) {
  return (
    <section className="space-y-3">
      <div className="flex items-center gap-3">
        <h2 className="font-semibold">Extraction candidates</h2>
        {/* Candidates are model output, not tender state; the tag says so without a dashed frame. */}
        <span className="rounded-sm bg-muted px-1.5 py-0.5 text-xs font-medium text-muted-foreground">
          Unverified
        </span>
        {artifact && (
          <Button
            className="ml-auto"
            size="sm"
            disabled={!unverified.length || busy || verifying}
            onClick={() => onVerify(unverified)}
          >
            {progress
              ? `Verifying ${progress.done + 1} of ${progress.total}…`
              : `Verify ${unverified.length} clues (unverified or earlier policy)`}
          </Button>
        )}
        <Button
          className={artifact ? undefined : 'ml-auto'}
          variant="outline"
          size="sm"
          disabled={busy}
          onClick={onLoadArtifact}
        >
          {artifact ? 'Reload extraction artifact' : 'Load candidates'}
        </Button>
      </div>
      {artifactError && <p role="alert">{artifactError}</p>}
      {!artifact && (
        <p className="text-sm text-muted-foreground">
          Load candidates to inspect model-suggested clues.
        </p>
      )}
      {artifact &&
        collections.map((collection) => {
          const rows = artifact.output[collection];
          if (!Array.isArray(rows)) return null;
          const visibleRows = rows
            .map((candidate, index) => ({ candidate, index }))
            .filter(
              ({ candidate }) =>
                candidate && 'evidence' in candidate && Array.isArray(candidate.evidence),
            );
          if (!visibleRows.length) return null;
          return (
            <section key={collection} className="rounded-lg border bg-card">
              <div className="flex items-baseline gap-2 px-4 py-2.5">
                <h3 className="font-mono text-xs font-medium">{collection}</h3>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {visibleRows.length}
                </span>
              </div>
              {visibleRows.map(({ candidate, index }) => (
                <div key={index} className="border-t border-border-subtle px-4 py-3">
                  <p className="font-medium">
                    {'name' in candidate
                      ? candidate.name
                      : (candidate.target_description ?? candidate.intent)}{' '}
                    · {candidate.category} ·{' '}
                    {'status' in candidate ? candidate.status : candidate.intent} ·{' '}
                    {'extracted_value' in candidate
                      ? (candidate.extracted_value ?? 'No value provided')
                      : (candidate.proposed_value ?? 'No value provided')}
                  </p>
                  {candidate.evidence.length === 0 && (
                    <p className="mt-2 text-sm">No evidence clue provided</p>
                  )}
                  {candidate.evidence.map((evidence, evidenceIndex) => {
                    const matching = historyRows.filter(
                      (item) =>
                        artifactMatches(item) &&
                        sameInputs(item.verification.inputs.candidate, {
                          collection,
                          candidate_index: index,
                          evidence_index: evidenceIndex,
                        }),
                    );
                    const inputs = inputsFor({
                      collection,
                      candidate: candidate as Candidate,
                      candidateIndex: index,
                      evidenceIndex,
                      quote: null,
                      page: null,
                    });
                    return (
                      <div key={evidenceIndex} className="mt-2 border-l-2 border-border pl-3">
                        <p className="text-xs font-medium text-muted-foreground">
                          Evidence clue {evidenceIndex}
                        </p>
                        <p className="mt-1 text-sm">
                          Model-suggested clue (not observed source text):{' '}
                          {evidence.quote ?? 'No quote provided'}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          Model-suggested page {evidence.page_number ?? 'unknown'}
                        </p>
                        <Button
                          className="mt-2"
                          variant="outline"
                          size="sm"
                          disabled={!inputs || busy || verifying}
                          onClick={() => {
                            if (inputs) onVerify([inputs]);
                          }}
                        >
                          Verify this clue
                        </Button>
                        {!selectedParse && (
                          <p className="mt-2 text-xs">Select a parse run before verification.</p>
                        )}
                        <p className="mt-2 text-xs text-muted-foreground">
                          {matching.length === 0
                            ? 'Not verified'
                            : `${matching.length} matching executions`}
                        </p>
                        {matching.map((item) => (
                          <span
                            key={item.id}
                            className="mr-2 font-mono text-xs text-muted-foreground"
                          >
                            {item.id}
                          </span>
                        ))}
                      </div>
                    );
                  })}
                </div>
              ))}
            </section>
          );
        })}
    </section>
  );
}
