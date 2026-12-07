import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { useEffect, useRef, useState } from 'react';
import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';
import { apiErrorMessage } from '@/lib/api/client';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { decideConflict, reviewKeys, useConflicts, useTenderState } from '@/features/review/api';
import type { ConflictRecord } from '@/features/review/types';
import { verificationKeys } from '@/features/verification/api';
import { analysisKeys } from '@/features/analysis/api';
import type { VerificationExecution } from '@/features/verification/types';
import { ApiError } from '@/lib/api/client';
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
import type { AmendmentDecision, ApplyResult, Resolution } from './types';
import { AmendmentConflicts } from './AmendmentConflicts';
import { CategorySelect, TargetDiscovery } from './AmendmentDecisionFields';
import { AmendmentPreview, ApplicationOutcome, ApplyConfirmDialog } from './AmendmentApplication';
import { AmendmentReviewForm, useAmendmentReviewDecision } from './AmendmentReviewForm';
import { BlockingDecisions } from './BlockingDecisions';
import {
  decisionErrorExplanation,
  pendingBodyKey,
  readPendingBody,
  refOf,
  sameIds,
  writePendingBody,
} from './utils';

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
  const review = useAmendmentReviewDecision(tenderId, execution.id);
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
        <p role="alert">
          {apiErrorMessage(
            applicationQuery.error,
            'Application status is unavailable. Preview is unavailable.',
          )}
        </p>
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
        <BlockingDecisions
          blockers={blockers}
          application={application}
          appliedSupersededIds={appliedSupersededIds}
          executionId={execution.id}
          ids={ids}
          supersede={supersede}
          supersedeDisabled={outcomePending || applicationComplete || !applicationAllowsAction}
          blockerSetChanged={blockerSetChanged && !outcomePending}
          onSupersedeChange={(selected) => {
            setSupersede(selected);
            setConfirmedBlockerIds(selected ? [...ids] : undefined);
            setBlockerSetChanged(false);
            discardPreview();
          }}
        />
      )}
      {!applicationComplete && (
        <AmendmentReviewForm
          executionId={execution.id}
          application={application}
          applicationQuery={applicationQuery}
          review={review}
        />
      )}
      {stateQuery.isPending && <p role="status">Loading prior state…</p>}
      {stateQuery.isError &&
        (stateQuery.error instanceof ApiError && stateQuery.error.code === 'baseline_missing' ? (
          <p>A baseline is required before an amendment can be applied.</p>
        ) : (
          <p role="alert">
            {apiErrorMessage(stateQuery.error, 'Prior state could not be loaded.')}
          </p>
        ))}
      {proposal && !unresolved && intent && !['add', 'update', 'remove'].includes(intent) && (
        <p>This proposal intent cannot be applied through amendment reconciliation.</p>
      )}
      {!isDemoMode() && !applicationComplete && proposal && unresolved && (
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
        <TargetDiscovery
          state={state}
          executionId={execution.id}
          discovery={discovery}
          selectedTarget={selectedTarget}
          discoverDisabled={
            outcomePending ||
            !applicationAllowsAction ||
            applicationComplete ||
            !docsQuery.isSuccess ||
            discoveryMutation.isPending
          }
          discoveryFailed={discoveryMutation.isError}
          applyError={applyError}
          inputsDisabled={outcomePending || applicationComplete || !applicationAllowsAction}
          onDiscover={() => discoveryMutation.mutate()}
          onSelectTarget={(id) => {
            setSelectedTarget(id);
            discardPreview();
          }}
        />
      )}
      {!isDemoMode() && !applicationComplete && intent === 'add' && (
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
      {!isDemoMode() && !applicationComplete && ['add', 'update'].includes(intent ?? '') && (
        <CategorySelect
          executionId={execution.id}
          categoryChoice={categoryChoice}
          disabled={outcomePending || applicationComplete || !applicationAllowsAction}
          onCategoryChange={(category) => {
            setCategoryChoice(category);
            discardPreview();
          }}
        />
      )}
      {!isDemoMode() &&
        !applicationComplete &&
        proposal &&
        ['add', 'update', 'remove'].includes(intent ?? '') && (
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
        <p role="alert">
          {apiErrorMessage(
            docsQuery.error,
            'All source documents could not be loaded; preview is unavailable.',
          )}
        </p>
      )}
      {!applicationComplete && (
        <DemoRestrictedButton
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
        </DemoRestrictedButton>
      )}
      {isDemoMode() && !applicationComplete && !preview && (
        <DemoRestrictedButton type="button">Apply amendment</DemoRestrictedButton>
      )}
      {previewMutation.isError && (
        <p role="alert">
          {previewMutation.error instanceof ApiError ? previewMutation.error.message : applyError}
        </p>
      )}
      {previewNotice && !outcomePending && <p role="status">{previewNotice}</p>}
      {!applicationComplete && preview && !outcomePending && applicationAllowsAction && (
        <AmendmentPreview
          preview={preview}
          state={state}
          executionId={execution.id}
          onApply={(event) => {
            opener.current = event.currentTarget;
            setApplyOpen(true);
          }}
        />
      )}
      {applyError && !previewMutation.isError && <p role="alert">{applyError}</p>}
      <ApplicationOutcome
        tenderId={tenderId}
        outcomePending={outcomePending}
        outcome={outcome}
        outcomeStatus={outcomeStatus}
        outcomeReason={outcomeReason}
        notApplied={notApplied}
        applicationComplete={applicationComplete}
        storedBody={storedBody}
        applying={applyMutation.isPending}
        onResend={(body) => submitApply(body, true)}
      />
      {conflictsVisible && (
        <AmendmentConflicts
          conflicts={(conflictsQuery.data ?? []).filter((item) => conflictIds.includes(item.id))}
          loading={conflictsQuery.isPending}
          error={conflictsQuery.error}
          singleOperation={conflictOperationCount === 1}
          onSave={saveConflict}
        />
      )}
      <ApplyConfirmDialog
        open={applyOpen && applicationAllowsAction}
        preview={preview}
        applying={applyMutation.isPending}
        onOpenChange={setApplyOpen}
        restoreFocus={() => {
          const target = opener.current?.isConnected ? opener.current : heading.current;
          target?.focus();
        }}
        onConfirm={() => {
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
      />
    </section>
  );
}
