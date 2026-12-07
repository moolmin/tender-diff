/* eslint-disable @typescript-eslint/no-explicit-any -- The 9.7 artifact payload retains dynamic nested prediction shapes. */
import { LineageMarker, SectionHeader } from '@/components/workspace';
import type { CaseRecord } from '../types';
import { methodLabel, methodLabelClass } from './labels';
import { formatMetricValue } from './format';
import {
  Evidence,
  Execution,
  Operations,
  Outcome,
  RawDetails,
  Value,
  candidates,
  outcomeLabel,
  outcomeReason,
  recordMethodLabel,
} from './CaseRecordDetails';
import type { Obj } from './CaseRecordDetails';

export function Extraction({ data }: { data: any }) {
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
      {records.map(
        (record, index) =>
          record.outcomes?.status === 'unavailable' && (
            <p key={index} className="text-sm text-muted-foreground">
              {recordMethodLabel(record)}: Outcome unavailable (
              {outcomeReason(record.outcomes.reason ?? 'reason unavailable')})
            </p>
          ),
      )}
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
                          const record = groupedRecords[0];
                          const localIndex = expected
                            .slice(0, rowIndex)
                            .filter(
                              (candidate: Obj) => candidate.collection === item.collection,
                            ).length;
                          const itemOutcome = record?.outcomes?.expected_items?.find(
                            (outcome) =>
                              outcome.collection === item.collection &&
                              outcome.index === localIndex,
                          );
                          const matchedPrediction = record?.outcomes?.predicted_items?.find(
                            (outcome) =>
                              outcome.expected?.collection === item.collection &&
                              outcome.expected != null &&
                              outcome.expected.index === localIndex,
                          );
                          const prediction = matchedPrediction
                            ? record?.prediction?.[matchedPrediction.collection]?.[
                                matchedPrediction.index
                              ]
                            : undefined;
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
                                  {record?.outcomes?.status === 'unavailable'
                                    ? null
                                    : !['metadata', 'requirements', 'instructions'].includes(
                                          item.collection,
                                        )
                                      ? 'Not scored per item'
                                      : itemOutcome &&
                                        outcomeLabel[itemOutcome.outcome] && (
                                          <Outcome value={outcomeLabel[itemOutcome.outcome]} />
                                        )}
                                </td>
                              )}
                            </tr>
                          );
                        })}
                      {expectedAvailable &&
                        (groupedRecords[0]?.outcomes?.predicted_items ?? [])
                          .filter(
                            (item) => item.outcome === 'extra' || item.outcome === 'duplicate',
                          )
                          .map((item) => {
                            const prediction =
                              groupedRecords[0]?.prediction?.[item.collection]?.[item.index];
                            return (
                              <tr key={`${item.collection}:${item.index}`}>
                                <th scope="row" className="text-left">
                                  {prediction?.name ?? prediction?.key ?? item.collection}
                                </th>
                                <td>—</td>
                                <td>
                                  <Value value={prediction?.extracted_value ?? prediction?.value} />
                                </td>
                                <td>{prediction?.status ?? 'Not recorded'}</td>
                                <td>
                                  {outcomeLabel[item.outcome] && (
                                    <Outcome value={outcomeLabel[item.outcome]} />
                                  )}
                                </td>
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
