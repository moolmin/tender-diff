import type { MouseEvent } from 'react';
import { Link } from '@tanstack/react-router';
import { DemoRestrictedButton } from '@/components/demo/DemoRestricted';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import type { State } from '@/features/review/types';
import { isPreconditions } from './api';
import type { AmendmentDecision, Resolution } from './types';
import { decisionErrorExplanation } from './utils';

type Preview = { decision: AmendmentDecision; resolution: Resolution };

export function AmendmentPreview({
  preview,
  state,
  executionId,
  onApply,
}: {
  preview: Preview;
  state: State | undefined;
  executionId: string;
  onApply: (event: MouseEvent<HTMLButtonElement>) => void;
}) {
  return (
    <section className="space-y-2 rounded-md border bg-card p-3">
      <p>Resolution status: {preview.resolution.status}</p>
      <p>Reason: {preview.resolution.reason}</p>
      {preview.resolution.status === 'resolved' && preview.resolution.accepted && (
        <div>
          <h4>Proposed operation (not applied)</h4>
          <p>Kind: {preview.resolution.accepted.operation.kind}</p>
          <p>Target ID: {preview.resolution.accepted.operation.target_requirement_id ?? 'none'}</p>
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
                  ? (preview.resolution.accepted.operation.requirement?.value.value ?? 'unknown')
                  : (preview.resolution.accepted.operation.new_value?.value ?? 'unknown'),
              )}
            </p>
          )}
          <p>Evidence quote: {preview.resolution.evidence?.quote ?? 'unknown'}</p>
        </div>
      )}
      {preview.resolution.status === 'resolved' &&
        isPreconditions(preview.resolution.preconditions) && (
          <DemoRestrictedButton
            id={`apply-amendment-${executionId}`}
            type="button"
            onClick={onApply}
          >
            Apply amendment
          </DemoRestrictedButton>
        )}
    </section>
  );
}

export function ApplicationOutcome({
  tenderId,
  outcomePending,
  outcome,
  outcomeStatus,
  outcomeReason,
  notApplied,
  applicationComplete,
  storedBody,
  applying,
  onResend,
}: {
  tenderId: string;
  outcomePending: boolean;
  outcome: string;
  outcomeStatus: string;
  outcomeReason: string;
  notApplied: boolean;
  applicationComplete: boolean;
  storedBody: string | undefined;
  applying: boolean;
  onResend: (body: string) => void;
}) {
  // A fragment keeps these messages direct children of the panel's spaced section.
  return (
    <>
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
        <DemoRestrictedButton
          type="button"
          variant="outline"
          disabled={applying}
          onClick={() => onResend(storedBody)}
        >
          Resend the identical request
        </DemoRestrictedButton>
      )}
    </>
  );
}

export function ApplyConfirmDialog({
  open,
  preview,
  applying,
  onOpenChange,
  onConfirm,
  restoreFocus,
}: {
  open: boolean;
  preview: Preview | undefined;
  applying: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
  restoreFocus: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          window.setTimeout(restoreFocus, 0);
        }}
      >
        <DialogTitle>Confirm amendment application</DialogTitle>
        <DialogDescription>
          This appends a new authoritative version to state version{' '}
          {preview?.decision.prior_state.version} (state{' '}
          <span className="font-mono break-all">{preview?.decision.prior_state.id}</span>).
        </DialogDescription>
        <DemoRestrictedButton type="button" disabled={applying} onClick={onConfirm}>
          {applying ? 'Applying…' : 'Confirm apply'}
        </DemoRestrictedButton>
      </DialogContent>
    </Dialog>
  );
}
