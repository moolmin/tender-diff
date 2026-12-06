/* eslint-disable @typescript-eslint/no-explicit-any -- The 9.7 artifact payload retains dynamic nested prediction shapes. */
import { Link } from '@tanstack/react-router';
import { ArrowLeft, CheckCircle2, CircleDashed, CircleHelp, CircleX } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Note, LineageMarker, SectionHeader } from '@/components/workspace';
import { ApiError } from '@/lib/api/client';
import { useEvaluationCase } from '../api';
import type { CaseRecord, Mode } from '../types';
import { methodLabel, methodLabelClass } from './labels';
import { formatMetricValue } from './format';

type Obj = Record<string, any>;
const isRedacted = (value: unknown) => value === '[redacted]';
const expectedReason = (reason: string) =>
  reason === 'dataset_unavailable'
    ? 'Dataset unavailable (dataset_unavailable)'
    : reason === 'fingerprint_mismatch'
      ? 'Dataset fingerprint changed (fingerprint_mismatch)'
      : reason;
function Value({ value, missing = false }: { value: any; missing?: boolean }) {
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
    <span className="break-words">
      {typeof value === 'object' ? JSON.stringify(value) : String(value)}
    </span>
  );
}
function Outcome({ value }: { value: string }) {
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
function outcome(expected: any, prediction: any) {
  if (
    prediction?.status === 'uncertain' ||
    isRedacted(expected) ||
    isRedacted(prediction?.value ?? prediction?.extracted_value)
  )
    return 'Uncertain (flagged)';
  if (!prediction) return expected == null ? 'Extra' : 'Missing';
  if (expected == null) return 'Extra';
  return expected === (prediction.value ?? prediction.extracted_value) ? 'Correct' : 'Wrong value';
}
function redactTree(value: any): any {
  if (isRedacted(value)) return 'Quote redacted';
  if (Array.isArray(value)) return value.map(redactTree);
  if (value && typeof value === 'object')
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, redactTree(item)]));
  return value;
}
function candidates(value: any): Obj[] {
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
function Evidence({ record }: { record: CaseRecord }) {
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
function Execution({ record }: { record: CaseRecord }) {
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
function Operations({ record }: { record: CaseRecord }) {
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
function Provenance({ record }: { record: CaseRecord }) {
  const candidates = record.prediction?.candidates ?? [];
  const decisions = record.execution?.decisions ?? [];
  const candidateGroups = new Map<string, Obj[]>();
  for (const candidate of candidates) {
    const condition = candidate.condition ?? record.condition ?? '';
    candidateGroups.set(condition, [...(candidateGroups.get(condition) ?? []), candidate]);
  }
  const decisionGroups = new Map<string, Obj>();
  for (const decision of decisions) {
    const key = JSON.stringify([
      decision.condition ?? record.condition ?? '',
      decision.reviewer_version,
      decision.decision,
      decision.rationale,
    ]);
    const group = decisionGroups.get(key) ?? { ...decision, count: 0 };
    group.count++;
    decisionGroups.set(key, group);
  }
  if (!candidateGroups.size && !decisionGroups.size) return null;
  const humanize = (value: string) =>
    value.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
  const documentOrder = (id: string) => {
    const match = id.match(/(?:amendment|amend|a)[-_]?(\d+)$/i);
    return match ? Number(match[1]) : null;
  };
  return (
    <section className="rounded-lg border p-3">
      <h4 className="mb-2 text-sm font-medium">Decision provenance</h4>
      <div className="space-y-3">
        {[...candidateGroups].map(([condition, group]) => (
          <div key={condition}>
            <h5 className="mb-1 text-sm font-medium">
              {methodLabel(condition || 'Condition not recorded')}
            </h5>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[56rem] text-sm">
                <thead>
                  <tr>
                    {[
                      'Candidate',
                      'Document',
                      'Routing',
                      'Decision',
                      'Resolution',
                      'Verification',
                    ].map((label) => (
                      <th key={label} scope="col" className="text-left">
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {group.map((item, index) => {
                    const document = item.document_id;
                    const verification = item.verification ?? {};
                    return (
                      <tr key={`${item.name ?? 'candidate'}:${document ?? ''}:${index}`}>
                        <th scope="row" className="text-left font-medium">
                          {item.name ?? 'Not recorded'}
                          {item.target_name != null && ` → ${item.target_name}`}
                        </th>
                        <td>
                          {document ? (
                            <span className="inline-flex items-center gap-2">
                              <LineageMarker
                                kind={document === 'original' ? 'original' : 'amendment'}
                                order={document === 'original' ? null : documentOrder(document)}
                              />
                              {document}
                            </span>
                          ) : (
                            'Not recorded'
                          )}
                        </td>
                        <td>{item.routing == null ? 'Not recorded' : humanize(item.routing)}</td>
                        <td>{item.decision == null ? 'Not recorded' : humanize(item.decision)}</td>
                        <td>
                          {item.resolution == null ? 'Not recorded' : humanize(item.resolution)}
                        </td>
                        <td>
                          Semantic:{' '}
                          {verification.semantic == null
                            ? 'Not recorded'
                            : humanize(verification.semantic)}
                          <br />
                          Source match:{' '}
                          {verification.source_match == null
                            ? 'Not recorded'
                            : humanize(verification.source_match)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </div>
      {!!decisionGroups.size && (
        <div className="mt-3 overflow-x-auto">
          <h5 className="mb-1 text-sm font-medium">Reviewer decisions</h5>
          <table className="w-full min-w-[36rem] text-sm">
            <thead>
              <tr>
                {['Condition · reviewer', 'Decision', 'Rationale', 'Count'].map((label) => (
                  <th key={label} scope="col" className="text-left">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[...decisionGroups.values()].map((item, index) => (
                <tr key={index}>
                  <th scope="row" className="text-left font-medium">
                    {methodLabel(item.condition ?? record.condition ?? 'Condition not recorded')} ·{' '}
                    {item.reviewer_version ?? 'Not recorded'}
                  </th>
                  <td>{item.decision == null ? 'Not recorded' : humanize(item.decision)}</td>
                  <td>
                    {item.rationale == null ? 'Not recorded' : <Value value={item.rationale} />}
                  </td>
                  <td className="tabular-nums">{item.count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
function RawDetails({ record }: { record: CaseRecord }) {
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-muted-foreground">Technical details</summary>
      <pre className="mt-2 max-h-96 overflow-auto rounded-md bg-muted p-3 text-xs">
        {JSON.stringify(redactTree(record), null, 2)}
      </pre>
    </details>
  );
}

function EndToEnd({ data }: { data: any }) {
  const records: CaseRecord[] = data.records;
  const expectedAvailable = data.expected.status !== 'unavailable';
  const entries = expectedAvailable
    ? (Object.entries(data.expected.states ?? {}) as [string, any[]][])
    : Array.from(
        {
          length: Math.max(1, ...records.map((record) => record.prediction?.states?.length ?? 0)),
        },
        (_, index) => [`document-${index}`, []] as [string, any[]],
      );
  return (
    <>
      <section className="space-y-3">
        <SectionHeader title="Expected and predicted state" />
        {entries.map(([document, rows], docIndex) => {
          const methods = records.map((record) => {
            const states = record.prediction?.states;
            return Array.isArray(states) ? (states[docIndex] ?? []) : [];
          });
          const names = [
            ...new Set([
              ...(Array.isArray(rows) ? rows.map((row) => row.key) : []),
              ...methods.flatMap((state) => state.map((item: Obj) => item.name)),
            ]),
          ];
          return (
            <div key={document} className="overflow-x-auto rounded-lg border">
              <table className="w-full min-w-[42rem] text-sm">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    {expectedAvailable && <th scope="col">Expected</th>}
                    {records.map((record) => (
                      <th key={`${record.method}:${record.condition ?? ''}`} scope="col">
                        <span
                          className={methodLabelClass(
                            record.condition ?? record.method ?? 'Method',
                          )}
                        >
                          {methodLabel(record.condition ?? record.method ?? 'Method')}
                        </span>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <th
                      scope="rowgroup"
                      colSpan={(expectedAvailable ? 2 : 1) + records.length}
                      className="text-left"
                    >
                      <span className="inline-flex items-center gap-2">
                        <LineageMarker
                          kind={docIndex === 0 ? 'original' : 'amendment'}
                          order={docIndex === 0 ? null : docIndex}
                        />
                        {expectedAvailable
                          ? document
                          : docIndex === 0
                            ? 'Original'
                            : `Amendment ${docIndex}`}
                      </span>
                    </th>
                  </tr>
                  {names.map((name) => {
                    const expected = rows?.find((row) => row.key === name);
                    return (
                      <tr key={`${document}:${name}`}>
                        <th scope="row" className="text-left">
                          {name}
                        </th>
                        {expectedAvailable ? (
                          <td>
                            <Value value={expected?.value} />
                          </td>
                        ) : null}
                        {records.map((record, methodIndex) => {
                          const prediction = methods[methodIndex].find(
                            (item: Obj) => item.name === name,
                          );
                          return (
                            <td key={`${record.method}:${record.condition ?? ''}`}>
                              <Value
                                value={prediction?.value}
                                missing={!prediction && expectedAvailable}
                              />{' '}
                              {expectedAvailable && (
                                <Outcome value={outcome(expected?.value, prediction)} />
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                  {!expectedAvailable && methods.some((state) => state.length === 0) && (
                    <tr>
                      <th scope="row" className="text-left text-muted-foreground">
                        No predicted state
                      </th>
                      {records.map((record, methodIndex) => (
                        <td key={`${record.method}:${record.condition ?? ''}`}>
                          {methods[methodIndex].length === 0 ? 'No predicted state' : ''}
                        </td>
                      ))}
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          );
        })}
      </section>
      <div className="space-y-6">
        {records.map((record, index) => (
          <section
            key={`${record.method}:${record.condition ?? ''}:${index}`}
            className="space-y-3"
          >
            <SectionHeader
              level={3}
              title={
                <span className={methodLabelClass(record.condition ?? record.method ?? 'Method')}>
                  {methodLabel(record.condition ?? record.method ?? 'Method')}
                </span>
              }
            />
            <section className="rounded-lg border p-3">
              <h4 className="mb-2 text-sm font-medium">Applied operations</h4>
              {record.prediction?.operations?.length ? (
                <ul className="space-y-1">
                  {record.prediction.operations.map((operation: Obj, i: number) => (
                    <li key={i} className="text-sm">
                      <span className="mr-2 rounded-sm bg-muted px-1.5 py-0.5 text-xs">
                        {operation.intent === 'add'
                          ? 'Added'
                          : operation.intent === 'remove'
                            ? 'Removed'
                            : 'Updated'}
                      </span>
                      {operation.name}: <Value value={operation.value} />
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted-foreground">No applied operations.</p>
              )}
            </section>
            <section className="rounded-lg border p-3">
              <h4 className="mb-2 text-sm font-medium">Flags and issues</h4>
              {!expectedAvailable ? (
                <p className="text-sm text-muted-foreground">
                  Expected issues unavailable ({expectedReason(data.expected.reason)}).
                </p>
              ) : (data.expected.issues ?? []).length ? (
                <ul className="space-y-1">
                  {data.expected.issues.map((issue: Obj, i: number) => {
                    const detected = (record.prediction?.flags ?? []).some(
                      (flag: Obj) =>
                        flag.kind === issue.kind &&
                        (issue.keys ?? []).some((key: string) => (flag.names ?? []).includes(key)),
                    );
                    return (
                      <li key={i} className="flex justify-between gap-2 text-sm">
                        {issue.description ?? issue.kind}
                        <Outcome value={detected ? 'Detected' : 'Not detected'} />
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="text-sm text-muted-foreground">No expected issues.</p>
              )}
              {record.prediction?.flags && record.prediction.flags.length > 0 && (
                <ul className="mt-2 border-t pt-2 text-sm">
                  {record.prediction.flags.map((flag: Obj, i: number) => (
                    <li key={i}>
                      {flag.kind}: {(flag.names ?? []).join(', ')} ·{' '}
                      {flag.origin ?? 'Origin unknown'}
                      {flag.description ? ` · ${flag.description}` : ''}
                      {flag.document_id ? ` · ${flag.document_id}` : ''}
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <Provenance record={record} />
            <Execution record={record} />
            <Operations record={record} />
            <Evidence record={record} />
            <RawDetails record={record} />
          </section>
        ))}
      </div>
    </>
  );
}

function Extraction({ data }: { data: any }) {
  const expectedAvailable = data.expected.status !== 'unavailable';
  const expectedDocs = data.expected.extractions ?? {};
  const docs = Object.keys(expectedDocs);
  const sequence = Array.isArray(data.expected.sequence)
    ? data.expected.sequence.map((item: any) =>
        typeof item === 'string' ? item : item.document_id,
      )
    : [];
  const ordered: string[] =
    expectedAvailable && sequence.length
      ? sequence.filter((document: string) => document in expectedDocs)
      : expectedAvailable && docs[0] === 'original'
        ? docs
        : expectedAvailable
          ? [...docs].sort((a, b) => Number(a !== 'original') - Number(b !== 'original'))
          : [];
  const records: CaseRecord[] = data.records;
  const recordDocuments = new Map<string, { name: string; kind: string; records: CaseRecord[] }>();
  for (const record of records) {
    const identity =
      record.source_document ??
      `${record.prediction?.document_kind ?? ''}:${record.source_sha256 ?? ''}`;
    const name =
      record.source_document
        ?.split('/')
        .at(-1)
        ?.replace(/\.[^.]+$/, '') || identity;
    const document: { name: string; kind: string; records: CaseRecord[] } = recordDocuments.get(
      identity,
    ) ?? {
      name,
      kind: record.prediction?.document_kind ?? '',
      records: [],
    };
    document.records.push(record);
    recordDocuments.set(identity, document);
  }
  const assigned = new Set<string>();
  const sections = ordered.map((document) => {
    const matching = [...recordDocuments].filter(
      ([, value]) => value.name === document || value.name.endsWith(document),
    );
    matching.forEach(([identity]) => assigned.add(identity));
    return {
      document,
      kind: matching[0]?.[1].kind ?? (document === 'original' ? 'original' : ''),
      records: matching.flatMap(([, value]) => value.records),
    };
  });
  const extraDocuments = [...recordDocuments]
    .filter(([identity]) => !assigned.has(identity))
    .sort(([, a], [, b]) => Number(b.kind === 'original') - Number(a.kind === 'original'));
  for (const [identity, value] of extraDocuments) {
    sections.push({ document: value.name || identity, kind: value.kind, records: value.records });
  }
  let amendmentOrder = 0;
  return (
    <div className="space-y-6">
      {sections.map(({ document, kind, records: documentRecords }, index) => {
        const recordGroups = new Map<string, CaseRecord[]>();
        for (const record of documentRecords) {
          const strategy = record.strategy ?? record.method ?? 'unknown';
          recordGroups.set(strategy, [...(recordGroups.get(strategy) ?? []), record]);
        }
        const expected = Object.entries(expectedDocs[document] ?? {}).flatMap(
          ([collection, items]: [string, any]) =>
            Array.isArray(items) ? items.map((item: Obj) => ({ ...item, collection })) : [],
        );
        return (
          <section key={document} className="space-y-3">
            <SectionHeader
              title={
                <span className="inline-flex items-center gap-2">
                  <LineageMarker
                    kind={kind === 'original' || (index === 0 && !kind) ? 'original' : 'amendment'}
                    order={kind === 'original' || (index === 0 && !kind) ? null : ++amendmentOrder}
                  />
                  {document}
                </span>
              }
            />
            {[...recordGroups].map(([strategy, groupedRecords]) => (
              <div key={strategy} className="space-y-3">
                <h3 className={`text-sm font-medium ${methodLabelClass(strategy)}`}>
                  {methodLabel(strategy)}
                </h3>
                <div className="overflow-x-auto rounded-lg border">
                  <table className="w-full min-w-[38rem] text-sm">
                    <thead>
                      <tr>
                        <th scope="col">Name</th>
                        <th scope="col">Expected value</th>
                        <th scope="col">Extracted value</th>
                        <th scope="col">Status</th>
                        {expectedAvailable && <th scope="col">Outcome</th>}
                      </tr>
                    </thead>
                    <tbody>
                      {!expectedAvailable &&
                        (() => {
                          const predicted = groupedRecords.flatMap((record) =>
                            candidates(record.prediction),
                          );
                          return predicted.length ? (
                            predicted.map((prediction, rowIndex) => (
                              <tr
                                key={`${prediction.name ?? prediction.key ?? 'candidate'}:${rowIndex}`}
                              >
                                <th scope="row" className="text-left">
                                  {prediction.name ?? prediction.key ?? 'Candidate'}
                                </th>
                                <td className="text-muted-foreground">Expected unavailable</td>
                                <td>
                                  <Value value={prediction.extracted_value ?? prediction.value} />
                                </td>
                                <td>{prediction.status ?? 'Not recorded'}</td>
                              </tr>
                            ))
                          ) : (
                            <tr>
                              <td colSpan={4} className="text-muted-foreground">
                                No candidates extracted
                              </td>
                            </tr>
                          );
                        })()}
                      {expectedAvailable &&
                        expected.map((item: Obj, rowIndex: number) => {
                          const candidatesForRows = groupedRecords.flatMap((record) =>
                            candidates(record.prediction),
                          );
                          const prediction = candidatesForRows.find(
                            (candidate) =>
                              (candidate.name ?? candidate.key) === (item.name ?? item.key),
                          );
                          return (
                            <tr key={`${item.name ?? item.key ?? item.collection}:${rowIndex}`}>
                              <th scope="row" className="text-left">
                                {item.name ?? item.key ?? item.collection}
                              </th>
                              <td>
                                <Value value={item.extracted_value ?? item.value} />
                              </td>
                              <td>
                                <Value
                                  value={prediction?.extracted_value ?? prediction?.value}
                                  missing={!prediction}
                                />
                              </td>
                              <td>{prediction?.status ?? 'Not predicted'}</td>
                              {expectedAvailable && (
                                <td>
                                  <Outcome
                                    value={outcome(item.extracted_value ?? item.value, prediction)}
                                  />
                                </td>
                              )}
                            </tr>
                          );
                        })}
                    </tbody>
                  </table>
                </div>
                {groupedRecords.map((record, i) => (
                  <div key={`${record.source_document}:${i}`} className="space-y-3">
                    <section className="rounded-lg border p-3">
                      <h4 className="mb-2 text-sm font-medium">Evidence checks</h4>
                      <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[10rem_minmax(0,1fr)]">
                        <dt>Quote occurs</dt>
                        <dd>{formatMetricValue(record.phase9_score?.evidence_source_match)}</dd>
                        <dt>Page valid</dt>
                        <dd>
                          {formatMetricValue(record.phase9_score?.evidence_reference_validity)}
                        </dd>
                      </dl>
                    </section>
                    <Execution record={record} />
                    <Operations record={record} />
                    <Evidence record={record} />
                    <RawDetails record={record} />
                  </div>
                ))}
              </div>
            ))}
          </section>
        );
      })}
    </div>
  );
}

export function EvaluationCasePage({
  mode,
  runId,
  caseId,
}: {
  mode: Mode;
  runId: string;
  caseId: string;
}) {
  const query = useEvaluationCase(runId, caseId);
  const modeParam = mode === 'end_to_end' ? 'end-to-end' : 'extraction';
  const modeLabel = mode === 'end_to_end' ? 'End-to-End Comparison' : 'Extraction Strategy';
  if (query.isPending)
    return (
      <div>
        <Skeleton className="h-8 w-96" />
        <Skeleton className="mt-5 h-64 w-full" />
      </div>
    );
  if (query.isError)
    return (
      <section className="py-14 text-center">
        <h1 className="text-lg font-semibold">
          {query.error instanceof ApiError && query.error.status === 404
            ? 'Case not found'
            : 'Case could not be loaded'}
        </h1>
        <p className="mt-2 text-sm text-muted-foreground">
          {query.error instanceof ApiError && query.error.status === 404
            ? 'This case does not exist in the selected run.'
            : query.error.message}
        </p>
        {!(query.error instanceof ApiError && query.error.status === 404) && (
          <Button variant="outline" className="mt-3" onClick={() => void query.refetch()}>
            Retry
          </Button>
        )}
        <Link
          className="mt-4 inline-block text-sm underline"
          to="/evaluations/$mode"
          params={{ mode: modeParam }}
          search={{ run: runId }}
        >
          Back to Evaluations
        </Link>
      </section>
    );
  const data = query.data;
  return (
    <div className="space-y-5">
      <div className="flex min-w-0 items-center gap-2">
        <Link
          to="/evaluations/$mode"
          params={{ mode: modeParam }}
          search={{ run: runId }}
          aria-label="Go back to Evaluations"
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-md border bg-card"
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
        </Link>
        <nav aria-label="Breadcrumb" className="min-w-0">
          <ol className="flex min-w-0 items-center gap-2 overflow-x-auto text-sm whitespace-nowrap">
            <li>
              <Link to="/evaluations" className="text-muted-foreground">
                Evaluations
              </Link>
            </li>
            <li>/</li>
            <li className="text-muted-foreground">{modeLabel}</li>
            <li>/</li>
            <li>
              <Link
                to="/evaluations/$mode"
                params={{ mode: modeParam }}
                search={{ run: runId }}
                className="font-mono text-muted-foreground"
              >
                {runId.slice(0, 8)}
              </Link>
            </li>
            <li>/</li>
            <li aria-current="page" className="font-medium">
              {caseId}
            </li>
          </ol>
        </nav>
      </div>
      <h1 className="text-2xl font-semibold tracking-tight">{caseId}</h1>
      {data.expected.status === 'unavailable' && (
        <Note>
          Expected data unavailable: {expectedReason(data.expected.reason)}. Predictions remain
          available below.
        </Note>
      )}
      {mode === 'end_to_end' ? <EndToEnd data={data} /> : <Extraction data={data} />}
    </div>
  );
}
