import { useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { ApiError } from '@/lib/api/client';
import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';
import type { VerificationExecution, VerificationResultItem } from '@/features/verification/types';
import { getEffectiveDecision, recordDecision } from './api';
import { isAcceptEligible } from './utils';

type Label = { title: string; value: string };
type Group = Label & { key: string; executions: VerificationExecution[] };

/**
 * Groups loaded current results by candidate. The baseline takes one acceptance per
 * candidate, so a candidate is accepted through its first eligible clue only.
 */
export function acceptableGroups(
  rows: VerificationResultItem[],
  label: (row: VerificationResultItem) => Label,
): Group[] {
  const groups = new Map<string, Group>();
  // Decisions on earlier executions of any clue send the whole candidate to individual review.
  const reviewed = new Set(
    rows
      .filter((row) => row.history.decisions_on_other_executions > 0)
      .map((row) => `${row.candidate.collection}:${row.candidate.candidate_index}`),
  );
  for (const row of rows) {
    const execution = row.current_execution;
    if (row.current_state !== 'current' || !execution || !isAcceptEligible(execution)) continue;
    const key = `${row.candidate.collection}:${row.candidate.candidate_index}`;
    if (reviewed.has(key)) continue;
    const group = groups.get(key) ?? { key, ...label(row), executions: [] };
    group.executions.push(execution);
    groups.set(key, group);
  }
  for (const group of groups.values())
    group.executions.sort(
      (a, b) =>
        (a.verification.inputs.candidate.evidence_index ?? 0) -
        (b.verification.inputs.candidate.evidence_index ?? 0),
    );
  return [...groups.values()];
}

const unknownOutcome = (cause: unknown) =>
  cause instanceof ApiError &&
  (['network_error', 'invalid_response'].includes(cause.code) ||
    (cause.status >= 500 && cause.code === 'http_error'));

export function BulkAcceptDialog({
  tenderId,
  rows,
  label,
  disabled,
}: {
  tenderId: string;
  rows: VerificationResultItem[];
  label: (row: VerificationResultItem) => Label;
  disabled?: boolean;
}) {
  const client = useQueryClient();
  const groups = acceptableGroups(rows, label);
  const [open, setOpen] = useState(false);
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [rationale, setRationale] = useState('');
  const [error, setError] = useState('');
  const [summary, setSummary] = useState('');
  const [progress, setProgress] = useState<{ done: number; total: number }>();
  const lock = useRef(false);
  const chosen = groups.filter((group) => !excluded.has(group.key));

  if (isDemoMode())
    return (
      <DemoRestrictedButton size="sm" variant="outline" disabled={disabled || !groups.length}>
        Accept {groups.length} eligible {groups.length === 1 ? 'candidate' : 'candidates'}…
      </DemoRestrictedButton>
    );

  async function submit() {
    if (lock.current) return;
    const text = rationale.trim();
    if (!text) return setError('Enter a rationale.');
    if (!chosen.length) return setError('Select at least one candidate.');
    lock.current = true;
    setError('');
    setSummary('');
    let accepted = 0;
    let skipped = 0;
    const failed: string[] = [];
    let stopped = '';
    try {
      for (const [index, group] of chosen.entries()) {
        setProgress({ done: index, total: chosen.length });
        try {
          // Never record a second decision for a candidate that already has one.
          const effective = await Promise.all(
            group.executions.map((item) => getEffectiveDecision(tenderId, item.id)),
          );
          if (effective.some((item) => item.status !== 'none')) {
            skipped += 1;
            continue;
          }
          await recordDecision(tenderId, group.executions[0].id, {
            decision: 'accept',
            rationale: text,
            decided_at: new Date().toISOString(),
          });
          accepted += 1;
        } catch (cause) {
          // An unknown outcome may already be recorded; stop instead of retrying.
          if (unknownOutcome(cause)) {
            stopped = group.title;
            break;
          }
          failed.push(
            `${group.title}: ${cause instanceof ApiError ? cause.message : 'not recorded'}`,
          );
        }
      }
    } finally {
      lock.current = false;
      setProgress(undefined);
      await Promise.all([
        client.invalidateQueries({ queryKey: ['tenders', tenderId, 'verification-executions'] }),
        client.invalidateQueries({ queryKey: ['tenders', tenderId, 'verification-results'] }),
        client.invalidateQueries({ queryKey: ['baseline-decisions', tenderId] }),
      ]);
    }
    setSummary(
      [
        `${accepted} accepted.`,
        skipped ? `${skipped} skipped because a decision already exists.` : '',
        failed.length ? `${failed.length} failed: ${failed.join('; ')}.` : '',
        stopped
          ? `Stopped at ${stopped}: the outcome is unknown. Check its decision history before continuing.`
          : '',
        'Accepted values enter tender state only when a baseline is established.',
      ]
        .filter(Boolean)
        .join(' '),
    );
    if (!failed.length && !stopped) setRationale('');
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (progress) return;
        setOpen(next);
        if (next) {
          setExcluded(new Set());
          setError('');
          setSummary('');
        }
      }}
    >
      <DialogTrigger asChild>
        <Button size="sm" variant="outline" disabled={disabled || !groups.length}>
          Accept {groups.length} eligible {groups.length === 1 ? 'candidate' : 'candidates'}…
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[85vh] overflow-y-auto">
        <DialogTitle>Accept eligible candidates</DialogTitle>
        <DialogDescription>
          Each selected candidate gets its own accept decision with the rationale below, recorded on
          its first eligible clue. Source matching shows the quote exists, not that the value is
          correct: deselect anything you have not checked. No category decision is recorded.
          Candidates that already have a decision are skipped.
        </DialogDescription>
        <fieldset disabled={!!progress} className="space-y-2">
          <legend className="text-sm font-medium">
            {chosen.length} of {groups.length} selected
          </legend>
          <ul className="max-h-72 space-y-1 overflow-y-auto rounded-md border p-2 text-sm">
            {groups.map((group) => (
              <li key={group.key}>
                <label className="flex items-start gap-2">
                  <Checkbox
                    className="mt-0.5"
                    checked={!excluded.has(group.key)}
                    onCheckedChange={(checked) =>
                      setExcluded((current) => {
                        const next = new Set(current);
                        if (checked === true) next.delete(group.key);
                        else next.add(group.key);
                        return next;
                      })
                    }
                  />
                  <span>
                    <span className="font-medium">{group.title}</span>
                    <span className="block">{group.value}</span>
                    {group.executions.length > 1 && (
                      <span className="block text-xs text-muted-foreground">
                        {group.executions.length} eligible clues; the first is used
                      </span>
                    )}
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <label className="block space-y-1 text-sm">
            Rationale
            <textarea
              className="min-h-20 w-full rounded-md border bg-card p-2"
              aria-describedby={error ? 'bulk-accept-error' : undefined}
              value={rationale}
              onChange={(event) => setRationale(event.target.value)}
            />
          </label>
        </fieldset>
        {error && (
          <p id="bulk-accept-error" role="alert">
            {error}
          </p>
        )}
        {summary && <p role="status">{summary}</p>}
        <Button disabled={!!progress} onClick={() => void submit()}>
          {progress
            ? `Recording ${progress.done + 1} of ${progress.total}…`
            : `Accept ${chosen.length} ${chosen.length === 1 ? 'candidate' : 'candidates'}`}
        </Button>
      </DialogContent>
    </Dialog>
  );
}
