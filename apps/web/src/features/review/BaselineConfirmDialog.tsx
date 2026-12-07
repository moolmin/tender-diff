import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import type { VerificationExecution } from '@/features/verification/types';
import type { BaselineConflict, BaselineRequest, ReviewDecision } from './types';

export function BaselineConfirmDialog({
  confirmOpen,
  pending,
  selectedDecisions,
  confirmDisabled,
  onOpenChange,
  onCancel,
  onConfirm,
}: {
  confirmOpen: boolean;
  pending?: { request: BaselineRequest; conflicts: BaselineConflict[] };
  selectedDecisions: { execution: VerificationExecution; item: ReviewDecision }[];
  confirmDisabled: boolean;
  onOpenChange: (open: boolean) => void;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <Dialog open={confirmOpen} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogTitle>Confirm baseline establishment</DialogTitle>
        <DialogDescription>
          A baseline can be established only once for this tender; this cannot be undone or
          repeated. Only the listed accepted decisions are included. Unselected candidates remain
          unresolved. Original candidates accepted later cannot enter tender state through baseline.
          Conflicting values are returned for review instead of being chosen.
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
        <Button variant="outline" onClick={onCancel}>
          Cancel
        </Button>
        <Button className="ml-2" disabled={confirmDisabled} onClick={onConfirm}>
          Confirm baseline
        </Button>
      </DialogContent>
    </Dialog>
  );
}
