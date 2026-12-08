import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { recordDecision } from '@/features/review/api';
import { verificationKeys } from '@/features/verification/api';
import { ApiError } from '@/lib/api/client';
import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';
import { reconciliationKeys } from './api';
import type { AmendmentApplication } from './types';

// Called by the reconciliation panel, not the form, so a draft survives the form being
// hidden while application status reloads.
export function useAmendmentReviewDecision(tenderId: string, executionId: string) {
  const client = useQueryClient();
  const [reviewChoice, setReviewChoice] = useState('');
  const [reviewRationale, setReviewRationale] = useState('');
  const [reviewError, setReviewError] = useState('');
  const [reviewNotice, setReviewNotice] = useState('');
  const reviewMutation = useMutation({
    mutationFn: (body: { decision: string; rationale: string; decided_at: string }) =>
      recordDecision(tenderId, executionId, body),
    retry: false,
    onSuccess: async () => {
      setReviewChoice('');
      setReviewRationale('');
      setReviewError('');
      setReviewNotice('Decision recorded.');
      await Promise.all([
        client.invalidateQueries({ queryKey: verificationKeys.decisions(tenderId, executionId) }),
        client.invalidateQueries({ queryKey: ['tenders', tenderId, 'executions'] }),
        client.invalidateQueries({
          queryKey: reconciliationKeys.application(tenderId, executionId),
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
          queryKey: verificationKeys.decisions(tenderId, executionId),
        });
      } else
        setReviewError(
          error instanceof ApiError ? error.message : 'The decision could not be recorded.',
        );
    },
  });
  return {
    reviewChoice,
    setReviewChoice,
    reviewRationale,
    setReviewRationale,
    reviewError,
    setReviewError,
    reviewNotice,
    setReviewNotice,
    reviewMutation,
  };
}

export function AmendmentReviewForm({
  executionId,
  application,
  applicationQuery,
  review,
}: {
  executionId: string;
  application: AmendmentApplication | undefined;
  applicationQuery: { isPending: boolean; isError: boolean };
  review: ReturnType<typeof useAmendmentReviewDecision>;
}) {
  const {
    reviewChoice,
    setReviewChoice,
    reviewRationale,
    setReviewRationale,
    reviewError,
    setReviewError,
    reviewNotice,
    setReviewNotice,
    reviewMutation,
  } = review;
  return (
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
      ) : isDemoMode() ? (
        <div className="space-y-2">
          <p className="text-sm text-muted-foreground">
            Recorded decisions remain available above; new review decisions are unavailable in the
            demo.
          </p>
          <DemoRestrictedButton size="sm">Record decision</DemoRestrictedButton>
        </div>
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
            aria-describedby={reviewError ? `amendment-review-error-${executionId}` : undefined}
          >
            <legend>Decision</legend>
            {(['reject', 'defer'] as const).map((choice) => (
              <label key={choice} className="inline-flex items-center gap-2">
                <input
                  type="radio"
                  name={`amendment-review-${executionId}`}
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
              aria-describedby={reviewError ? `amendment-review-error-${executionId}` : undefined}
              onChange={(event) => setReviewRationale(event.target.value)}
            />
          </label>
          {reviewError && (
            <p id={`amendment-review-error-${executionId}`} role="alert">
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
  );
}
