/* eslint-disable @typescript-eslint/no-explicit-any -- The 9.7 artifact payload retains dynamic nested prediction shapes. */
import { LineageMarker, SectionHeader } from '@/components/workspace';
import type { CaseRecord } from '../types';
import { methodLabel, methodLabelClass } from './labels';
import {
  Evidence,
  Execution,
  Operations,
  Outcome,
  RawDetails,
  Value,
  expectedReason,
  outcomeLabel,
  outcomeReason,
  recordMethodLabel,
} from './CaseRecordDetails';
import type { Obj } from './CaseRecordDetails';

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
export function EndToEnd({ data }: { data: any }) {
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
        {records.map(
          (record, index) =>
            record.outcomes?.status === 'unavailable' && (
              <p key={index} className="text-sm text-muted-foreground">
                {recordMethodLabel(record)}: Outcome unavailable (
                {outcomeReason(record.outcomes.reason ?? 'reason unavailable')})
              </p>
            ),
        )}
        {entries.map(([document, rows], docIndex) => {
          const methods = records.map((record) => {
            const states = record.prediction?.states;
            return Array.isArray(states) ? (states[docIndex] ?? []) : [];
          });
          const outcomeDocs = records.map((record) =>
            record.outcomes?.documents?.find((item) => item.document_id === document),
          );
          const names: string[] = [
            ...new Set([
              ...(Array.isArray(rows) ? rows.map((row) => row.key as string) : []),
              ...(!expectedAvailable
                ? methods.flatMap((state) => state.map((item: Obj) => item.name))
                : []),
              ...outcomeDocs.flatMap((doc, methodIndex) =>
                (doc?.items ?? [])
                  .filter((item) => !expectedAvailable || !item.expected_key)
                  .map((item) =>
                    expectedAvailable ? `@extra:${methodIndex}:${item.index}` : item.name,
                  ),
              ),
              ...records.flatMap((record, index) =>
                record.outcomes?.status === 'unavailable'
                  ? methods[index].map((item: Obj) => item.name)
                  : [],
              ),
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
                    const extraMatch = /^@extra:(\d+):(\d+)$/.exec(name);
                    const extraMethodIndex = extraMatch ? Number(extraMatch[1]) : null;
                    const extraIndex = extraMatch ? Number(extraMatch[2]) : null;
                    const extraPrediction =
                      extraMethodIndex === null
                        ? undefined
                        : methods[extraMethodIndex][extraIndex!];
                    const expected = rows?.find((row) => row.key === name);
                    return (
                      <tr key={`${document}:${name}`}>
                        <th scope="row" className="text-left">
                          {extraPrediction?.name ?? name}
                        </th>
                        {expectedAvailable ? (
                          <td>{extraIndex === null ? <Value value={expected?.value} /> : '—'}</td>
                        ) : null}
                        {records.map((record, methodIndex) => {
                          if (extraMethodIndex !== null && extraMethodIndex !== methodIndex)
                            return <td key={`${record.method}:${record.condition ?? ''}`} />;
                          const documentOutcome = outcomeDocs[methodIndex];
                          const itemOutcome = documentOutcome?.items?.find((item: Obj) =>
                            extraIndex === null
                              ? expectedAvailable
                                ? item.expected_key === name
                                : item.name === name
                              : item.index === extraIndex,
                          );
                          const isMissing =
                            extraIndex === null && documentOutcome?.missing_keys.includes(name);
                          const unavailable = record.outcomes?.status === 'unavailable';
                          const prediction =
                            extraIndex !== null
                              ? methods[methodIndex][extraIndex]
                              : methods[methodIndex].find(
                                  (item: Obj) =>
                                    (itemOutcome &&
                                      item.name === itemOutcome.name &&
                                      itemOutcome.expected_key === name) ||
                                    (unavailable && item.name === name),
                                );
                          return (
                            <td key={`${record.method}:${record.condition ?? ''}`}>
                              {(!unavailable && !documentOutcome?.produced) ||
                              (unavailable && methods[methodIndex].length === 0) ? (
                                <span>No predicted state</span>
                              ) : (
                                <>
                                  <Value value={prediction?.value} missing={!prediction} />{' '}
                                  {!unavailable && itemOutcome && (
                                    <>
                                      <Outcome
                                        value={`${outcomeLabel[itemOutcome.outcome]}${itemOutcome.value_match === 'alias' ? ' · alias value' : itemOutcome.value_match === 'normalized' ? ' · normalized' : ''}`}
                                      />
                                      {itemOutcome.expected_key &&
                                        itemOutcome.name !== itemOutcome.expected_key && (
                                          <span className="ml-1 text-xs text-muted-foreground">
                                            Predicted as {itemOutcome.name}
                                          </span>
                                        )}
                                    </>
                                  )}
                                  {!unavailable && isMissing && <Outcome value="Missing" />}
                                </>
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
                    const issueOutcome = record.outcomes?.issues?.[i];
                    return (
                      <li key={i} className="flex justify-between gap-2 text-sm">
                        {issue.description ?? issue.kind}
                        {record.outcomes?.status !== 'unavailable' &&
                          issueOutcome &&
                          outcomeLabel[issueOutcome.outcome] && (
                            <Outcome value={outcomeLabel[issueOutcome.outcome]} />
                          )}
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
