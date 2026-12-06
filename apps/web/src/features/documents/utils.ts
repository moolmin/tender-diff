import type { DocumentResponse } from './types';

/** The original, or an amendment whose position in the sequence is confirmed. */
export function isPlaced(document: DocumentResponse) {
  return document.kind === 'original' || document.amendment_order !== null;
}
