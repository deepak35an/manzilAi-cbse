import { useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { formatCost, formatTokens, formatTokensCompact } from '../../lib/aiUsage'
import { cn } from '../../lib/utils'
import type { AdminAiUsagePoint } from '../../services/adminApi'

export const INPUT_COLOR = '#6366f1'
export const OUTPUT_COLOR = '#f59e0b'

type Metric = 'tokens' | 'cost'

const TimeTooltip = ({ active, payload, label, metric }: any) => {
  if (!active || !payload?.length) return null
  const p: AdminAiUsagePoint = payload[0].payload
  return (
    <div className="bg-white border border-gray-200 p-3 rounded-lg shadow-md text-xs space-y-1">
      <p className="font-semibold text-gray-400 uppercase tracking-wider">{label}</p>
      <p className="text-gray-700">
        <span className="inline-block w-2 h-2 rounded-full mr-1.5" style={{ background: INPUT_COLOR }} />
        Input: <b>{formatTokens(p.input_tokens)}</b>
      </p>
      <p className="text-gray-700">
        <span className="inline-block w-2 h-2 rounded-full mr-1.5" style={{ background: OUTPUT_COLOR }} />
        Output: <b>{formatTokens(p.output_tokens)}</b>
      </p>
      <p className="text-gray-500">Total: {formatTokens(p.total_tokens)} · {p.calls} requests</p>
      {metric === 'cost' && <p className="text-gray-900 font-bold">Est. cost: {formatCost(p.cost)}</p>}
    </div>
  )
}

/**
 * Stacked input/output usage over time. When pricing is configured the user
 * can flip to an estimated-cost view for expense analysis.
 */
export default function AiUsageTimeChart({
  series,
  costEnabled,
  height = 288,
}: {
  series: AdminAiUsagePoint[]
  costEnabled: boolean
  height?: number
}) {
  const [metric, setMetric] = useState<Metric>('tokens')
  const effective: Metric = costEnabled ? metric : 'tokens'
  const hasData = series.some((p) => p.total_tokens > 0)

  // Cost view: split cost into input/output halves using the token ratio.
  const data = series.map((p) => {
    if (effective === 'tokens') return { ...p, in_v: p.input_tokens, out_v: p.output_tokens }
    const t = p.input_tokens + p.output_tokens
    return { ...p, in_v: t ? p.cost * (p.input_tokens / t) : 0, out_v: t ? p.cost * (p.output_tokens / t) : 0 }
  })

  return (
    <div>
      {costEnabled && (
        <div className="flex justify-end mb-2">
          <div className="inline-flex rounded-lg border border-gray-200 bg-white p-0.5">
            {(['tokens', 'cost'] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMetric(m)}
                className={cn(
                  'px-3 py-1 text-xs font-semibold rounded-md transition-colors capitalize',
                  effective === m ? 'bg-primary-600 text-white' : 'text-gray-500 hover:bg-gray-50',
                )}
              >
                {m === 'tokens' ? 'Tokens' : 'Est. cost'}
              </button>
            ))}
          </div>
        </div>
      )}

      <div style={{ height }} className="w-full">
        {!hasData ? (
          <div className="h-full flex items-center justify-center text-sm text-gray-400">
            No AI usage recorded in this period.
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" vertical={false} />
              <XAxis
                dataKey="label"
                tick={{ fontSize: 10, fill: '#94a3b8', fontWeight: 500 }}
                axisLine={{ stroke: '#e2e8f0' }}
                tickLine={false}
                interval="preserveStartEnd"
                minTickGap={16}
              />
              <YAxis
                tick={{ fontSize: 10, fill: '#94a3b8', fontWeight: 500 }}
                axisLine={false}
                tickLine={false}
                tickFormatter={(v: number) => (effective === 'tokens' ? formatTokensCompact(v) : formatCost(v))}
                width={56}
              />
              <Tooltip content={<TimeTooltip metric={effective} />} cursor={{ fill: '#f8fafc' }} />
              <Legend
                iconType="circle"
                iconSize={8}
                wrapperStyle={{ fontSize: 12 }}
                formatter={(v) => (v === 'in_v' ? 'Input' : 'Output')}
              />
              <Bar dataKey="in_v" name="in_v" stackId="u" fill={INPUT_COLOR} radius={[0, 0, 0, 0]} />
              <Bar dataKey="out_v" name="out_v" stackId="u" fill={OUTPUT_COLOR} radius={[3, 3, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  )
}
