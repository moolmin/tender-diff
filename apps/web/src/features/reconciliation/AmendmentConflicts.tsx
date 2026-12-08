import { useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import type { ConflictRecord } from '@/features/review/types';
import { isRecord } from '@/lib/utils';
import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';
import { apiErrorMessage } from '@/lib/api/client';

export function AmendmentConflicts({
  conflicts,
  loading,
  error,
  singleOperation,
  onSave,
}: {
  conflicts: ConflictRecord[];
  loading: boolean;
  error: unknown;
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
  if (error)
    return <p role="alert">{apiErrorMessage(error, 'Amendment conflicts could not be loaded.')}</p>;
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
        const targetId = String(
          reference.target_requirement_id ?? reference.target_fact_id ?? 'unknown',
        );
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
            {isDemoMode() ? (
              <DemoRestrictedButton size="sm" variant="outline">
                Record conflict decision
              </DemoRestrictedButton>
            ) : (
              <>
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
              </>
            )}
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
