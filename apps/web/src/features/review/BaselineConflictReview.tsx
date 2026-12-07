import type { MouseEvent } from 'react';
import { Button } from '@/components/ui/button';
import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';
import type { ExtractionArtifact, ExtractionRunResponse } from '@/features/documents/types';
import type { VerificationExecution } from '@/features/verification/types';
import { ConflictStatus } from './presentation';
import type { BaselineConflict, BaselineRequest, ConflictRecord } from './types';
import type { useConflictDecisions } from './useConflictDecisions';
import { artifactMatches, candidateName, candidateValue } from './utils';

export function BaselineConflictReview({
  pending,
  conflicts,
  executions,
  artifact,
  run,
  decisions,
  retryDisabled,
  onRetry,
  onInspect,
}: {
  pending: { request: BaselineRequest; conflicts: BaselineConflict[] };
  conflicts: { data?: ConflictRecord[] };
  executions: VerificationExecution[];
  artifact?: ExtractionArtifact;
  run?: ExtractionRunResponse;
  decisions: ReturnType<typeof useConflictDecisions>;
  retryDisabled: boolean;
  onRetry: (event: MouseEvent<HTMLButtonElement>) => void;
  onInspect?: (id: string, event: MouseEvent<HTMLButtonElement>) => void;
}) {
  const {
    conflictDrafts,
    setConflictDrafts,
    conflictPayloads,
    conflictPending,
    conflictMessages,
    conflictMessageKinds,
    conflictActions,
    saveConflict,
    discardConflict,
  } = decisions;
  return (
    <section className="space-y-4 rounded-lg border bg-card p-4">
      <h2 className="font-semibold">Baseline conflicts</h2>
      {pending.conflicts.map((conflict) => {
        const record = (conflicts.data ?? []).find((item) => item.id === conflict.identity);
        const storedReview = (
          conflictPayloads[conflict.identity] as
            | { review?: { action?: string; selected_input_id?: string; rationale?: string } }
            | undefined
        )?.review;
        const locked = !!storedReview;
        const draft = storedReview
          ? {
              action: storedReview.action ?? '',
              input: storedReview.selected_input_id,
              rationale: storedReview.rationale ?? '',
            }
          : (conflictDrafts[conflict.identity] ?? { action: '', rationale: '' });
        return (
          <article key={conflict.identity} className="space-y-3 border-t pt-3">
            <h3>{conflict.field_key}</h3>
            <p>
              <ConflictStatus status={record?.status ?? 'unknown'} />. Resolved does not mean
              accepted.
            </p>
            {['reject', 'defer'].includes(conflictActions[conflict.identity] ?? '') && (
              <p>
                {conflictActions[conflict.identity] === 'reject' ? 'Rejected' : 'Deferred'} in this
                session — this request cannot establish a baseline with it.
              </p>
            )}
            {conflict.inputs.map((input) => {
              const sourceExecution = executions.find((item) => item.id === input.verification_id);
              const clueMatches =
                !!artifact && !!sourceExecution && artifactMatches(sourceExecution, run);
              const candidatePath = `${input.candidate.collection}[${input.candidate.candidate_index}].evidence[${input.candidate.evidence_index ?? 'no evidence index'}]`;
              return (
                <div key={input.input_id} className="rounded-md bg-muted/40 p-3">
                  <p>{candidatePath}</p>
                  <p>Verification ID: {input.verification_id}</p>
                  <p>Decision ID: {input.decision_id}</p>
                  {clueMatches && candidateName(artifact!, input.candidate) && (
                    <p>{candidateName(artifact!, input.candidate)}</p>
                  )}
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={(event) => onInspect?.(input.verification_id, event)}
                  >
                    Inspect evidence
                  </Button>
                  {clueMatches && (
                    <p>
                      Extracted candidate value (unverified):{' '}
                      {candidateValue(artifact!, input.candidate)}
                    </p>
                  )}
                </div>
              );
            })}
            {isDemoMode() ? (
              <div className="rounded-md border border-dashed p-3 text-sm text-muted-foreground">
                Conflict decision fields are unavailable in the demo.
                <DemoRestrictedButton className="mt-2" size="sm" variant="outline">
                  Record conflict decision
                </DemoRestrictedButton>
              </div>
            ) : (
              <>
                <fieldset
                  className="space-y-2"
                  disabled={locked || conflictPending.includes(conflict.identity)}
                >
                  <legend>Conflict decision</legend>
                  {['accept', 'reject', 'defer'].map((action) => (
                    <label key={action} className="mr-3">
                      <input
                        type="radio"
                        name={`conflict-${conflict.identity}`}
                        checked={draft.action === action}
                        onChange={() =>
                          setConflictDrafts((old) => ({
                            ...old,
                            [conflict.identity]: { ...draft, action },
                          }))
                        }
                      />{' '}
                      {action}
                    </label>
                  ))}
                  {draft.action === 'accept' &&
                    conflict.inputs.map((input) => {
                      const sourceExecution = executions.find(
                        (item) => item.id === input.verification_id,
                      );
                      const clueMatches =
                        !!artifact && !!sourceExecution && artifactMatches(sourceExecution, run);
                      const name = clueMatches
                        ? candidateName(artifact!, input.candidate)
                        : undefined;
                      const value = clueMatches
                        ? candidateValue(artifact!, input.candidate)
                        : undefined;
                      const candidatePath = `${input.candidate.collection}[${input.candidate.candidate_index}].evidence[${input.candidate.evidence_index ?? 'no evidence index'}]`;
                      return (
                        <label key={input.input_id} className="block rounded-md border bg-card p-2">
                          <input
                            type="radio"
                            name={`winner-${conflict.identity}`}
                            checked={draft.input === input.input_id}
                            aria-label={`Accept ${candidatePath}; verification ${input.verification_id}${name ? `; ${name}` : ''}${value !== undefined ? `; Extracted candidate value (unverified): ${value}` : ''}`}
                            onChange={() =>
                              setConflictDrafts((old) => ({
                                ...old,
                                [conflict.identity]: { ...draft, input: input.input_id },
                              }))
                            }
                          />{' '}
                          Accept {candidatePath} · Verification ID: {input.verification_id}
                          {name && <> · {name}</>}
                          {value !== undefined && (
                            <> · Extracted candidate value (unverified): {value}</>
                          )}{' '}
                          <span className="text-muted-foreground">Input ID: {input.input_id}</span>
                        </label>
                      );
                    })}
                </fieldset>
                <label>
                  Rationale
                  <textarea
                    className="block min-h-16 w-full rounded-md border bg-card p-2"
                    value={draft.rationale}
                    disabled={locked || conflictPending.includes(conflict.identity)}
                    onChange={(event) =>
                      setConflictDrafts((old) => ({
                        ...old,
                        [conflict.identity]: { ...draft, rationale: event.target.value },
                      }))
                    }
                  />
                </label>
                <Button
                  disabled={
                    conflictPending.includes(conflict.identity) ||
                    !draft.action ||
                    !draft.rationale.trim() ||
                    (draft.action === 'accept' && !draft.input)
                  }
                  onClick={() => void saveConflict(conflict.identity)}
                >
                  {conflictPayloads[conflict.identity]
                    ? 'Retry conflict decision'
                    : 'Record conflict decision'}
                </Button>
                {locked && !conflictPending.includes(conflict.identity) && (
                  <Button variant="outline" onClick={() => discardConflict(conflict.identity)}>
                    Discard and edit
                  </Button>
                )}
                {conflictMessages[conflict.identity] && (
                  <p
                    role={
                      conflictMessageKinds[conflict.identity] === 'success' ? 'status' : 'alert'
                    }
                  >
                    {conflictMessages[conflict.identity]}
                  </p>
                )}
              </>
            )}
          </article>
        );
      })}
      <DemoRestrictedButton disabled={retryDisabled} onClick={onRetry}>
        Retry baseline with reviewed conflicts
      </DemoRestrictedButton>
      <p className="text-sm">
        Retry establishes the baseline only if every listed conflict has an accepted input. If one
        was rejected or deferred, the server refuses the retry; change the baseline selection to
        proceed.
      </p>
    </section>
  );
}
