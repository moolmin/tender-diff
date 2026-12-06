import type { MetricResponse, MetricValue } from '../types';

export function formatMetricValue(
  metric: MetricValue | MetricResponse | number | null | undefined,
) {
  if (metric == null) return 'n/a';
  if (metric === 'not_applicable') return 'Not applicable';
  if (typeof metric === 'number') return `${(metric * 100).toFixed(1)}%`;
  const valueObject = metric as {
    micro?: MetricResponse;
    value?: number | null;
    numerator?: number | null;
    denominator?: number | null;
  };
  const micro = valueObject.micro ?? valueObject;
  const value = micro.value ?? null;
  const fraction =
    micro.numerator != null && micro.denominator != null
      ? ` ${micro.numerator}/${micro.denominator}`
      : '';
  return `${value == null ? 'n/a' : `${(value * 100).toFixed(1)}%`}${fraction}`;
}
