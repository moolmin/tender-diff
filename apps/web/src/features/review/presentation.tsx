import { Check, CircleDashed, TriangleAlert, X } from 'lucide-react';

export function DecisionLabel({ kind }: { kind: string }) {
  const Icon = kind === 'accept' ? Check : kind === 'reject' ? X : CircleDashed;
  return (
    <span className="inline-flex items-center gap-1">
      <Icon aria-hidden="true" className="size-4" />
      {kind}
    </span>
  );
}
export const conflictStatus = (status: string) => (status === 'open' ? 'Open' : 'Resolved');
export function ConflictStatus({ status }: { status: string }) {
  const Icon = status === 'open' ? TriangleAlert : status === 'resolved' ? Check : CircleDashed;
  const label =
    status === 'open' ? 'Open' : status === 'resolved' ? 'Resolved' : 'Status unavailable';
  return (
    <span className="inline-flex items-center gap-1">
      <Icon aria-hidden="true" className="size-4" />
      {label}
    </span>
  );
}
