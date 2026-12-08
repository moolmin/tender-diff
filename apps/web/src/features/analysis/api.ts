import { ApiError, apiFetch, tenderPath } from '@/lib/api/client';
import { isRecord as obj } from '@/lib/utils';
import type { Analysis } from './types';

export const analysisKeys = { prefix: (t: string) => ['tenders', t, 'analysis'] as const };
const strings = (x: unknown) => Array.isArray(x) && x.every((item) => typeof item === 'string');
// A change concerns exactly one stable requirement or one accepted-fact lineage.
const subject = (x: Record<string, unknown>) =>
  typeof x.requirement_id === 'string'
    ? x.fact_lineage_id === undefined
    : x.requirement_id === null && typeof x.fact_lineage_id === 'string';
const coverage = (x: unknown) =>
  obj(x) && ['complete', 'incomplete', 'unknown'].includes(String(x.status)) && strings(x.reasons);
const event = (x: unknown) =>
  obj(x) &&
  [
    'change_id',
    'operation_id',
    'source_document_id',
    'from_state_id',
    'to_state_id',
    'revision_id',
  ].every((k) => typeof x[k] === 'string') &&
  subject(x) &&
  ['add', 'update', 'remove'].includes(String(x.operation)) &&
  (x.previous_revision_id === null || typeof x.previous_revision_id === 'string') &&
  strings(x.evidence_ids) &&
  (x.comparison_reason === null || typeof x.comparison_reason === 'string');
const finding = (x: unknown) =>
  obj(x) &&
  [
    'finding_id',
    'operation_id',
    'source_document_id',
    'from_state_id',
    'to_state_id',
    'application_status',
    'semantic_status',
    'comparison_reason',
    'materiality',
    'materiality_reason',
  ].every((k) => typeof x[k] === 'string') &&
  subject(x) &&
  ['add', 'update', 'remove'].includes(String(x.operation)) &&
  ['applied', 'proposed', 'rejected', 'unknown'].includes(String(x.application_status)) &&
  ['same', 'different', 'undetermined', 'not_applicable'].includes(String(x.semantic_status)) &&
  ['material', 'non_material', 'undetermined'].includes(String(x.materiality)) &&
  (x.category === null || typeof x.category === 'string') &&
  strings(x.evidence_ids) &&
  strings(x.revision_ids) &&
  (x.superseded_by_finding_id === null || typeof x.superseded_by_finding_id === 'string');
const issue = (x: unknown) =>
  obj(x) &&
  ['id', 'tender_id', 'kind', 'description'].every((k) => typeof x[k] === 'string') &&
  strings(x.source_document_ids) &&
  strings(x.evidence_ids) &&
  (x.operation_id === null || typeof x.operation_id === 'string') &&
  (x.resolved_at === null || typeof x.resolved_at === 'string');
const proposalItem = (x: unknown) => {
  if (!obj(x)) return false;
  const proposal = x.proposal;
  return (
    ['identity', 'run_id', 'source_document_id'].every((k) => typeof x[k] === 'string') &&
    typeof x.proposal_index === 'number' &&
    x.application_status === 'unknown' &&
    x.review_status === 'unknown' &&
    obj(proposal) &&
    ['add', 'update', 'remove', 'clarify', 'unresolved'].includes(String(proposal.intent)) &&
    typeof proposal.category === 'string' &&
    [
      'target_description',
      'section_hint',
      'target_quote',
      'previous_value',
      'proposed_value',
      'issue',
    ].every((k) => proposal[k] === null || typeof proposal[k] === 'string') &&
    Array.isArray(proposal.evidence) &&
    proposal.evidence.every(
      (e) =>
        obj(e) &&
        (e.page_number === null || typeof e.page_number === 'number') &&
        (e.quote === null || typeof e.quote === 'string'),
    )
  );
};
function invalid(): never {
  throw new ApiError(200, 'invalid_response', 'The analysis response body is invalid.');
}
export async function analyze(
  t: string,
  from: string,
  to: string,
  runs: string[],
): Promise<Analysis> {
  const x: unknown = await apiFetch(`${tenderPath(t)}/analysis`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      baseline_state_id: from,
      target_state_id: to,
      ...(runs.length ? { proposal_artifact_run_ids: runs } : {}),
    }),
  });
  const summary = obj(x) && obj(x.summary) ? x.summary : {};
  if (
    !obj(x) ||
    x.tender_id !== t ||
    x.baseline_state_id !== from ||
    x.target_state_id !== to ||
    !Array.isArray(x.applied_revision_events) ||
    !x.applied_revision_events.every(event) ||
    !Array.isArray(x.findings) ||
    !x.findings.every(finding) ||
    !obj(x.summary) ||
    !obj(summary.coverage) ||
    !coverage(summary.coverage) ||
    !obj(summary.reference) ||
    typeof summary.reference.summary_id !== 'string' ||
    !(
      summary.reference.findings === null ||
      (obj(summary.reference.findings) && strings(summary.reference.findings.finding_ids))
    ) ||
    !strings(summary.review_issue_ids) ||
    !['finding_count', 'material_count', 'non_material_count', 'undetermined_count'].every(
      (k) => typeof summary[k] === 'number',
    ) ||
    typeof summary.text !== 'string' ||
    !Array.isArray(summary.descriptions) ||
    !summary.descriptions.every(
      (d) =>
        obj(d) &&
        typeof d.finding_id === 'string' &&
        typeof d.text === 'string' &&
        strings(d.evidence_ids),
    ) ||
    !Array.isArray(x.actions) ||
    !x.actions.every(
      (a) =>
        obj(a) &&
        typeof a.text === 'string' &&
        ['current', 'historical'].includes(String(a.scope)) &&
        obj(a.reference) &&
        typeof a.reference.action_id === 'string' &&
        strings(a.reference.issue_ids) &&
        (a.reference.findings === null ||
          (obj(a.reference.findings) && strings(a.reference.findings.finding_ids))),
    ) ||
    !Array.isArray(x.current_issues) ||
    !x.current_issues.every(issue) ||
    !Array.isArray(x.current_coverage) ||
    !x.current_coverage.every(
      (c) =>
        obj(c) &&
        typeof c.source_document_id === 'string' &&
        ['complete', 'incomplete', 'unknown'].includes(String(c.status)) &&
        (c.reason === null || typeof c.reason === 'string') &&
        strings(c.unresolved_reference_ids),
    ) ||
    !coverage(x.historical_issue_coverage) ||
    !coverage(x.historical_document_coverage) ||
    !obj(x.proposal_selection) ||
    !['selected', 'not_requested'].includes(String(x.proposal_selection.status)) ||
    !Array.isArray(x.proposal_selection.items) ||
    !x.proposal_selection.items.every(proposalItem) ||
    typeof x.baseline_version !== 'number' ||
    typeof x.target_version !== 'number' ||
    !['current', 'historical'].includes(String(x.finding_scope))
  )
    invalid();
  return x as Analysis;
}
