/** Shared helpers for showing LLM token usage. */

export const FEATURE_LABELS: Record<string, string> = {
  grading: 'Answer grading',
  summary: 'Test summaries',
  performance_report: 'Performance reports',
  study_plan: 'Study plans',
  question_generation: 'Question bank generation',
  job: 'Job readiness',
  other: 'Other',
}

export const featureLabel = (feature: string) => FEATURE_LABELS[feature] ?? feature

/** 1234567 -> "1,234,567" */
export const formatTokens = (n: number) => new Intl.NumberFormat('en-IN').format(n || 0)

/** 1_250_000 -> "1.25M", 18_400 -> "18.4K", 950 -> "950" (for compact cards). */
export const formatTokensCompact = (n: number) => {
  const v = n || 0
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(2).replace(/\.?0+$/, '')}M`
  if (v >= 1_000) return `${(v / 1_000).toFixed(1).replace(/\.0$/, '')}K`
  return String(v)
}

/** 0.0042 -> "$0.0042", 12.5 -> "$12.50" (USD estimate). */
export const formatCost = (n: number) => {
  const v = n || 0
  if (v === 0) return '$0.00'
  return `$${v.toFixed(v < 1 ? 4 : 2)}`
}

export const USAGE_PERIODS: { label: string; days: number }[] = [
  { label: '7 days', days: 7 },
  { label: '30 days', days: 30 },
  { label: '90 days', days: 90 },
  { label: 'All time', days: 0 },
]
