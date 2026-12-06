export const methodLabels: Record<string, string> = {
  baseline_unassisted: 'LLM-only baseline',
  llm_only_baseline: 'LLM-only baseline',
  tenderdiff_policy_reviewer: 'TenderDiff · policy reviewer',
  tenderdiff_oracle_reviewer: 'TenderDiff · oracle reviewer',
  native_pdf: 'Native PDF',
  parsed_document: 'Parsed document',
};

export const methodLabel = (id: string) => methodLabels[id] ?? id;
export const methodLabelClass = (id: string) => (methodLabels[id] ? '' : 'font-mono');

export const providerLabel = (kind: string) =>
  kind === 'scripted_fake'
    ? 'Scripted fake'
    : kind === 'live_provider'
      ? 'Live provider'
      : kind.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
