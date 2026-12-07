import { ApiError } from '@/lib/api/client';
import { WorkspaceBusyError } from './api';
import type { DocumentResponse } from './types';

/** The original, or an amendment whose position in the sequence is confirmed. */
export function isPlaced(document: DocumentResponse) {
  return document.kind === 'original' || document.amendment_order !== null;
}

export function isInterrupted(error: unknown) {
  return (
    !(error instanceof ApiError) ||
    ['network_error', 'invalid_response'].includes(error.code) ||
    (error.status >= 500 && error.code === 'http_error')
  );
}

export function errorMessage(error: unknown, action: string) {
  if (error instanceof ApiError) {
    if (error.code === 'processing_capacity_exhausted')
      return 'The server is busy with another document operation. Try again when it finishes.';
    if (
      ['network_error', 'invalid_response'].includes(error.code) ||
      (error.status >= 500 && error.code === 'http_error')
    )
      return 'The request was interrupted; the outcome is unknown. The latest server history has been refreshed.';
    if (action === 'register') {
      const messages: Record<string, string> = {
        document_conflict: 'This document conflicts with an existing tender document.',
        file_too_large: 'The PDF exceeds the 25 MiB file limit.',
        request_too_large: 'The upload request exceeds the configured limit.',
        unsupported_file_type: 'Only PDF documents are supported.',
        unsupported_media_type: 'The upload must use multipart form data.',
        invalid_pdf: 'The PDF or its metadata is invalid.',
        invalid_document_metadata: 'Check the document kind, amendment order, and date.',
        invalid_filename: 'A filename is required.',
        tender_not_found: 'This tender could not be found.',
        persistence_unavailable: 'The document could not be registered right now.',
      };
      return messages[error.code] ?? error.message;
    }
    if (action === 'order') {
      const messages: Record<string, string> = {
        amendment_order_already_confirmed: 'This amendment order is already confirmed.',
        amendment_order_precedes_applied_history:
          'The order must follow applied amendment history.',
        amendment_order_taken: 'Another amendment already uses this order.',
        document_not_amendment: 'Only an amendment can receive an order.',
      };
      return messages[error.code] ?? error.message;
    }
    return error.message;
  }
  return error instanceof WorkspaceBusyError
    ? 'Another document operation is already running.'
    : 'The request was interrupted; the outcome is unknown.';
}
// Calendar dates are local calendar days; build them without UTC parsing so the day never shifts.
export function parseIsoDate(value: string) {
  const [year, month, day] = value.split('-').map(Number);
  return new Date(year, month - 1, day);
}

export function toIsoDate(date: Date) {
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, '0'),
    String(date.getDate()).padStart(2, '0'),
  ].join('-');
}

export function formatIsoDate(value: string) {
  return parseIsoDate(value).toLocaleDateString(undefined, { dateStyle: 'medium' });
}

export function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function documentLabel(document: DocumentResponse) {
  if (document.kind === 'original') return 'Original';
  return document.amendment_order === null
    ? 'Amendment — order not confirmed'
    : `Amendment ${document.amendment_order}`;
}
