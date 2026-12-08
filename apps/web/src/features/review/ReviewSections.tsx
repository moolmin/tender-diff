import { useMutation, useQueries, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { ApiError } from '@/lib/api/client';
import { Button } from '@/components/ui/button';
import type {
  DocumentResponse,
  ExtractionArtifact,
  ExtractionRunResponse,
} from '@/features/documents/types';
import type { VerificationExecution } from '@/features/verification/types';
import {
  establishBaseline,
  getEffectiveDecision,
  getReviewDecisions,
  reviewKeys,
  useConflicts,
  useCoverage,
  useIssues,
  useTenderState,
} from './api';
import type { BaselineConflict, BaselineRequest } from './types';
import { BaselineConfirmDialog } from './BaselineConfirmDialog';
import { BaselineConflictReview } from './BaselineConflictReview';
import { ReviewContext } from './ReviewContext';
import { useConflictDecisions } from './useConflictDecisions';
import { artifactMatches, candidateName } from './utils';
import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';
import { apiErrorMessage } from '@/lib/api/client';

function useBaselineDecisionQueries(tenderId: string, executions: VerificationExecution[]) {
  return useQueries({
    queries: executions.map((item) => ({
      queryKey: reviewKeys.decisions(tenderId, item.id),
      queryFn: () => getReviewDecisions(tenderId, item.id),
      enabled: !!item.id,
    })),
  });
}

export function ReviewSections({
  tenderId,
  document,
  run,
  executions,
  hasMoreExecutions = false,
  artifact,
  onInspect,
}: {
  tenderId: string;
  document?: DocumentResponse;
  run?: ExtractionRunResponse;
  executions: VerificationExecution[];
  hasMoreExecutions?: boolean;
  artifact?: ExtractionArtifact;
  onInspect?: (id: string, event: React.MouseEvent<HTMLButtonElement>) => void;
}) {
  const client = useQueryClient();
  const eligibleExecutions = executions.filter(
    (item) =>
      !!document &&
      !!run &&
      item.verification.inputs.document_kind === 'original' &&
      item.verification.inputs.source_document_id === document.id &&
      item.verification.inputs.source_sha256 === document.content_sha256 &&
      item.verification.inputs.extraction_run_id === run.id &&
      item.verification.inputs.extraction_artifact_sha256 === run.artifact_sha256,
  );
  const [selected, setSelected] = useState<string[]>([]);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const confirmationOpener = useRef<HTMLElement | null>(null);
  const closeConfirmation = () => {
    setConfirmOpen(false);
    window.setTimeout(() => {
      const opener = confirmationOpener.current;
      const target =
        opener?.isConnected && !opener.hasAttribute('disabled')
          ? opener
          : window.document.getElementById('baseline-section-heading');
      target?.focus();
    }, 0);
  };
  const [pending, setPending] = useState<{
    request: BaselineRequest;
    conflicts: BaselineConflict[];
  }>();
  const [baselineNotice, setBaselineNotice] = useState('');
  const conflictDecisions = useConflictDecisions(tenderId);
  const lock = useRef(false);
  const state = useTenderState(tenderId, { retry: false, enabled: !!document && !!run });
  const conflicts = useConflicts(tenderId, { enabled: !!document && !!run });
  const issues = useIssues(tenderId);
  const coverage = useCoverage(tenderId);
  const decisionQueries = useBaselineDecisionQueries(tenderId, eligibleExecutions);
  const effectiveQueries = useQueries({
    queries: eligibleExecutions.map((item) => ({
      queryKey: reviewKeys.effectiveDecision(tenderId, item.id),
      queryFn: () => getEffectiveDecision(tenderId, item.id),
      enabled: !!item.id,
    })),
  });
  const supersededDecisionIds = eligibleExecutions.flatMap((_, index) => {
    const effective = effectiveQueries[index]?.data;
    return effective?.status === 'effective'
      ? (decisionQueries[index]?.data ?? [])
          .filter(
            (decision) =>
              decision.decision.decision === 'accept' && decision.id !== effective.decision?.id,
          )
          .map((decision) => decision.id)
      : [];
  });
  useEffect(() => {
    if (selected.some((id) => supersededDecisionIds.includes(id))) {
      // Pre-existing pattern: the React Compiler skipped this component before the conflict
      // state moved into a hook, so the rule only surfaces now. Deriving this state in render
      // is a behavior change outside this refactor.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSelected((current) => current.filter((id) => !supersededDecisionIds.includes(id)));
      setBaselineNotice('Superseded acceptances were removed from the baseline selection.');
    }
  }, [selected, supersededDecisionIds]);
  const baselineMutation = useMutation({
    retry: false,
    mutationFn: async (args: { request: BaselineRequest; conflictIds?: string[] }) => {
      if (lock.current) throw new Error('Submission in progress');
      lock.current = true;
      try {
        return await establishBaseline(tenderId, args.request, args.conflictIds);
      } finally {
        lock.current = false;
      }
    },
    onSuccess: async ({ data }, variables) => {
      if (data.status === 'initialized' && data.result) {
        setPending(undefined);
        setBaselineNotice(
          `Baseline established. Current state version ${data.result.state.version}.`,
        );
        await Promise.all([
          client.invalidateQueries({ queryKey: reviewKeys.state(tenderId) }),
          client.invalidateQueries({ queryKey: reviewKeys.history(tenderId) }),
          client.invalidateQueries({ queryKey: reviewKeys.issues(tenderId) }),
          client.invalidateQueries({ queryKey: reviewKeys.conflicts(tenderId) }),
          client.invalidateQueries({ queryKey: reviewKeys.coverage(tenderId) }),
        ]);
      } else if (data.status === 'conflict' && data.conflicts) {
        setPending({ request: variables.request, conflicts: data.conflicts });
        setBaselineNotice('Baseline conflict needs review.');
        await client.invalidateQueries({ queryKey: reviewKeys.conflicts(tenderId) });
      } else {
        setBaselineNotice('The baseline outcome is unknown. Tender state is being refreshed.');
        await client.refetchQueries({ queryKey: reviewKeys.state(tenderId) });
      }
      closeConfirmation();
    },
    onError: async (cause) => {
      setPending(undefined);
      if (cause instanceof ApiError && cause.code === 'baseline_unavailable') {
        await client.refetchQueries({ queryKey: reviewKeys.state(tenderId) });
        await Promise.all(
          executions.map((item) =>
            client.refetchQueries({ queryKey: reviewKeys.decisions(tenderId, item.id) }),
          ),
        );
        const stateQuery = client.getQueryState(reviewKeys.state(tenderId));
        if (stateQuery?.data)
          setBaselineNotice('A baseline is already established for this tender.');
        else if (
          stateQuery?.error instanceof ApiError &&
          stateQuery.error.code === 'baseline_missing'
        )
          setBaselineNotice(
            `${cause.message} The server did not establish a baseline. A selected acceptance may no longer be effective, or a conflict was not accepted.`,
          );
        else setBaselineNotice(cause.message);
      } else {
        setBaselineNotice(
          cause instanceof ApiError &&
            (['network_error', 'invalid_response'].includes(cause.code) ||
              (cause.status >= 500 && cause.code === 'http_error'))
            ? 'The baseline outcome is unknown. Tender state is being refreshed.'
            : cause instanceof Error
              ? cause.message
              : 'The baseline could not be established.',
        );
        await client.refetchQueries({ queryKey: reviewKeys.state(tenderId) });
      }
      closeConfirmation();
    },
  });
  const selectedDecisions = eligibleExecutions.flatMap((execution, index) =>
    (decisionQueries[index]?.data ?? [])
      .filter(
        (item) =>
          item.decision.decision === 'accept' &&
          selected.includes(item.id) &&
          !supersededDecisionIds.includes(item.id),
      )
      .map((item) => ({ execution, item })),
  );
  const request = (): BaselineRequest | undefined => {
    if (!document || !run || !run.artifact_sha256 || selectedDecisions.length === 0) return;
    return {
      tender_id: tenderId,
      source_document_id: document.id,
      source_sha256: document.content_sha256,
      extraction_run_id: run.id,
      extraction_artifact_sha256: run.artifact_sha256!,
      acceptances: selectedDecisions.map(({ execution, item }) => ({
        verification: execution.verification.inputs,
        verification_id: execution.id,
        decision_id: item.id,
      })),
    };
  };
  const baselineKnownMissing =
    state.isError && state.error instanceof ApiError && state.error.code === 'baseline_missing';
  const canEstablish =
    !!document &&
    !!run &&
    document.kind === 'original' &&
    run.document_kind === 'original' &&
    baselineKnownMissing &&
    state.isSuccess === false &&
    !state.isFetching &&
    !hasMoreExecutions;
  const baselineConflicts = (conflicts.data ?? []).filter(
    (item) =>
      item.kind === 'baseline' &&
      !pending?.conflicts.some((conflict) => conflict.identity === item.id),
  );
  return (
    <div className="space-y-8">
      <section className="space-y-3 rounded-lg border bg-card p-4" aria-label="Baseline">
        <h2 id="baseline-section-heading" tabIndex={-1} className="font-semibold">
          Baseline
        </h2>
        {!document || !run ? (
          <p className="text-sm text-muted-foreground">
            Select a document and extraction run to review baseline status.
          </p>
        ) : null}
        {document && run && state.isPending && <p role="status">Loading tender state…</p>}
        {document && run && state.isError && !baselineKnownMissing && (
          <div role="alert">
            {apiErrorMessage(state.error, 'Tender state could not be loaded.')}{' '}
            <Button variant="outline" onClick={() => void state.refetch()}>
              Retry state
            </Button>
          </div>
        )}
        {state.data && (
          <p role="status" className="text-sm">
            Baseline established. Current state version {state.data.version}.{' '}
            {state.data.requirements.length} requirements; {state.data.accepted_facts.length}{' '}
            accepted facts. State ID: <span className="font-mono">{state.data.id}</span>
          </p>
        )}
        {baselineKnownMissing && <p>Baseline not established.</p>}
        {baselineKnownMissing && hasMoreExecutions && (
          <p>More executions may exist; load all history before selecting.</p>
        )}
        {document && (!run || document.kind !== 'original' || run.document_kind !== 'original') && (
          <p className="text-sm text-muted-foreground">
            Baselines are established from an original document.
          </p>
        )}
        {canEstablish && (
          <>
            <p className="text-sm">
              Baseline decisions and draft selections are held locally. After reload, select the
              decisions again.
            </p>
            <ul className="space-y-2">
              {eligibleExecutions.map((execution, index) =>
                (decisionQueries[index]?.data ?? [])
                  .filter((item) => item.decision.decision === 'accept')
                  .map((decision) => {
                    const effective = effectiveQueries[index]?.data;
                    const superseded =
                      effective?.status === 'effective' && effective.decision?.id !== decision.id;
                    const effectivenessUnknown =
                      !effectiveQueries[index]?.isSuccess ||
                      effective?.status === 'ambiguous' ||
                      effective?.status === 'none';
                    const duplicate = selectedDecisions.some(
                      ({ execution: chosen, item: chosenDecision }) =>
                        chosenDecision.id !== decision.id &&
                        JSON.stringify(chosen.verification.inputs.candidate) ===
                          JSON.stringify(execution.verification.inputs.candidate),
                    );
                    return (
                      <li key={decision.id} className="rounded-md border bg-card p-3">
                        <label className="flex gap-2">
                          <input
                            aria-label={`Select ${decision.id}`}
                            type="checkbox"
                            checked={selected.includes(decision.id)}
                            disabled={isDemoMode() || duplicate || superseded}
                            onChange={(event) => {
                              setPending(undefined);
                              setSelected((old) =>
                                event.target.checked
                                  ? [...old, decision.id]
                                  : old.filter((id) => id !== decision.id),
                              );
                            }}
                          />
                          <span>
                            {execution.verification.inputs.candidate.collection}[
                            {execution.verification.inputs.candidate.candidate_index}].evidence[
                            {execution.verification.inputs.candidate.evidence_index ??
                              'no evidence index'}
                            ]
                            {artifact &&
                            artifactMatches(execution, run) &&
                            candidateName(artifact, execution.verification.inputs.candidate)
                              ? ` · ${candidateName(artifact, execution.verification.inputs.candidate)}`
                              : ''}{' '}
                            · {execution.id} · {decision.id}
                            <br />
                            {decision.decision.rationale}
                            {superseded && (
                              <span className="block">
                                Superseded by a later decision — not effective.
                              </span>
                            )}
                            {effectivenessUnknown && (
                              <span className="block">
                                Effectiveness unknown; the server decides.
                              </span>
                            )}
                            {duplicate && (
                              <span className="block">
                                Another decision for this candidate path is selected.
                              </span>
                            )}
                          </span>
                        </label>
                      </li>
                    );
                  }),
              )}
            </ul>
            {eligibleExecutions.some(
              (_execution, index) => (decisionQueries[index]?.data?.length ?? 0) > 1,
            ) && (
              <p>
                Multiple decisions are recorded for this execution. The server determines which is
                effective at submission.
              </p>
            )}
            <DemoRestrictedButton
              id="baseline-confirm-trigger"
              disabled={!request() || !decisionQueries.every((query) => query.isSuccess)}
              onClick={(event) => {
                confirmationOpener.current = event.currentTarget;
                setConfirmOpen(true);
              }}
            >
              Establish baseline
            </DemoRestrictedButton>
          </>
        )}
        {baselineNotice && (
          <p role={baselineMutation.isError ? 'alert' : 'status'}>{baselineNotice}</p>
        )}
      </section>
      {pending && (
        <BaselineConflictReview
          pending={pending}
          conflicts={conflicts}
          executions={executions}
          artifact={artifact}
          run={run}
          decisions={conflictDecisions}
          retryDisabled={baselineMutation.isPending}
          onRetry={(event) => {
            confirmationOpener.current = event.currentTarget;
            setConfirmOpen(true);
          }}
          onInspect={onInspect}
        />
      )}
      <ReviewContext baselineConflicts={baselineConflicts} issues={issues} coverage={coverage} />
      <BaselineConfirmDialog
        confirmOpen={confirmOpen}
        pending={pending}
        selectedDecisions={selectedDecisions}
        confirmDisabled={baselineMutation.isPending || (!pending && !request())}
        onOpenChange={(open) => {
          if (open) setConfirmOpen(true);
          else closeConfirmation();
        }}
        onCancel={closeConfirmation}
        onConfirm={() => {
          const built = pending?.conflicts.length ? pending.request : request();
          if (built) {
            baselineMutation.mutate({
              request: built,
              conflictIds: pending?.conflicts.map((item) => item.identity),
            });
          }
        }}
      />
    </div>
  );
}
