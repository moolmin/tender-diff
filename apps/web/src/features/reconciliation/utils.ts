import type { StateReference } from './types';

export const refOf = (s: { id: string; version: number; as_of_order: number }): StateReference => ({
  id: s.id,
  version: s.version,
  as_of_order: s.as_of_order,
});
export const sameIds = (left: string[] | null, right: string[] | null) =>
  left?.length === right?.length && left?.every((id, index) => id === right?.[index]);
export const pendingBodyKey = (tenderId: string, executionId: string) =>
  `tenderdiff:pending-amendment-apply:${tenderId}:${executionId}`;
export const decisionErrorExplanation = (code: string) =>
  code === 'metadata_decision_required'
    ? ' This requirement carries approved metadata, so a category decision is required.'
    : code === 'category_decision_required'
      ? ' Choose a category decision before previewing this update.'
      : code === 'normalization_decision_required'
        ? ' Record an explicit normalization decision before previewing this update.'
        : code === 'metadata_not_applicable_to_removal'
          ? ' Category decisions do not apply to removal proposals.'
          : '';
export const readPendingBody = (key: string) => {
  try {
    return window.sessionStorage.getItem(key) ?? undefined;
  } catch {
    return undefined;
  }
};
export const writePendingBody = (key: string, body: string | undefined) => {
  try {
    if (body === undefined) window.sessionStorage.removeItem(key);
    else window.sessionStorage.setItem(key, body);
  } catch {
    // In-memory state still protects the current panel when storage is unavailable.
  }
};
