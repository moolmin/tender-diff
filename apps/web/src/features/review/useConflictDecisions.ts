import { useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { ApiError } from '@/lib/api/client';
import { decideConflict, reviewKeys } from './api';

// Conflict drafts, retained payloads, and outcomes outlive the conflict panel: the panel
// unmounts when a baseline retry clears the pending conflicts, but session outcomes remain.
export function useConflictDecisions(tenderId: string) {
  const client = useQueryClient();
  const [conflictDrafts, setConflictDrafts] = useState<
    Record<string, { action: string; input?: string; rationale: string }>
  >({});
  const [conflictPayloads, setConflictPayloads] = useState<Record<string, unknown>>({});
  const [conflictPending, setConflictPending] = useState<string[]>([]);
  const [conflictMessages, setConflictMessages] = useState<Record<string, string>>({});
  const [conflictMessageKinds, setConflictMessageKinds] = useState<
    Record<string, 'success' | 'error'>
  >({});
  const [conflictActions, setConflictActions] = useState<Record<string, string>>({});
  const conflictLocks = useRef(new Set<string>());
  const saveConflict = async (conflictId: string) => {
    if (conflictLocks.current.has(conflictId)) return;
    const current = conflictDrafts[conflictId];
    if (!current?.action || !current.rationale.trim()) return;
    conflictLocks.current.add(conflictId);
    setConflictPending((old) => [...old, conflictId]);
    setConflictMessages((old) => ({ ...old, [conflictId]: '' }));
    let payload = conflictPayloads[conflictId];
    if (!payload) {
      payload = {
        review: {
          conflict_id: conflictId,
          action: current.action,
          ...(current.action === 'accept' ? { selected_input_id: current.input } : {}),
          rationale: current.rationale.trim(),
          reviewer: 'local_unattributed',
          decided_at: new Date().toISOString(),
        },
      };
      setConflictPayloads((old) => ({ ...old, [conflictId]: payload }));
    }
    try {
      const result = (await decideConflict(tenderId, conflictId, payload)) as { status?: string };
      const action = (payload as { review: { action: string } }).review.action;
      setConflictActions((old) => ({ ...old, [conflictId]: action }));
      setConflictPayloads((old) => {
        const next = { ...old };
        delete next[conflictId];
        return next;
      });
      setConflictMessages((old) => ({
        ...old,
        [conflictId]:
          result.status === 'already_recorded'
            ? 'Conflict decision already recorded.'
            : 'Conflict decision recorded.',
      }));
      setConflictMessageKinds((old) => ({ ...old, [conflictId]: 'success' }));
      await Promise.all([
        client.invalidateQueries({ queryKey: reviewKeys.conflicts(tenderId) }),
        client.invalidateQueries({ queryKey: reviewKeys.issues(tenderId) }),
      ]);
    } catch (cause) {
      const unknown =
        cause instanceof ApiError &&
        (['network_error', 'invalid_response'].includes(cause.code) ||
          (cause.status >= 500 && cause.code === 'http_error'));
      setConflictMessages((old) => ({
        ...old,
        [conflictId]: unknown
          ? 'The conflict decision outcome is unknown. Conflicts and issues are being refreshed.'
          : cause instanceof ApiError
            ? cause.message
            : 'Conflict decision could not be recorded.',
      }));
      setConflictMessageKinds((old) => ({ ...old, [conflictId]: 'error' }));
      if (unknown)
        await Promise.all([
          client.refetchQueries({ queryKey: reviewKeys.conflicts(tenderId) }),
          client.refetchQueries({ queryKey: reviewKeys.issues(tenderId) }),
        ]);
    } finally {
      conflictLocks.current.delete(conflictId);
      setConflictPending((old) => old.filter((id) => id !== conflictId));
    }
  };
  const discardConflict = (conflictId: string) => {
    setConflictPayloads((old) => {
      const next = { ...old };
      delete next[conflictId];
      return next;
    });
    setConflictMessages((old) => ({ ...old, [conflictId]: '' }));
  };
  return {
    conflictDrafts,
    setConflictDrafts,
    conflictPayloads,
    conflictPending,
    conflictMessages,
    conflictMessageKinds,
    conflictActions,
    saveConflict,
    discardConflict,
  };
}
