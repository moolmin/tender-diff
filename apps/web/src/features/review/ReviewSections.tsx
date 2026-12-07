import { useMutation, useQueries, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { ApiError } from '@/lib/api/client';
import { Button } from '@/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import type {
  DocumentResponse,
  ExtractionArtifact,
  ExtractionRunResponse,
} from '@/features/documents/types';
import type { VerificationExecution } from '@/features/verification/types';
import type { ProcurementCategory } from '@/features/documents/types';
import { verificationKeys } from '@/features/verification/api';
import {
  decideConflict,
  establishBaseline,
  getEffectiveDecision,
  getReviewDecisions,
  recordDecision,
  reviewKeys,
  useConflicts,
  useCoverage,
  useIssues,
  useTenderState,
} from './api';
import type { BaselineConflict, BaselineRequest, ConflictRecord } from './types';
import { ConflictStatus } from './presentation';
import { AmendmentReconciliation } from '@/features/reconciliation/AmendmentReconciliation';

/** Mirrors the server's acceptance preconditions; the server still enforces them. */
export function isAcceptEligible(execution: VerificationExecution) {
  return (
    execution.policy.status === 'eligible_for_human_decision' &&
    execution.verification.resolution.status === 'resolved' &&
    execution.verification.source_match.status === 'unique' &&
    ((execution.verification.semantic.status === 'supported' &&
      !!execution.verification.semantic.rule_id) ||
      (execution.policy.reason === 'source_matched_text_requires_human_judgment' &&
        execution.verification.semantic.status === 'unsupported') ||
      (execution.policy.reason === 'source_matched_scalar_requires_human_judgment' &&
        execution.verification.semantic.status === 'unsupported' &&
        execution.verification.semantic.diagnostic === 'quote_value_not_safely_normalized')) &&
    execution.verification.inputs.document_kind === 'original'
  );
}

export function DecisionForm({
  tenderId,
  execution,
  artifact,
}: {
  tenderId: string;
  execution: VerificationExecution;
  artifact?: ExtractionArtifact;
}) {
  const client = useQueryClient();
  const [draftState, setDraftState] = useState({ executionId: execution.id, value: '' });
  const draft = draftState.executionId === execution.id ? draftState.value : '';
  const setDraft = (value: string) => setDraftState({ executionId: execution.id, value });
  const [kind, setKind] = useState('');
  const [categoryChoice, setCategoryChoice] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const lock = useRef(false);
  const eligible = isAcceptEligible(execution);
  const mutation = useMutation({
    mutationKey: ['review-decision', tenderId, execution.id],
    retry: false,
    mutationFn: (payload: {
      decision: string;
      rationale: string;
      decided_at: string;
      metadata_approval?: {
        category: { action: 'unknown' } | { action: 'approved'; value: string };
      };
    }) => recordDecision(tenderId, execution.id, payload),
    onSettled: () => {
      lock.current = false;
      setSubmitting(false);
    },
    onSuccess: async (_result, payload) => {
      setDraft('');
      setKind('');
      setCategoryChoice('');
      setError('');
      setNotice(
        payload.decision === 'accept'
          ? client.getQueryData(reviewKeys.state(tenderId))
            ? 'A baseline already exists; this acceptance cannot enter tender state through baseline.'
            : 'Accept recorded. It is not applied to tender state until a baseline is established.'
          : 'Decision recorded.',
      );
      await Promise.all([
        client.invalidateQueries({ queryKey: verificationKeys.decisions(tenderId, execution.id) }),
        client.invalidateQueries({ queryKey: reviewKeys.decisions(tenderId, execution.id) }),
        client.invalidateQueries({ queryKey: ['baseline-decisions', tenderId] }),
        client.invalidateQueries({
          queryKey: reviewKeys.effectiveDecision(tenderId, execution.id),
        }),
      ]);
    },
    onError: async (cause) => {
      if (
        cause instanceof ApiError &&
        (['network_error', 'invalid_response'].includes(cause.code) ||
          (cause.status >= 500 && cause.code === 'http_error'))
      ) {
        setNotice('The decision outcome is unknown. Decision history is being refreshed.');
        await client.refetchQueries({
          queryKey: verificationKeys.decisions(tenderId, execution.id),
        });
        await client.refetchQueries({ queryKey: reviewKeys.decisions(tenderId, execution.id) });
        await client.refetchQueries({
          queryKey: reviewKeys.effectiveDecision(tenderId, execution.id),
        });
      } else {
        setError(cause instanceof ApiError ? cause.message : 'The decision could not be recorded.');
      }
    },
  });
  if (
    execution.verification.inputs.document_kind === 'amendment' &&
    execution.verification.inputs.candidate.collection === 'proposals'
  )
    return (
      <AmendmentReconciliation
        key={`${tenderId}:${execution.id}:${execution.verification.inputs.source_document_id}:${execution.verification.inputs.extraction_run_id}`}
        tenderId={tenderId}
        execution={execution}
      />
    );
  if (execution.verification.inputs.document_kind !== 'original')
    return <p>Amendment decisions are recorded during amendment reconciliation.</p>;
  return (
    <form
      className="space-y-3 border-t pt-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (lock.current) return;
        const rationale = draft.trim();
        if (!rationale) {
          setError('Enter a rationale.');
          return;
        }
        if (!kind) {
          setError('Choose a decision.');
          return;
        }
        setError('');
        setNotice('');
        const metadata_approval =
          kind === 'accept' && categoryChoice
            ? {
                category:
                  categoryChoice === 'unknown'
                    ? { action: 'unknown' as const }
                    : { action: 'approved' as const, value: categoryChoice },
              }
            : undefined;
        lock.current = true;
        setSubmitting(true);
        mutation.mutate({
          decision: kind,
          rationale,
          decided_at: new Date().toISOString(),
          ...(metadata_approval ? { metadata_approval } : {}),
        });
      }}
    >
      <h3 className="font-medium">Record review decision</h3>
      <fieldset
        className="flex flex-wrap gap-4"
        disabled={submitting || mutation.isPending}
        aria-describedby={error ? `rationale-error-${execution.id}` : undefined}
      >
        <legend className="sr-only">Decision</legend>
        {['accept', 'reject', 'defer'].map((option) => (
          <label key={option} className="inline-flex items-center gap-2">
            <input
              type="radio"
              name={`decision-${execution.id}`}
              value={option}
              checked={kind === option}
              disabled={option === 'accept' && !eligible}
              onChange={() => setKind(option)}
            />
            {option}
          </label>
        ))}
      </fieldset>
      {!eligible && (
        <p className="text-sm text-muted-foreground">
          Accept is unavailable because this execution does not meet the human review policy.
        </p>
      )}
      {kind === 'accept' &&
        execution.verification.inputs.candidate.collection === 'requirements' && (
          <div className="space-y-2">
            <div className="space-y-1 text-sm">
              <span id={`category-decision-label-${execution.id}`}>
                Requirement category — human decision, distinct from accepting the extracted value
              </span>
              <Select
                value={categoryChoice || 'omit'}
                onValueChange={(value) => setCategoryChoice(value === 'omit' ? '' : value)}
                disabled={submitting || mutation.isPending}
              >
                <SelectTrigger
                  id={`category-decision-${execution.id}`}
                  aria-labelledby={`category-decision-label-${execution.id}`}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="omit">No category decision</SelectItem>
                  <SelectItem value="unknown">Category unknown</SelectItem>
                  {(
                    [
                      'tender_metadata',
                      'date',
                      'eligibility',
                      'mandatory_requirement',
                      'submission_document',
                      'submission_instruction',
                      'evaluation_criterion',
                      'financial_requirement',
                      'insurance_requirement',
                      'bonding_requirement',
                      'amendment_instruction',
                      'other_requirement',
                    ] as ProcurementCategory[]
                  ).map((category) => (
                    <SelectItem key={category} value={category}>
                      {category}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            {artifact &&
              artifact.output.document_kind === 'original' &&
              (() => {
                const input = execution.verification.inputs;
                const candidate = input.candidate;
                const list = artifact.output[candidate.collection as keyof typeof artifact.output];
                const suggested = Array.isArray(list) ? list[candidate.candidate_index] : undefined;
                return suggested && 'category' in suggested ? (
                  <p className="text-sm text-muted-foreground">
                    Model-suggested category (unverified): {suggested.category}
                  </p>
                ) : null;
              })()}
          </div>
        )}
      <label className="block space-y-1 text-sm">
        Rationale
        <textarea
          className="min-h-20 w-full rounded-md border bg-card p-2"
          aria-describedby={error ? `rationale-error-${execution.id}` : undefined}
          value={draft}
          disabled={submitting || mutation.isPending}
          onChange={(event) => setDraft(event.target.value)}
        />
      </label>
      {error && (
        <p id={`rationale-error-${execution.id}`} role="alert">
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      <Button type="submit" disabled={submitting || mutation.isPending}>
        {submitting || mutation.isPending ? 'Recording…' : 'Record decision'}
      </Button>
    </form>
  );
}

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
  const [conflictDrafts, setConflictDrafts] = useState<
    Record<string, { action: string; input?: string; rationale: string }>
  >({});
  const [conflictPayloads, setConflictPayloads] = useState<Record<string, unknown>>({});
  const [conflictPending, setConflictPending] = useState<string[]>([]);
  const [conflictMessages, setConflictMessages] = useState<Record<string, string>>({});
  const [conflictMessageKinds, setConflictMessageKinds] = useState<
    Record<string, 'success' | 'error'>
  >({});
  const [conflictActions, setConflictActions] = useState<Record<string, string>>({});
  const conflictLocks = useRef(new Set<string>());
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
  const artifactMatches = (item: VerificationExecution, selectedRun?: ExtractionRunResponse) =>
    !!selectedRun &&
    item.verification.inputs.extraction_run_id === selectedRun.id &&
    item.verification.inputs.extraction_artifact_sha256 === selectedRun.artifact_sha256;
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
  const saveConflict = async (conflictId: string) => {
    if (conflictLocks.current.has(conflictId)) return;
    const current = conflictDrafts[conflictId];
    if (!current?.action || !current.rationale.trim()) return;
    conflictLocks.current.add(conflictId);
    setConflictPending((old) => [...old, conflictId]);
    setConflictMessages((old) => ({ ...old, [conflictId]: '' }));
    let payload = conflictPayloads[conflictId];
    if (!payload) {
      payload = {
        review: {
          conflict_id: conflictId,
          action: current.action,
          ...(current.action === 'accept' ? { selected_input_id: current.input } : {}),
          rationale: current.rationale.trim(),
          reviewer: 'local_unattributed',
          decided_at: new Date().toISOString(),
        },
      };
      setConflictPayloads((old) => ({ ...old, [conflictId]: payload }));
    }
    try {
      const result = (await decideConflict(tenderId, conflictId, payload)) as { status?: string };
      const action = (payload as { review: { action: string } }).review.action;
      setConflictActions((old) => ({ ...old, [conflictId]: action }));
      setConflictPayloads((old) => {
        const next = { ...old };
        delete next[conflictId];
        return next;
      });
      setConflictMessages((old) => ({
        ...old,
        [conflictId]:
          result.status === 'already_recorded'
            ? 'Conflict decision already recorded.'
            : 'Conflict decision recorded.',
      }));
      setConflictMessageKinds((old) => ({ ...old, [conflictId]: 'success' }));
      await Promise.all([
        client.invalidateQueries({ queryKey: reviewKeys.conflicts(tenderId) }),
        client.invalidateQueries({ queryKey: reviewKeys.issues(tenderId) }),
      ]);
    } catch (cause) {
      const unknown =
        cause instanceof ApiError &&
        (['network_error', 'invalid_response'].includes(cause.code) ||
          (cause.status >= 500 && cause.code === 'http_error'));
      setConflictMessages((old) => ({
        ...old,
        [conflictId]: unknown
          ? 'The conflict decision outcome is unknown. Conflicts and issues are being refreshed.'
          : cause instanceof ApiError
            ? cause.message
            : 'Conflict decision could not be recorded.',
      }));
      setConflictMessageKinds((old) => ({ ...old, [conflictId]: 'error' }));
      if (unknown)
        await Promise.all([
          client.refetchQueries({ queryKey: reviewKeys.conflicts(tenderId) }),
          client.refetchQueries({ queryKey: reviewKeys.issues(tenderId) }),
        ]);
    } finally {
      conflictLocks.current.delete(conflictId);
      setConflictPending((old) => old.filter((id) => id !== conflictId));
    }
  };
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
            Tender state could not be loaded.{' '}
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
                            disabled={duplicate || superseded}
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
            <Button
              id="baseline-confirm-trigger"
              disabled={!request() || !decisionQueries.every((query) => query.isSuccess)}
              onClick={(event) => {
                confirmationOpener.current = event.currentTarget;
                setConfirmOpen(true);
              }}
            >
              Establish baseline
            </Button>
          </>
        )}
        {baselineNotice && (
          <p role={baselineMutation.isError ? 'alert' : 'status'}>{baselineNotice}</p>
        )}
      </section>
      {pending && (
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
                    {conflictActions[conflict.identity] === 'reject' ? 'Rejected' : 'Deferred'} in
                    this session — this request cannot establish a baseline with it.
                  </p>
                )}
                {conflict.inputs.map((input) => {
                  const sourceExecution = executions.find(
                    (item) => item.id === input.verification_id,
                  );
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
                  <Button
                    variant="outline"
                    onClick={() => {
                      setConflictPayloads((old) => {
                        const next = { ...old };
                        delete next[conflict.identity];
                        return next;
                      });
                      setConflictMessages((old) => ({ ...old, [conflict.identity]: '' }));
                    }}
                  >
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
              </article>
            );
          })}
          <Button
            disabled={baselineMutation.isPending}
            onClick={(event) => {
              confirmationOpener.current = event.currentTarget;
              setConfirmOpen(true);
            }}
          >
            Retry baseline with reviewed conflicts
          </Button>
          <p className="text-sm">
            Retry establishes the baseline only if every listed conflict has an accepted input. If
            one was rejected or deferred, the server refuses the retry; change the baseline
            selection to proceed.
          </p>
        </section>
      )}
      {/* Secondary context: columns under one rule, so only actionable units stay boxed. */}
      <div className="grid grid-cols-1 gap-x-10 gap-y-6 border-t pt-6 lg:grid-cols-3">
        <section className="min-w-0 space-y-2">
          <h2 className="font-semibold">Other baseline conflicts</h2>
          {baselineConflicts.length ? (
            <ul className="space-y-2 text-sm">
              {baselineConflicts.map((item) => (
                <li key={item.id} className="wrap-break-word">
                  {String(item.snapshot.field_key ?? '')} · <ConflictStatus status={item.status} />{' '}
                  · {snapshotPaths(item)}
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
              Review issues could not be loaded.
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
              Coverage could not be loaded.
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
      <Dialog
        open={confirmOpen}
        onOpenChange={(open) => {
          if (open) setConfirmOpen(true);
          else closeConfirmation();
        }}
      >
        <DialogContent>
          <DialogTitle>Confirm baseline establishment</DialogTitle>
          <DialogDescription>
            A baseline can be established only once for this tender; this cannot be undone or
            repeated. Only the listed accepted decisions are included. Unselected candidates remain
            unresolved. Original candidates accepted later cannot enter tender state through
            baseline. Conflicting values are returned for review instead of being chosen.
          </DialogDescription>
          <ul className="my-3 max-h-40 overflow-auto">
            {pending
              ? pending.request.acceptances.map((item) => (
                  <li key={item.decision_id}>
                    {item.verification.candidate.collection}[
                    {item.verification.candidate.candidate_index}] · {item.verification_id} ·{' '}
                    {item.decision_id}
                  </li>
                ))
              : selectedDecisions.map(({ execution, item }) => (
                  <li key={item.id}>
                    {execution.verification.inputs.candidate.collection}[
                    {execution.verification.inputs.candidate.candidate_index}] · {execution.id} ·{' '}
                    {item.id}
                  </li>
                ))}
          </ul>
          <Button variant="outline" onClick={closeConfirmation}>
            Cancel
          </Button>
          <Button
            className="ml-2"
            disabled={baselineMutation.isPending || (!pending && !request())}
            onClick={() => {
              const built = pending?.conflicts.length ? pending.request : request();
              if (built) {
                baselineMutation.mutate({
                  request: built,
                  conflictIds: pending?.conflicts.map((item) => item.identity),
                });
              }
            }}
          >
            Confirm baseline
          </Button>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function candidateValue(
  artifact: ExtractionArtifact,
  ref: { collection: string; candidate_index: number; evidence_index: number | null },
) {
  const rows = artifact.output[ref.collection as keyof typeof artifact.output];
  const candidate = Array.isArray(rows) ? rows[ref.candidate_index] : undefined;
  return candidate && 'extracted_value' in candidate
    ? (candidate.extracted_value ?? 'Unknown')
    : candidate && 'proposed_value' in candidate
      ? (candidate.proposed_value ?? 'Unknown')
      : 'Unknown';
}
function candidateName(
  artifact: ExtractionArtifact,
  ref: { collection: string; candidate_index: number },
) {
  const rows = artifact.output[ref.collection as keyof typeof artifact.output];
  const candidate = Array.isArray(rows) ? rows[ref.candidate_index] : undefined;
  return candidate && 'name' in candidate ? candidate.name : undefined;
}
function snapshotPaths(item: ConflictRecord) {
  const inputs = item.snapshot.inputs;
  return Array.isArray(inputs)
    ? inputs
        .map((input) => {
          const candidate = (
            input as { candidate?: { collection: string; candidate_index: number } }
          ).candidate;
          return candidate ? `${candidate.collection}[${candidate.candidate_index}]` : '';
        })
        .join(', ')
    : '';
}
