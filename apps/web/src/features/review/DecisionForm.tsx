import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { ApiError } from '@/lib/api/client';
import { Button } from '@/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import type { ExtractionArtifact, ProcurementCategory } from '@/features/documents/types';
import type { VerificationExecution } from '@/features/verification/types';
import { verificationKeys } from '@/features/verification/api';
import { recordDecision, reviewKeys } from './api';
import { AmendmentReconciliation } from '@/features/reconciliation/AmendmentReconciliation';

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
  const eligible =
    execution.policy.status === 'eligible_for_human_decision' &&
    execution.verification.resolution.status === 'resolved' &&
    execution.verification.source_match.status === 'unique' &&
    ((execution.verification.semantic.status === 'supported' &&
      !!execution.verification.semantic.rule_id) ||
      (execution.policy.reason === 'source_matched_text_requires_human_judgment' &&
        execution.verification.semantic.status === 'unsupported')) &&
    execution.verification.inputs.document_kind === 'original';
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
