import { Button } from '@/components/ui/button';
import { DemoRestrictedButton } from '@/components/demo/DemoRestricted';
import type { Candidate, ExtractionArtifact, ParseRunResponse } from '@/features/documents/types';
import { clueCollections as collections, sameInputs } from './api';
import type { Clue, VerificationInputs, VerificationResultsResponse } from './types';

export function ExtractionCandidates({
  artifact,
  artifactError,
  busy,
  verifying,
  resultRows,
  inputsFor,
  selectedParse,
  onVerify,
  onLoadArtifact,
}: {
  artifact: ExtractionArtifact | undefined;
  artifactError: string;
  busy: boolean;
  verifying: boolean;
  resultRows: VerificationResultsResponse['items'];
  inputsFor: (clue: Clue) => VerificationInputs | undefined;
  selectedParse: ParseRunResponse | undefined;
  onVerify: (batch: VerificationInputs[]) => void;
  onLoadArtifact: () => void;
}) {
  return (
    <section className="space-y-3">
      <div className="flex items-center gap-3">
        <h2 className="font-semibold">Extraction candidates</h2>
        {/* Extraction output is a suggestion, not tender state. */}
        <span className="rounded-sm bg-muted px-1.5 py-0.5 text-xs font-medium text-muted-foreground">
          Unverified
        </span>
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
                    const result = resultRows.find((item) =>
                      sameInputs(item.candidate, {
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
                        <DemoRestrictedButton
                          className="mt-2"
                          variant="outline"
                          size="sm"
                          disabled={!inputs || busy || verifying}
                          onClick={() => {
                            if (inputs) onVerify([inputs]);
                          }}
                        >
                          Verify this clue
                        </DemoRestrictedButton>
                        {!selectedParse && (
                          <p className="mt-2 text-xs">Select a parse run before verification.</p>
                        )}
                        <p className="mt-2 text-xs text-muted-foreground">
                          {result
                            ? `${result.current_state === 'current' ? 'Current' : result.current_state === 'unordered' ? 'Order unknown' : 'Not verified under the current policy'} · ${result.history.total} history ${result.history.total === 1 ? 'record' : 'records'} · ${result.reverification_eligible ? 'eligible for reverification' : 'not eligible for reverification'}`
                            : 'Current state is outside the loaded result page or active filters.'}
                        </p>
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
