import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { useEffect, useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  decideConflict,
  recordDecision,
  reviewKeys,
  useConflicts,
  useTenderState,
} from '@/features/review/api';
import type { ConflictRecord } from '@/features/review/types';
import { verificationKeys } from '@/features/verification/api';
import { analysisKeys } from '@/features/analysis/api';
import type { VerificationExecution } from '@/features/verification/types';
import type { ProcurementCategory } from '@/features/documents/types';
import { ApiError } from '@/lib/api/client';
import { isRecord } from '@/lib/utils';
import {
  applyAmendment,
  getBlockers,
  getApplication,
  getProposal,
  isPreconditions,
  listAllDocuments,
  reconciliationKeys,
  resolveAmendment,
} from './api';
import type { AmendmentDecision, ApplyResult, Resolution, StateReference } from './types';

const refOf = (s: { id: string; version: number; as_of_order: number }): StateReference => ({
  id: s.id,
  version: s.version,
  as_of_order: s.as_of_order,
});
const sameIds = (left: string[] | null, right: string[] | null) =>
  left?.length === right?.length && left?.every((id, index) => id === right?.[index]);
const pendingBodyKey = (tenderId: string, executionId: string) =>
  `tenderdiff:pending-amendment-apply:${tenderId}:${executionId}`;
const decisionErrorExplanation = (code: string) =>
  code === 'metadata_decision_required'
    ? ' This requirement carries approved metadata, so a category decision is required.'
    : code === 'category_decision_required'
      ? ' Choose a category decision before previewing this update.'
      : code === 'normalization_decision_required'
        ? ' Record an explicit normalization decision before previewing this update.'
        : code === 'metadata_not_applicable_to_removal'
          ? ' Category decisions do not apply to removal proposals.'
          : '';
const readPendingBody = (key: string) => {
  try {
    return window.sessionStorage.getItem(key) ?? undefined;
  } catch {
    return undefined;
  }
};
const writePendingBody = (key: string, body: string | undefined) => {
  try {
    if (body === undefined) window.sessionStorage.removeItem(key);
    else window.sessionStorage.setItem(key, body);
  } catch {
    // In-memory state still protects the current panel when storage is unavailable.
  }
};

export function AmendmentReconciliation({
  tenderId,
  execution,
}: {
  tenderId: string;
  execution: VerificationExecution;
}) {
  const client = useQueryClient();
  const inputs = execution.verification.inputs;
  const proposalQuery = useQuery({
    queryKey: reconciliationKeys.proposal(tenderId, execution.id),
    queryFn: () => getProposal(tenderId, execution.id),
    retry: false,
  });
  const blockersQuery = useQuery({
    queryKey: reconciliationKeys.blockers(tenderId, execution.id),
    queryFn: () => getBlockers(tenderId, execution.id),
    retry: false,
  });
  const applicationQuery = useQuery({
    queryKey: reconciliationKeys.application(tenderId, execution.id),
    queryFn: () => getApplication(tenderId, execution.id),
    retry: false,
  });
  const docsQuery = useQuery({
    queryKey: reconciliationKeys.documents(tenderId),
    queryFn: () => listAllDocuments(tenderId),
    retry: false,
  });
  const stateQuery = useTenderState(tenderId, { retry: false });
  const [supersede, setSupersede] = useState(false);
  const [confirmedBlockerIds, setConfirmedBlockerIds] = useState<string[]>();
  const [blockerSetChanged, setBlockerSetChanged] = useState(false);
  const [selectedTarget, setSelectedTarget] = useState('');
  const [additionName, setAdditionName] = useState('');
  const [resolvedIntent, setResolvedIntent] = useState<'' | 'add' | 'update'>('');
  const [categoryChoice, setCategoryChoice] = useState('');
  const [rationale, setRationale] = useState('');
  const [discovery, setDiscovery] = useState<string[] | undefined>();
  const [preview, setPreview] = useState<{
    decision: AmendmentDecision;
    resolution: Resolution;
    blockerSnapshot: { status: string; ids: string[] | null };
  }>();
  const [previewNotice, setPreviewNotice] = useState('');
  const [applyOpen, setApplyOpen] = useState(false);
  const [outcome, setOutcome] = useState('');
  const [outcomeStatus, setOutcomeStatus] = useState('');
  const [outcomeReason, setOutcomeReason] = useState('');
  const [notApplied, setNotApplied] = useState(false);
  const [applyError, setApplyError] = useState('');
  const bodyKey = pendingBodyKey(tenderId, execution.id);
  const [storedBody, setStoredBody] = useState<string | undefined>(() => readPendingBody(bodyKey));
  const [conflictsVisible, setConflictsVisible] = useState(false);
  const [conflictIds, setConflictIds] = useState<string[]>([]);
  const [conflictOperationCount, setConflictOperationCount] = useState(0);
  const [reviewChoice, setReviewChoice] = useState('');
  const [reviewRationale, setReviewRationale] = useState('');
  const [reviewError, setReviewError] = useState('');
  const [reviewNotice, setReviewNotice] = useState('');
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const lock = useRef(false);
  const resending = useRef(false);
  const proposal = proposalQuery.data;
  const state = stateQuery.data;
  const blockers = blockersQuery.data;
  const application = applicationQuery.data;
  const applicationAllowsAction =
    applicationQuery.isSuccess && application?.status === 'not_applied';
  const appliedSupersededIds = new Set(
    (application?.status === 'applied' ? application.applications : [])?.flatMap(
      (item) => item.superseded_review_decision_ids,
    ) ?? [],
  );
  const ids = blockers?.status === 'blocked' ? (blockers.blocking_decision_ids ?? []) : [];
  const blockerSetMatches =
    !!confirmedBlockerIds &&
    confirmedBlockerIds.length === ids.length &&
    confirmedBlockerIds.every((id, index) => id === ids[index]);
  const confirmedSupersession = supersede && blockerSetMatches && !blockersQuery.isFetching;
  const pendingDecisionApplied = (() => {
    if (application?.status !== 'applied' || !storedBody) return false;
    try {
      const decisionId = (JSON.parse(storedBody) as { decisions?: { id?: string }[] })
        .decisions?.[0]?.id;
      return (
        !!decisionId &&
        (application.applications ?? []).some((item) => item.decision_id === decisionId)
      );
    } catch {
      return false;
    }
  })();
  const outcomePending = !!storedBody && !pendingDecisionApplied;
  const applicationComplete =
    application?.status === 'applied' ||
    outcomeStatus === 'applied' ||
    outcomeStatus === 'already_applied';
  const reviewMutation = useMutation({
    mutationFn: (body: { decision: string; rationale: string; decided_at: string }) =>
      recordDecision(tenderId, execution.id, body),
    retry: false,
    onSuccess: async () => {
      setReviewChoice('');
      setReviewRationale('');
      setReviewError('');
      setReviewNotice('Decision recorded.');
      await Promise.all([
        client.invalidateQueries({ queryKey: verificationKeys.decisions(tenderId, execution.id) }),
        client.invalidateQueries({ queryKey: ['tenders', tenderId, 'executions'] }),
        client.invalidateQueries({
          queryKey: reconciliationKeys.application(tenderId, execution.id),
        }),
      ]);
    },
    onError: async (error) => {
      if (
        error instanceof ApiError &&
        (['network_error', 'invalid_response'].includes(error.code) ||
          (error.status >= 500 && error.code === 'http_error'))
      ) {
        setReviewNotice('The decision outcome is unknown. Decision history is being refreshed.');
        await client.refetchQueries({
          queryKey: verificationKeys.decisions(tenderId, execution.id),
        });
      } else
        setReviewError(
          error instanceof ApiError ? error.message : 'The decision could not be recorded.',
        );
    },
  });
  useEffect(() => {
    if (pendingDecisionApplied) writePendingBody(bodyKey, undefined);
  }, [bodyKey, pendingDecisionApplied]);
  useEffect(() => {
    return client.getQueryCache().subscribe((event) => {
      if (event.type !== 'updated' || event.action.type !== 'success') return;
      const stateKey = reviewKeys.state(tenderId).join('/');
      const blockersKey = reconciliationKeys.blockers(tenderId, execution.id).join('/');
      const applicationKey = reconciliationKeys.application(tenderId, execution.id).join('/');
      const key = event.query.queryKey.join('/');
      if (key !== stateKey && key !== blockersKey && key !== applicationKey) return;
      if (key === applicationKey && storedBody) {
        const status = event.query.state.data as typeof application;
        if (status?.status === 'applied') {
          try {
            const decisionId = (JSON.parse(storedBody) as { decisions?: { id?: string }[] })
              .decisions?.[0]?.id;
            if (
              decisionId &&
              status.applications?.some((item) => item.decision_id === decisionId)
            ) {
              setStoredBody(undefined);
              writePendingBody(bodyKey, undefined);
            }
          } catch {
            // Keep an unreadable pending request available for an explicit recovery attempt.
          }
        }
      }
      const next = event.query.state.data as typeof blockers;
      const nextIds = next?.status === 'blocked' ? (next.blocking_decision_ids ?? []) : [];
      if (
        key === blockersKey &&
        supersede &&
        confirmedBlockerIds &&
        (next?.status !== 'blocked' ||
          confirmedBlockerIds.length !== nextIds.length ||
          !confirmedBlockerIds.every((id, index) => id === nextIds[index]))
      ) {
        setSupersede(false);
        setConfirmedBlockerIds(undefined);
        setBlockerSetChanged(true);
        setPreview(undefined);
        setApplyOpen(false);
      }
      if (preview && !outcomePending) {
        const currentState = (
          key === stateKey
            ? event.query.state.data
            : client.getQueryData(reviewKeys.state(tenderId))
        ) as typeof state;
        const currentBlockers = (
          key === blockersKey
            ? event.query.state.data
            : client.getQueryData(reconciliationKeys.blockers(tenderId, execution.id))
        ) as typeof blockers;
        const currentIds =
          currentBlockers?.status === 'blocked'
            ? (currentBlockers.blocking_decision_ids ?? [])
            : currentBlockers?.status === 'clear'
              ? []
              : null;
        if (
          currentState?.id !== preview.decision.prior_state.id ||
          currentBlockers?.status !== preview.blockerSnapshot.status ||
          !sameIds(currentIds, preview.blockerSnapshot.ids)
        ) {
          setPreview(undefined);
          setApplyOpen(false);
          setPreviewNotice(
            'Preview discarded because the state or blockers changed. Preview again.',
          );
        }
      }
    });
  }, [
    bodyKey,
    client,
    confirmedBlockerIds,
    execution.id,
    outcomePending,
    preview,
    storedBody,
    supersede,
    tenderId,
  ]);
  const isReady =
    (!!proposal &&
      !!state &&
      docsQuery.isSuccess &&
      blockersQuery.isSuccess &&
      applicationAllowsAction &&
      !blockersQuery.isFetching &&
      blockers?.status === 'clear') ||
    (!!proposal &&
      !!state &&
      docsQuery.isSuccess &&
      blockersQuery.isSuccess &&
      applicationAllowsAction &&
      blockers?.status === 'blocked' &&
      confirmedSupersession);
  // The model may leave a proposal unresolved or call it a clarification (for example a Q&A
  // addendum answer); the reviewer then
  // classifies it, and the server applies the verified evidence quote as the new value.
  const unresolved =
    proposal?.proposal.intent === 'unresolved' || proposal?.proposal.intent === 'clarify';
  const intent = unresolved ? resolvedIntent || undefined : proposal?.proposal.intent;
  const verifiedQuote =
    proposal?.proposal.evidence[inputs.candidate.evidence_index ?? 0]?.quote ?? null;
  const canTarget = !!proposal && (intent === 'add' || !!selectedTarget);
  const invalidateAfterApply = async (refreshConflicts: boolean) => {
    const keys = [
      reviewKeys.state(tenderId),
      reviewKeys.history(tenderId),
      analysisKeys.prefix(tenderId),
      ...(refreshConflicts ? [reviewKeys.conflicts(tenderId), reviewKeys.issues(tenderId)] : []),
      reconciliationKeys.blockers(tenderId, execution.id),
      reconciliationKeys.application(tenderId, execution.id),
      verificationKeys.decisions(tenderId, execution.id),
    ];
    await Promise.all(keys.map((queryKey) => client.invalidateQueries({ queryKey })));
    await Promise.all(keys.map((queryKey) => client.refetchQueries({ queryKey })));
  };
  const discardPreview = () => {
    setPreview(undefined);
    setApplyOpen(false);
  };
  const discoveryMutation = useMutation({
    mutationKey: reconciliationKeys.resolve(
      tenderId,
      execution.id,
      state?.id ?? 'unavailable',
      'discovery',
    ),
    mutationFn: async () => {
      if (!state || !proposal) throw new Error('State unavailable');
      const decision: AmendmentDecision = {
        version: 'amendment-review-v1',
        id: crypto.randomUUID(),
        decision: 'accept',
        tender_id: tenderId,
        source_document_id: proposal.source_document_id,
        source_sha256: proposal.source_sha256,
        verification_execution_id: execution.id,
        verification_inputs: inputs,
        proposal_sha256: proposal.proposal_sha256,
        prior_state: refOf(state),
        ...(unresolved && intent === 'update' ? { resolved_intent: 'update' as const } : {}),
        rationale: 'Target discovery',
        reviewed_at: new Date().toISOString(),
        reviewer: 'local_unattributed',
      };
      return resolveAmendment(tenderId, {
        prior_state: refOf(state),
        source_document_ids: docsQuery.data!.map((doc) => doc.id),
        decision,
      });
    },
    retry: false,
    onSuccess: (result) => setDiscovery(result.candidate_target_ids),
    onError: (error) =>
      setApplyError(error instanceof Error ? error.message : 'Target discovery failed.'),
  });
  const previewMutation = useMutation({
    mutationKey: reconciliationKeys.resolve(
      tenderId,
      execution.id,
      state?.id ?? 'unavailable',
      'preview',
    ),
    mutationFn: async () => {
      if (!proposal || !state || !docsQuery.data)
        throw new Error('Reconciliation inputs are unavailable.');
      const metadata_approval = categoryChoice
        ? {
            category:
              categoryChoice === 'unknown'
                ? { action: 'unknown' as const }
                : { action: 'approved' as const, value: categoryChoice },
            normalized: { action: 'unknown' as const },
          }
        : undefined;
      const decision: AmendmentDecision = {
        version: metadata_approval ? 'amendment-review-v2' : 'amendment-review-v1',
        id: crypto.randomUUID(),
        decision: 'accept',
        tender_id: tenderId,
        source_document_id: proposal.source_document_id,
        source_sha256: proposal.source_sha256,
        verification_execution_id: execution.id,
        verification_inputs: inputs,
        proposal_sha256: proposal.proposal_sha256,
        prior_state: refOf(state),
        ...(intent === 'add'
          ? { approved_addition_name: additionName.trim() }
          : { selected_target_id: selectedTarget }),
        ...(unresolved && resolvedIntent ? { resolved_intent: resolvedIntent } : {}),
        rationale: rationale.trim(),
        reviewed_at: new Date().toISOString(),
        reviewer: 'local_unattributed',
        ...(confirmedSupersession ? { supersedes_review_decision_ids: confirmedBlockerIds } : {}),
        ...(metadata_approval ? { metadata_approval } : {}),
      };
      const resolution = await resolveAmendment(tenderId, {
        prior_state: refOf(state),
        source_document_ids: docsQuery.data.map((doc) => doc.id),
        decision,
      });
      return {
        decision,
        resolution,
        blockerSnapshot: {
          status: blockers!.status,
          ids: blockers!.status === 'blocked' ? [...(blockers!.blocking_decision_ids ?? [])] : [],
        },
      };
    },
    retry: false,
    onSuccess: (result) => {
      const currentState = client.getQueryData(reviewKeys.state(tenderId)) as typeof state;
      const currentBlockers = client.getQueryData(
        reconciliationKeys.blockers(tenderId, execution.id),
      ) as typeof blockers;
      const currentBlockerIds =
        currentBlockers?.status === 'blocked' ? currentBlockers.blocking_decision_ids : [];
      if (
        currentState?.id !== result.decision.prior_state.id ||
        currentBlockers?.status !== result.blockerSnapshot.status ||
        !sameIds(currentBlockerIds, result.blockerSnapshot.ids)
      ) {
        setPreview(undefined);
        setApplyOpen(false);
        setPreviewNotice('Preview discarded because the state or blockers changed. Preview again.');
        return;
      }
      setPreview(result);
      setPreviewNotice('');
      setApplyError('');
    },
    onError: (error) =>
      setApplyError(
        error instanceof ApiError
          ? `${error.code}: ${error.message}${decisionErrorExplanation(error.code)}`
          : 'Amendment preview failed.',
      ),
  });
  const applyMutation = useMutation({
    mutationFn: (body: string) => applyAmendment(tenderId, body),
    retry: false,
    onSuccess: async (result: ApplyResult) => {
      lock.current = false;
      resending.current = false;
      setStoredBody(undefined);
      writePendingBody(bodyKey, undefined);
      setApplyError('');
      setApplyOpen(false);
      await client.invalidateQueries({
        queryKey: reconciliationKeys.application(tenderId, execution.id),
      });
      if (result.status === 'applied' && result.resulting_state) {
        setOutcome(`Applied — new state version ${result.resulting_state.version}.`);
        setOutcomeStatus(result.status);
        setOutcomeReason(result.reason_code);
        setNotApplied(false);
        discardPreview();
        await invalidateAfterApply(true);
      } else if (result.status === 'already_applied') {
        setOutcome('This decision was already applied earlier; no new version was created.');
        setOutcomeStatus(result.status);
        setOutcomeReason(result.reason_code);
        setNotApplied(false);
        discardPreview();
        await Promise.all([
          client.invalidateQueries({ queryKey: reviewKeys.state(tenderId) }),
          client.invalidateQueries({ queryKey: reviewKeys.history(tenderId) }),
        ]);
        await Promise.all([
          client.refetchQueries({ queryKey: reviewKeys.state(tenderId) }),
          client.refetchQueries({ queryKey: reviewKeys.history(tenderId) }),
        ]);
      } else {
        setOutcome(`${result.status} — ${result.reason_code}. The amendment was not applied.`);
        setOutcomeStatus(result.status);
        setOutcomeReason(result.reason_code);
        setNotApplied(true);
        if (result.status === 'stale_state') {
          discardPreview();
          const keys = [reviewKeys.state(tenderId), reviewKeys.history(tenderId)];
          await Promise.all(keys.map((queryKey) => client.invalidateQueries({ queryKey })));
          await Promise.all(keys.map((queryKey) => client.refetchQueries({ queryKey })));
        }
        if (
          [
            'review_supersession_mismatch',
            'review_decision_blocks_acceptance',
            'review_supersession_unnecessary',
            'review_history_ambiguous',
          ].includes(result.reason_code)
        ) {
          setSupersede(false);
          discardPreview();
          await client.invalidateQueries({
            queryKey: reconciliationKeys.blockers(tenderId, execution.id),
          });
        }
        if (result.conflict_ids?.length) {
          setConflictIds(result.conflict_ids);
          setConflictOperationCount(result.operation_ids?.length ?? 0);
          setConflictsVisible(true);
          await Promise.all([
            client.invalidateQueries({ queryKey: reviewKeys.conflicts(tenderId) }),
            client.invalidateQueries({ queryKey: reviewKeys.issues(tenderId) }),
          ]);
        }
      }
    },
    onError: async (error) => {
      lock.current = false;
      setApplyOpen(false);
      const isResend = resending.current;
      resending.current = false;
      if (
        !isResend &&
        error instanceof ApiError &&
        error.status >= 400 &&
        error.status < 500 &&
        !['network_error', 'http_error', 'invalid_response'].includes(error.code)
      ) {
        setOutcome(
          `The amendment was not applied. ${error.code}: ${error.message}${decisionErrorExplanation(error.code)}`,
        );
        setOutcomeStatus(error.code);
        setOutcomeReason(error.message);
        setNotApplied(true);
        setStoredBody(undefined);
        writePendingBody(bodyKey, undefined);
        return;
      }
      setOutcome('The application outcome is unknown. State and history are being refreshed.');
      setOutcomeStatus('');
      setOutcomeReason('');
      setNotApplied(false);
      await Promise.all([
        client.invalidateQueries({ queryKey: reviewKeys.state(tenderId) }),
        client.invalidateQueries({ queryKey: reviewKeys.history(tenderId) }),
      ]);
    },
  });
  const submitApply = (body: string, recovery = false) => {
    if (lock.current) return;
    lock.current = true;
    resending.current = recovery;
    applyMutation.mutate(body);
  };
  const conflictsQuery = useConflicts(tenderId, { enabled: conflictsVisible, retry: false });
  const saveConflict = async (
    conflict: ConflictRecord,
    action: string,
    input: string,
    reason: string,
  ) => {
    if (!reason.trim() || (action === 'accept' && !input)) return;
    await decideConflict(tenderId, conflict.id, {
      review: {
        conflict_id: conflict.id,
        action,
        ...(action === 'accept' ? { selected_input_id: input } : {}),
        rationale: reason.trim(),
        reviewer: 'local_unattributed',
        decided_at: new Date().toISOString(),
      },
    });
    await Promise.all([
      client.invalidateQueries({ queryKey: reviewKeys.conflicts(tenderId) }),
      client.invalidateQueries({ queryKey: reviewKeys.issues(tenderId) }),
    ]);
  };
  const allowedTargets = discovery ?? [];

  return (
    <section className="space-y-4 border-t pt-4" aria-label="Amendment reconciliation">
      <h3 ref={heading} tabIndex={-1} className="font-semibold">
        Amendment reconciliation
      </h3>
      {proposalQuery.isPending && <p role="status">Loading amendment proposal…</p>}
      {proposalQuery.isError && (
        <p role="alert">
          {proposalQuery.error instanceof ApiError
            ? proposalQuery.error.message
            : 'Amendment proposal could not be loaded.'}
        </p>
      )}
      {proposal && (
        <section className="space-y-2 rounded-md border bg-card p-3">
          <h4 className="font-medium">
            Extracted amendment proposal —{' '}
            {applicationComplete
              ? 'applied'
              : applicationAllowsAction
                ? 'unverified candidate, not applied'
                : 'unverified candidate'}
          </h4>
          <p>Intent: {proposal.proposal.intent}</p>
          <p>Target description: {proposal.proposal.target_description ?? 'unknown'}</p>
          <p>Previous value: {proposal.proposal.previous_value ?? 'unknown'}</p>
          <p>Proposed value: {proposal.proposal.proposed_value ?? 'unknown'}</p>
          <p className="font-mono text-xs break-all">
            Proposal SHA-256: {proposal.proposal_sha256}
          </p>
        </section>
      )}
      {applicationQuery.isPending && (
        <p role="status">Checking whether this proposal has already been applied…</p>
      )}
      {applicationQuery.isError && (
        <p role="alert">Application status is unavailable. Preview is unavailable.</p>
      )}
      {application?.status === 'ambiguous' && (
        <p role="alert">Application identity is ambiguous. Preview is unavailable.</p>
      )}
      {application?.status === 'applied' &&
        (application.applications ?? []).map((item) => (
          <div
            key={item.change_id}
            role="status"
            className="space-y-1 rounded-md border bg-card p-3"
          >
            <p>Already applied in state version {item.resulting_state.version}.</p>
            <p className="break-all">Applying decision ID: {item.decision_id}</p>
            <Link
              to="/tenders/$tenderId/current-state"
              params={{ tenderId }}
              search={{ revision: undefined, item: undefined }}
            >
              Current state
            </Link>
          </div>
        ))}
      {blockersQuery.isPending && <p role="status">Checking effective review blockers…</p>}
      {blockersQuery.isError && (
        <p role="alert">
          {blockersQuery.error instanceof ApiError
            ? blockersQuery.error.message
            : 'Review blockers could not be loaded.'}
        </p>
      )}
      {blockers?.status === 'ambiguous' && (
        <p role="alert">Review history is ambiguous. Preview is unavailable.</p>
      )}
      {blockers?.status === 'blocked' && (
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
              {decision.verification_execution_id !== execution.id && (
                <p>Recorded on another execution with identical inputs.</p>
              )}
            </article>
          ))}
          {application?.status !== 'applied' && (
            <label className="flex items-start gap-2">
              <Checkbox
                aria-label={`Supersede these ${ids.length} decisions for this application only; history is kept`}
                checked={supersede}
                disabled={outcomePending || applicationComplete || !applicationAllowsAction}
                onCheckedChange={(checked) => {
                  const selected = checked === true;
                  setSupersede(selected);
                  setConfirmedBlockerIds(selected ? [...ids] : undefined);
                  setBlockerSetChanged(false);
                  discardPreview();
                }}
              />
              <span>
                Supersede these {ids.length} decisions for this application only; history is kept
              </span>
            </label>
          )}
          {blockerSetChanged && !outcomePending && (
            <p role="alert">The blocker set changed and must be reviewed again.</p>
          )}
        </div>
      )}
      {!applicationComplete && (
        <section className="space-y-2 border-t pt-4" aria-label="Amendment review status">
          {applicationQuery.isPending ? (
            <p>Decision form unavailable while application status loads.</p>
          ) : applicationQuery.isError ? (
            <p>Decision form unavailable because application status could not be loaded.</p>
          ) : application?.status === 'ambiguous' ? (
            <p>Decision form unavailable because application status is ambiguous.</p>
          ) : application?.status === 'applied' ? (
            <p>
              Already applied in state v{application.applications?.[0]?.resulting_state.version};
              further decisions are not offered because they cannot change the applied state.
            </p>
          ) : (
            <form
              className="space-y-3"
              onSubmit={(event) => {
                event.preventDefault();
                const rationale = reviewRationale.trim();
                if (!reviewChoice || !rationale) {
                  setReviewError('Choose Reject or Defer and enter a rationale.');
                  return;
                }
                setReviewError('');
                setReviewNotice('');
                reviewMutation.mutate({
                  decision: reviewChoice,
                  rationale,
                  decided_at: new Date().toISOString(),
                });
              }}
            >
              <h4 className="font-medium">Record amendment review decision</h4>
              <fieldset
                className="flex gap-4"
                disabled={reviewMutation.isPending}
                aria-describedby={
                  reviewError ? `amendment-review-error-${execution.id}` : undefined
                }
              >
                <legend>Decision</legend>
                {(['reject', 'defer'] as const).map((choice) => (
                  <label key={choice} className="inline-flex items-center gap-2">
                    <input
                      type="radio"
                      name={`amendment-review-${execution.id}`}
                      value={choice}
                      checked={reviewChoice === choice}
                      onChange={() => setReviewChoice(choice)}
                    />
                    {choice === 'reject' ? 'Reject' : 'Defer'}
                  </label>
                ))}
              </fieldset>
              <label className="block space-y-1 text-sm">
                Why reject or defer?
                <textarea
                  className="min-h-20 w-full rounded-md border bg-card p-2"
                  value={reviewRationale}
                  disabled={reviewMutation.isPending}
                  aria-describedby={
                    reviewError ? `amendment-review-error-${execution.id}` : undefined
                  }
                  onChange={(event) => setReviewRationale(event.target.value)}
                />
              </label>
              {reviewError && (
                <p id={`amendment-review-error-${execution.id}`} role="alert">
                  {reviewError}
                </p>
              )}
              {reviewNotice && <p role="status">{reviewNotice}</p>}
              <Button
                type="submit"
                disabled={reviewMutation.isPending || !reviewChoice || !reviewRationale.trim()}
              >
                {reviewMutation.isPending ? 'Recording…' : 'Record decision'}
              </Button>
            </form>
          )}
        </section>
      )}
      {stateQuery.isPending && <p role="status">Loading prior state…</p>}
      {stateQuery.isError &&
        (stateQuery.error instanceof ApiError && stateQuery.error.code === 'baseline_missing' ? (
          <p>A baseline is required before an amendment can be applied.</p>
        ) : (
          <p role="alert">Prior state could not be loaded.</p>
        ))}
      {proposal && !unresolved && intent && !['add', 'update', 'remove'].includes(intent) && (
        <p>This proposal intent cannot be applied through amendment reconciliation.</p>
      )}
      {!applicationComplete && proposal && unresolved && (
        <fieldset className="space-y-2">
          <legend className="font-medium">How does this amendment change the tender?</legend>
          <p className="text-sm text-muted-foreground">
            The extraction did not classify this as an addition or an update
            {proposal.proposal.issue ? `: ${proposal.proposal.issue}` : '.'} Your choice is a human
            decision. The applied value is the verified quote, not model text:{' '}
            {verifiedQuote ? <q>{verifiedQuote}</q> : 'unavailable'}
          </p>
          {(
            [
              ['update', 'Updates an existing requirement'],
              ['add', 'Adds a new requirement'],
            ] as const
          ).map(([value, label]) => (
            <label key={value} className="flex items-center gap-2">
              <input
                type="radio"
                name={`resolved-intent-${execution.id}`}
                checked={resolvedIntent === value}
                disabled={outcomePending || !applicationAllowsAction || !verifiedQuote}
                onChange={() => {
                  setResolvedIntent(value);
                  setSelectedTarget('');
                  setDiscovery(undefined);
                  discardPreview();
                }}
              />
              {label}
            </label>
          ))}
        </fieldset>
      )}
      {!applicationComplete && state && proposal && ['update', 'remove'].includes(intent ?? '') && (
        <div className="space-y-2">
          <Button
            type="button"
            variant="outline"
            disabled={
              outcomePending ||
              !applicationAllowsAction ||
              applicationComplete ||
              !docsQuery.isSuccess ||
              discoveryMutation.isPending
            }
            onClick={() => discoveryMutation.mutate()}
          >
            Find server-matched targets
          </Button>
          {discoveryMutation.isError && <p role="alert">{applyError}</p>}
          {discovery && (
            <fieldset className="space-y-2">
              <legend>Server-matched target</legend>
              {allowedTargets.length === 0 ? (
                <p>No server-matched target exists.</p>
              ) : (
                allowedTargets.map((id) => {
                  const req = state.requirements.find((item) => item.id === id);
                  return req ? (
                    <label key={id} className="flex items-start gap-2">
                      <input
                        type="radio"
                        name={`target-${execution.id}`}
                        checked={selectedTarget === id}
                        disabled={outcomePending || applicationComplete || !applicationAllowsAction}
                        onChange={() => {
                          setSelectedTarget(id);
                          discardPreview();
                        }}
                      />
                      <span>
                        {req.name} <span className="font-mono text-xs break-all">{id}</span>
                      </span>
                    </label>
                  ) : (
                    <p key={id} className="break-all">
                      Server target {id} is not in the selected state.
                    </p>
                  );
                })
              )}
            </fieldset>
          )}
        </div>
      )}
      {!applicationComplete && intent === 'add' && (
        <div className="space-y-1">
          <Label htmlFor={`addition-name-${execution.id}`}>Approved requirement name</Label>
          <Input
            id={`addition-name-${execution.id}`}
            value={additionName}
            disabled={outcomePending || applicationComplete || !applicationAllowsAction}
            onChange={(event) => {
              setAdditionName(event.target.value);
              discardPreview();
            }}
          />
        </div>
      )}
      {!applicationComplete && ['add', 'update'].includes(intent ?? '') && (
        <div className="space-y-1">
          <Label id={`amendment-category-label-${execution.id}`}>
            Requirement category — human decision, distinct from accepting the proposed value
          </Label>
          <Select
            value={categoryChoice || 'omit'}
            onValueChange={(value) => {
              setCategoryChoice(value === 'omit' ? '' : value);
              discardPreview();
            }}
            disabled={outcomePending || applicationComplete || !applicationAllowsAction}
          >
            <SelectTrigger
              id={`amendment-category-${execution.id}`}
              aria-labelledby={`amendment-category-label-${execution.id}`}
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
      )}
      {!applicationComplete && proposal && ['add', 'update', 'remove'].includes(intent ?? '') && (
        <div className="space-y-1">
          <Label htmlFor={`amendment-rationale-${execution.id}`}>Rationale</Label>
          <textarea
            id={`amendment-rationale-${execution.id}`}
            className="min-h-20 w-full rounded-md border bg-card p-2"
            value={rationale}
            disabled={outcomePending || applicationComplete || !applicationAllowsAction}
            onChange={(event) => {
              setRationale(event.target.value);
              discardPreview();
            }}
          />
        </div>
      )}
      {docsQuery.isPending && <p role="status">Loading all source documents…</p>}
      {docsQuery.isError && (
        <p role="alert">All source documents could not be loaded; preview is unavailable.</p>
      )}
      {!applicationComplete && (
        <Button
          type="button"
          disabled={
            outcomePending ||
            applicationComplete ||
            !isReady ||
            !proposal ||
            !state ||
            !canTarget ||
            !rationale.trim() ||
            previewMutation.isPending ||
            (['update', 'remove'].includes(intent ?? '') && !discovery?.includes(selectedTarget)) ||
            !['add', 'update', 'remove'].includes(intent ?? '')
          }
          onClick={() => {
            if (!outcomePending) setOutcome('');
            setApplyError('');
            previewMutation.mutate();
          }}
        >
          {previewMutation.isPending ? 'Previewing…' : 'Preview amendment'}
        </Button>
      )}
      {previewMutation.isError && (
        <p role="alert">
          {previewMutation.error instanceof ApiError ? previewMutation.error.message : applyError}
        </p>
      )}
      {previewNotice && !outcomePending && <p role="status">{previewNotice}</p>}
      {!applicationComplete && preview && !outcomePending && applicationAllowsAction && (
        <section className="space-y-2 rounded-md border bg-card p-3">
          <p>Resolution status: {preview.resolution.status}</p>
          <p>Reason: {preview.resolution.reason}</p>
          {preview.resolution.status === 'resolved' && preview.resolution.accepted && (
            <div>
              <h4>Proposed operation (not applied)</h4>
              <p>Kind: {preview.resolution.accepted.operation.kind}</p>
              <p>
                Target ID: {preview.resolution.accepted.operation.target_requirement_id ?? 'none'}
              </p>
              <p>
                {preview.resolution.accepted.operation.kind === 'add'
                  ? 'Requirement name: '
                  : 'Target name: '}
                {state?.requirements.find(
                  (x) => x.id === preview.resolution?.accepted?.operation.target_requirement_id,
                )?.name ??
                  preview.resolution.accepted.operation.requirement?.name ??
                  'unknown'}
              </p>
              {preview.resolution.accepted.operation.kind === 'remove' ? (
                <p>The requirement will be removed.</p>
              ) : (
                <p>
                  New value:{' '}
                  {String(
                    preview.resolution.accepted.operation.kind === 'add'
                      ? (preview.resolution.accepted.operation.requirement?.value.value ??
                          'unknown')
                      : (preview.resolution.accepted.operation.new_value?.value ?? 'unknown'),
                  )}
                </p>
              )}
              <p>Evidence quote: {preview.resolution.evidence?.quote ?? 'unknown'}</p>
            </div>
          )}
          {preview.resolution.status === 'resolved' &&
            isPreconditions(preview.resolution.preconditions) && (
              <Button
                id={`apply-amendment-${execution.id}`}
                type="button"
                onClick={(event) => {
                  opener.current = event.currentTarget;
                  setApplyOpen(true);
                }}
              >
                Apply amendment
              </Button>
            )}
        </section>
      )}
      {applyError && !previewMutation.isError && <p role="alert">{applyError}</p>}
      {outcomePending ? (
        <p role="status">
          The application outcome is unknown. A changed state version does not prove whether it was
          applied. The only safe action is to resend the identical request.
        </p>
      ) : (
        outcome && <p role="status">{outcome}</p>
      )}
      {outcomeStatus && <p>Status: {outcomeStatus}</p>}
      {outcomeReason && (
        <p>
          Reason code: {outcomeReason}
          {decisionErrorExplanation(outcomeReason)}
        </p>
      )}
      {notApplied && <p>The amendment was not applied.</p>}
      {applicationComplete && (
        <p>This proposal was applied; a new preview would create a different operation.</p>
      )}
      {outcome.startsWith('Applied —') && (
        <Link
          to="/tenders/$tenderId/current-state"
          params={{ tenderId }}
          search={{ revision: undefined, item: undefined }}
        >
          Current state
        </Link>
      )}
      {outcomePending && storedBody && (
        <Button
          type="button"
          variant="outline"
          disabled={applyMutation.isPending}
          onClick={() => submitApply(storedBody, true)}
        >
          Resend the identical request
        </Button>
      )}
      {conflictsVisible && (
        <AmendmentConflicts
          conflicts={(conflictsQuery.data ?? []).filter((item) => conflictIds.includes(item.id))}
          loading={conflictsQuery.isPending}
          error={conflictsQuery.isError}
          singleOperation={conflictOperationCount === 1}
          onSave={saveConflict}
        />
      )}
      <Dialog open={applyOpen && applicationAllowsAction} onOpenChange={setApplyOpen}>
        <DialogContent
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            window.setTimeout(() => {
              const target = opener.current?.isConnected ? opener.current : heading.current;
              target?.focus();
            }, 0);
          }}
        >
          <DialogTitle>Confirm amendment application</DialogTitle>
          <DialogDescription>
            This appends a new authoritative version to state version{' '}
            {preview?.decision.prior_state.version} (state{' '}
            <span className="font-mono break-all">{preview?.decision.prior_state.id}</span>).
          </DialogDescription>
          <Button
            type="button"
            disabled={applyMutation.isPending}
            onClick={() => {
              if (!preview || !isPreconditions(preview.resolution.preconditions)) return;
              const body = JSON.stringify({
                expected: preview.decision.prior_state,
                decisions: [preview.decision],
                preconditions: [preview.resolution.preconditions],
              });
              writePendingBody(bodyKey, body);
              setStoredBody(body);
              submitApply(body);
            }}
          >
            {applyMutation.isPending ? 'Applying…' : 'Confirm apply'}
          </Button>
        </DialogContent>
      </Dialog>
    </section>
  );
}

function AmendmentConflicts({
  conflicts,
  loading,
  error,
  singleOperation,
  onSave,
}: {
  conflicts: ConflictRecord[];
  loading: boolean;
  error: boolean;
  singleOperation: boolean;
  onSave: (
    conflict: ConflictRecord,
    action: string,
    input: string,
    reason: string,
  ) => Promise<void>;
}) {
  const [drafts, setDrafts] = useState<
    Record<string, { action: string; input: string; reason: string }>
  >({});
  const locks = useRef(new Set<string>());
  const [pending, setPending] = useState<string[]>([]);
  const [messages, setMessages] = useState<
    Record<string, { role: 'alert' | 'status'; text: string }>
  >({});
  if (loading) return <p role="status">Loading amendment conflicts…</p>;
  if (error) return <p role="alert">Amendment conflicts could not be loaded.</p>;
  const rows = conflicts.filter((item) => item.kind === 'amendment');
  return (
    <section className="space-y-3">
      <h4 className="font-medium">Amendment conflicts</h4>
      {rows.map((conflict) => {
        const snapshot = conflict.snapshot;
        const reference = isRecord(snapshot.reference) ? snapshot.reference : {};
        const inputs = Array.isArray(snapshot.inputs) ? snapshot.inputs.filter(isRecord) : [];
        const current = drafts[conflict.id] ?? { action: '', input: '', reason: '' };
        const conflictCode = String(reference.conflict_code ?? 'unknown');
        const targetId = String(reference.target_requirement_id ?? 'unknown');
        const recordDecision = async () => {
          if (locks.current.has(conflict.id)) return;
          locks.current.add(conflict.id);
          setPending((old) => [...old, conflict.id]);
          setMessages((old) => {
            const next = { ...old };
            delete next[conflict.id];
            return next;
          });
          try {
            await onSave(conflict, current.action, current.input, current.reason);
            setMessages((old) => ({
              ...old,
              [conflict.id]: { role: 'status', text: 'Conflict decision recorded.' },
            }));
          } catch (error) {
            setMessages((old) => ({
              ...old,
              [conflict.id]: {
                role: 'alert',
                text:
                  error instanceof Error
                    ? error.message
                    : 'Conflict decision could not be recorded.',
              },
            }));
          } finally {
            locks.current.delete(conflict.id);
            setPending((old) => old.filter((id) => id !== conflict.id));
          }
        };
        return (
          <article key={conflict.id} className="space-y-2 border-t pt-3">
            <p>Code: {conflictCode}</p>
            {singleOperation && (
              <p>
                Accepting the only input records a decision but does not repair the failed
                precondition; refresh state and preview again.
              </p>
            )}
            <p className="break-all">Target requirement ID: {targetId}</p>
            <fieldset>
              <legend>Choose an explicit conflict decision</legend>
              {['accept', 'reject', 'defer'].map((action) => (
                <label key={action} className="mr-3">
                  <input
                    type="radio"
                    name={`amendment-conflict-${conflict.id}`}
                    checked={current.action === action}
                    onChange={() =>
                      setDrafts((old) => ({ ...old, [conflict.id]: { ...current, action } }))
                    }
                  />{' '}
                  {action}
                </label>
              ))}
            </fieldset>
            {inputs.map((input) => {
              const id = String(input.input_id ?? '');
              return (
                <div key={id} className="break-all">
                  <p>Operation ID: {id}</p>
                  {current.action === 'accept' && (
                    <label>
                      <input
                        type="radio"
                        name={`amendment-input-${conflict.id}`}
                        checked={current.input === id}
                        onChange={() =>
                          setDrafts((old) => ({
                            ...old,
                            [conflict.id]: { ...current, input: id },
                          }))
                        }
                      />{' '}
                      Accept operation ID: {id}
                    </label>
                  )}
                </div>
              );
            })}
            <Label htmlFor={`conflict-rationale-${conflict.id}`}>Rationale</Label>
            <textarea
              id={`conflict-rationale-${conflict.id}`}
              className="min-h-16 w-full rounded-md border bg-card p-2"
              value={current.reason}
              onChange={(event) =>
                setDrafts((old) => ({
                  ...old,
                  [conflict.id]: { ...current, reason: event.target.value },
                }))
              }
            />
            <Button
              type="button"
              disabled={
                pending.includes(conflict.id) ||
                !current.action ||
                !current.reason.trim() ||
                (current.action === 'accept' && !current.input)
              }
              onClick={() => void recordDecision()}
            >
              {pending.includes(conflict.id) ? 'Recording…' : 'Record conflict decision'}
            </Button>
            {messages[conflict.id] && (
              <p role={messages[conflict.id].role}>{messages[conflict.id].text}</p>
            )}
          </article>
        );
      })}
      {!rows.length && <p>No amendment conflicts found.</p>}
    </section>
  );
}
