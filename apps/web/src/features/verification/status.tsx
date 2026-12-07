import { CircleHelp, CircleX, CheckCircle2, AlertTriangle, XCircle } from 'lucide-react';
import type { ReactNode } from 'react';
import type { VerificationInputs } from './types';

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

// Tone colors only the icon; the label carries the meaning in text.
export const asPresentation = (item: Presentation) => (
  <span className="inline-flex items-start gap-1.5">
    <span className={`mt-0.5 shrink-0 [&>svg]:size-4 ${item.tone}`}>{item.icon}</span>
    <span>{item.label}</span>
  </span>
);
export const inputsPath = (inputs: VerificationInputs) =>
  `${inputs.candidate.collection}[${inputs.candidate.candidate_index}].evidence[${inputs.candidate.evidence_index ?? 'no evidence index'}]`;
