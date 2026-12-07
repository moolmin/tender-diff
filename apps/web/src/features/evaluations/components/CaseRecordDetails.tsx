/* eslint-disable @typescript-eslint/no-explicit-any -- The 9.7 artifact payload retains dynamic nested prediction shapes. */
import { CheckCircle2, CircleDashed, CircleHelp, CircleX } from 'lucide-react';
import type { CaseRecord } from '../types';
import { methodLabel } from './labels';

export type Obj = Record<string, any>;
const isRedacted = (value: unknown) => value === '[redacted]';
export const expectedReason = (reason: string) =>
  reason === 'dataset_unavailable'
    ? 'Dataset unavailable (dataset_unavailable)'
    : reason === 'fingerprint_mismatch'
      ? 'Dataset fingerprint changed (fingerprint_mismatch)'
      : reason;
export const outcomeReason = (reason: string) => {
  const labels: Record<string, string> = {
    dataset_unavailable: 'Dataset unavailable',
    fingerprint_mismatch: 'Dataset fingerprint changed',
    scoring_version_mismatch: 'Scoring version mismatch',
    prediction_unavailable: 'Prediction unavailable',
    prediction_unparseable: 'Prediction unparseable',
    score_mismatch: 'Score mismatch',
  };
  return `${labels[reason] ?? reason.replaceAll('_', ' ')} (${reason})`;
};
export const recordMethodLabel = (record: CaseRecord) =>
  methodLabel(record.condition ?? record.strategy ?? record.method ?? 'Method not recorded');
export function Value({ value, missing = false }: { value: any; missing?: boolean }) {
  if (isRedacted(value))
    return (
      <span className="inline-flex items-center gap-1 text-muted-foreground">
        <CircleDashed aria-hidden="true" className="size-3.5" />
        Quote redacted
      </span>
    );
  if (missing) return <span className="text-muted-foreground">Not predicted</span>;
  if (value == null) return <span className="text-muted-foreground">Unknown</span>;
  return (
    <span className="wrap-break-word">
      {typeof value === 'object' ? JSON.stringify(value) : String(value)}
    </span>
  );
}
export function Outcome({ value }: { value: string }) {
  const Icon =
    value === 'Correct' || value === 'Detected'
      ? CheckCircle2
      : value === 'Wrong value' ||
          value === 'Missing' ||
          value === 'Extra' ||
          value === 'Not detected'
        ? CircleX
        : CircleHelp;
  return (
    <span className="inline-flex items-center gap-1 text-xs text-foreground-secondary">
      <Icon aria-hidden="true" className="size-3.5" />
      {value}
    </span>
  );
}
export const outcomeLabel: Record<string, string> = {
  correct: 'Correct',
  incorrect: 'Wrong value',
  missing: 'Missing',
  extra: 'Extra',
  duplicate: 'Duplicate',
  not_scored: 'Uncertain (flagged)',
  detected: 'Detected',
  not_detected: 'Not detected',
  silently_resolved: 'Silently resolved',
};
function redactTree(value: any): any {
  if (isRedacted(value)) return 'Quote redacted';
  if (Array.isArray(value)) return value.map(redactTree);
  if (value && typeof value === 'object')
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, redactTree(item)]));
  return value;
}
export function candidates(value: any): Obj[] {
  if (!value || typeof value !== 'object') return [];
  if (Array.isArray(value)) return value.flatMap(candidates);
  const own =
    ('name' in value || 'key' in value) &&
    ('value' in value || 'extracted_value' in value || 'status' in value)
      ? [value]
      : [];
  return [...own, ...Object.values(value).flatMap(candidates)];
}
function evidenceReferences(value: any): Obj[] {
  const found = new Map<string, Obj>();
  const visit = (node: any) => {
    if (!node || typeof node !== 'object') return;
    if (Array.isArray(node)) return node.forEach(visit);
    const quote = node.quote ?? node.target_quote;
    const hasReference =
      quote !== undefined ||
      node.page_number !== undefined ||
      node.document_id !== undefined ||
      node.source_document !== undefined;
    if (hasReference)
      found.set(
        JSON.stringify([node.document_id, node.source_document, node.page_number, quote]),
        node,
      );
    Object.values(node).forEach(visit);
  };
  visit(value);
  return [...found.values()];
}
export function Evidence({ record }: { record: CaseRecord }) {
  const refs = evidenceReferences({
    prediction: record.prediction,
    provenance: record.decision_provenance,
    execution: record.execution,
  });
  return (
    <section className="rounded-lg border p-3">
      <h4 className="mb-2 text-sm font-medium">Evidence references</h4>
      {refs.length ? (
        <ul className="space-y-2">
          {refs.map((ref, i) => (
            <li key={i} className="text-sm">
              <span className="font-medium">
                {ref.source_document ??
                  ref.document_id ??
                  record.source_document ??
                  'Document unknown'}
              </span>
              {` · ${ref.page_number != null ? `Page ${ref.page_number}` : 'Page not recorded'}`}
              <div className="text-muted-foreground">
                {ref.quote == null && ref.target_quote == null ? (
                  ref.table_context == null ? (
                    'No quote recorded'
                  ) : (
                    <Value value={ref.table_context} />
                  )
                ) : (
                  <Value value={ref.quote ?? ref.target_quote} />
                )}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No evidence references</p>
      )}
    </section>
  );
}
export function Execution({ record }: { record: CaseRecord }) {
  const status = record.execution?.status ?? record.outcome ?? 'unknown';
  const completed = status === 'succeeded' || status === 'completed';
  const failureValue = (value: any) => (value == null && completed ? 'None' : value);
  return (
    <section className="rounded-lg border p-3">
      <h4 className="mb-2 text-sm font-medium">Execution and failure</h4>
      <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[10rem_minmax(0,1fr)]">
        <dt className="text-muted-foreground">Status</dt>
        <dd>{status === 'succeeded' ? 'Completed' : status[0].toUpperCase() + status.slice(1)}</dd>
        <dt className="text-muted-foreground">Failure category</dt>
        <dd>
          <Value
            value={failureValue(record.failure_category ?? record.execution?.failure_category)}
          />
        </dd>
        <dt className="text-muted-foreground">Stage</dt>
        <dd>
          <Value value={failureValue(record.failure_stage ?? record.execution?.failure_stage)} />
        </dd>
        <dt className="text-muted-foreground">Detail</dt>
        <dd>
          <Value value={failureValue(record.execution?.failure ?? record.execution?.reason)} />
        </dd>
      </dl>
    </section>
  );
}
export function Operations({ record }: { record: CaseRecord }) {
  const rows: [string, any][] = [
    ['Latency', record.latency ?? record.operational?.latency],
    ['Tokens', record.total_tokens ?? record.operational?.tokens?.total],
    ['Provider calls', record.provider_calls ?? record.operational?.provider_calls],
    ['Estimated cost', record.estimated_cost],
  ];
  const cost = record.estimated_cost;
  return (
    <section className="rounded-lg border p-3">
      <h4 className="mb-2 text-sm font-medium">Operational measurements</h4>
      <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[10rem_minmax(0,1fr)]">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-muted-foreground">{label}</dt>
            <dd>
              {label === 'Estimated cost' && cost?.value == null ? (
                `Unknown (${cost?.unknown_reason === 'pricing_missing' ? 'pricing missing' : (cost?.unknown_reason ?? 'reason unavailable')})`
              ) : (
                <Value value={value} />
              )}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
export function RawDetails({ record }: { record: CaseRecord }) {
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-muted-foreground">Technical details</summary>
      <pre className="mt-2 max-h-96 overflow-auto rounded-md bg-muted p-3 text-xs">
        {JSON.stringify(redactTree(record), null, 2)}
      </pre>
    </details>
  );
}
