import { CircleHelp, CircleX, CheckCircle2, AlertTriangle, XCircle } from 'lucide-react';
import type { ReactNode } from 'react';
import type { ParsedDocumentArtifact } from '@/features/documents/types';
import type { VerificationInputs, VerifiedLocation } from './types';

type Presentation = { label: string; icon: ReactNode; tone: string };
const status = (label: string, icon: ReactNode, tone: string): Presentation => ({
  label,
  icon,
  tone,
});
const unknown = (value: string): Presentation =>
  status(
    `Unrecognized: ${value}`,
    <CircleHelp aria-hidden="true" className="size-4" />,
    'text-muted-foreground',
  );

export const resolutionPresentation = (value: string): Presentation =>
  ({
    resolved: status(
      'Resolved',
      <CheckCircle2 aria-hidden="true" className="size-4" />,
      'text-verification-verified',
    ),
    unassessed: status(
      'Unassessed',
      <CircleHelp aria-hidden="true" className="size-4" />,
      'text-muted-foreground',
    ),
    artifact_unavailable: status(
      'Artifact unavailable',
      <CircleX aria-hidden="true" className="size-4" />,
      'text-verification-conflict',
    ),
    invalid_reference: status(
      'Invalid reference',
      <CircleX aria-hidden="true" className="size-4" />,
      'text-verification-conflict',
    ),
    identity_mismatch: status(
      'Identity mismatch',
      <CircleX aria-hidden="true" className="size-4" />,
      'text-verification-conflict',
    ),
    unsupported_source: status(
      'Unsupported source',
      <CircleX aria-hidden="true" className="size-4" />,
      'text-verification-conflict',
    ),
  })[value] ?? unknown(value);

export const sourceMatchPresentation = (value: string): Presentation =>
  ({
    unique: status(
      'Found one source match',
      <CheckCircle2 aria-hidden="true" className="size-4" />,
      'text-verification-verified',
    ),
    ambiguous: status(
      'Ambiguous source matches',
      <AlertTriangle aria-hidden="true" className="size-4" />,
      'text-verification-review',
    ),
    not_matched: status(
      'No source match',
      <CircleX aria-hidden="true" className="size-4" />,
      'text-verification-conflict',
    ),
    unassessed: status(
      'Unassessed',
      <CircleHelp aria-hidden="true" className="size-4" />,
      'text-muted-foreground',
    ),
  })[value] ?? unknown(value);

export const semanticPresentation = (value: string): Presentation =>
  ({
    supported: status(
      'Supported by the bounded rule',
      <CheckCircle2 aria-hidden="true" className="size-4" />,
      'text-verification-verified',
    ),
    contradicted: status(
      'Contradicted by bounded rule',
      <XCircle aria-hidden="true" className="size-4" />,
      'text-verification-conflict',
    ),
    insufficient_context: status(
      'Insufficient context',
      <AlertTriangle aria-hidden="true" className="size-4" />,
      'text-verification-review',
    ),
    unsupported: status(
      'Outside bounded rule scope',
      <CircleX aria-hidden="true" className="size-4" />,
      'text-muted-foreground',
    ),
    unassessed: status(
      'Unassessed',
      <CircleHelp aria-hidden="true" className="size-4" />,
      'text-muted-foreground',
    ),
  })[value] ?? unknown(value);

export const policyPresentation = (value: string): Presentation =>
  ({
    eligible_for_human_decision: status(
      'Eligible for human decision — not accepted',
      <AlertTriangle aria-hidden="true" className="size-4" />,
      'text-verification-review',
    ),
    review_required: status(
      'Review required',
      <AlertTriangle aria-hidden="true" className="size-4" />,
      'text-verification-review',
    ),
    rejected_for_policy: status(
      'Rejected by policy',
      <CircleX aria-hidden="true" className="size-4" />,
      'text-verification-conflict',
    ),
  })[value] ?? unknown(value);

export type { Presentation };

/** Reasons a candidate is eligible only for human judgment, never deterministic support. */
export const humanJudgmentReasons: Record<string, string> = {
  source_matched_text_requires_human_judgment:
    'Source text found — correctness needs your judgment',
  source_matched_scalar_requires_human_judgment:
    'Value found inside a sentence and not compared automatically — correctness needs your judgment',
};

// Tone colors only the icon; the label carries the meaning in text.
export const asPresentation = (item: Presentation) => (
  <span className="inline-flex items-start gap-1.5">
    <span className={`mt-0.5 shrink-0 [&>svg]:size-4 ${item.tone}`}>{item.icon}</span>
    <span>{item.label}</span>
  </span>
);
export const inputsPath = (inputs: VerificationInputs) =>
  `${inputs.candidate.collection}[${inputs.candidate.candidate_index}].evidence[${inputs.candidate.evidence_index ?? 'no evidence index'}]`;
export const sourceLimitationText = (code: string) =>
  ({
    ocr_likely_required:
      'This page likely needs OCR (parser assessment: likely required); the quote may exist in the PDF image.',
    ocr_possibly_required:
      'This page may need OCR (parser assessment: possibly required); the quote may exist in the PDF image.',
    ocr_assessment_unknown:
      'The parser could not assess OCR needs; the quote may exist in the PDF image.',
    page_text_partial: 'Only partial page text was available for matching.',
    table_extraction_partial: 'Table extraction was partial; some cell text may be unavailable.',
    table_extraction_failed: 'Table extraction failed; cell text was unavailable.',
  })[code] ?? 'Parsed source text has a recorded limitation.';
export const locationDescription = (
  location: VerifiedLocation,
  artifact?: ParsedDocumentArtifact,
) => {
  if (location.representation !== 'table_cell' || !location.table_cell)
    return `page ${location.location.page ?? 'unknown'}, code-point offsets [${location.location.start_offset ?? 'unknown'}, ${location.location.end_offset ?? 'unknown'}), geometry ${location.geometry_mapping}`;
  const cell = location.table_cell;
  const text = artifact?.pages
    .find((page) => page.page_number === location.location.page)
    ?.tables.find((table) => table.table_index === cell.table_index)
    ?.cells.find(
      (item) => item.row_index === cell.row_index && item.column_index === cell.column_index,
    )?.text;
  const matchedText = text
    ? Array.from(text).slice(cell.start_offset, cell.end_offset).join('')
    : 'matched cell text unavailable';
  return `Table ${cell.table_index + 1}, row ${cell.row_index + 1}, column ${cell.column_index + 1} (parsed table cell): ${matchedText}`;
};
export const matchMethodLabel = (
  method: 'exact' | 'whitespace_normalized' | null | undefined,
  locations: VerifiedLocation[],
) => {
  const cell = locations.some((location) => location.representation === 'table_cell');
  const page = locations.some((location) => location.representation !== 'table_cell');
  const qualifier =
    cell && page
      ? 'in page text and parsed table cell'
      : cell
        ? 'in a parsed table cell'
        : 'in page text';
  return method === 'exact'
    ? `Exact match ${qualifier}`
    : method === 'whitespace_normalized'
      ? `Whitespace-normalized match ${qualifier}`
      : 'No matching method recorded';
};
