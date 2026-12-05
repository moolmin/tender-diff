import { Skeleton } from '@/components/ui/skeleton';
import { DecisionLabel } from './presentation';

export type DecisionHistoryItem = {
  id: string;
  decision: { decision: string; rationale: string; decided_at?: string; reviewer?: string };
};
export function DecisionHistory({
  decisions,
  loading,
  error,
}: {
  decisions: DecisionHistoryItem[];
  loading: boolean;
  error: string;
}) {
  if (loading) return <Skeleton className="h-6 w-48" />;
  if (error) return <p role="alert">{error}</p>;
  if (!decisions.length) return <p>No review decisions recorded</p>;
  return (
    <div>
      <p className="text-xs text-muted-foreground">
        Retrieval order; not chronological. The server determines the effective decision.
      </p>
      {decisions.length > 1 && <p>Multiple decisions are recorded for this execution.</p>}
      <ul>
        {decisions.map((item) => (
          <li key={item.id}>
            <DecisionLabel kind={item.decision.decision} /> · {item.decision.rationale} ·{' '}
            {item.decision.decided_at ?? 'Timestamp unavailable'} ·{' '}
            {item.decision.reviewer ?? 'Reviewer unavailable'} ·{' '}
            <span className="font-mono">{item.id}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
