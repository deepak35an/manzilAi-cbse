import { useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import Card from '../ui/Card'
import { cn } from '../../lib/utils'
import type { OrgTopicItem } from '../../services/orgApi'

const BAR = '#7c6af7'

type MetricKey = 'average' | 'highest' | 'lowest' | 'accuracy' | 'tests'

const METRICS: { key: MetricKey; label: string; hint: string; percent: boolean }[] = [
  { key: 'average', label: 'Average score', hint: 'Mean score on tests that included this topic', percent: true },
  { key: 'highest', label: 'Highest score', hint: 'Best score recorded for this topic', percent: true },
  { key: 'lowest', label: 'Lowest score', hint: 'Lowest score recorded for this topic', percent: true },
  { key: 'accuracy', label: 'Accuracy', hint: 'Correct answers among attempted questions', percent: true },
  { key: 'tests', label: 'Test count', hint: 'Completed tests that included this topic', percent: false },
]

interface Props {
  topics: OrgTopicItem[]
}

function storedPercent(topic: OrgTopicItem): number {
  if (typeof topic.avg_score_pct === 'number') return Math.round(topic.avg_score_pct)
  return topic.avg_score <= 10
    ? Math.round(topic.avg_score * 10)
    : Math.round(Math.min(topic.avg_score, 100))
}

function metricValue(topic: OrgTopicItem, metric: MetricKey): number {
  const fallback = storedPercent(topic)
  if (metric === 'average') return fallback
  if (metric === 'highest') return Math.round(topic.highest_score ?? fallback)
  if (metric === 'lowest') return Math.round(topic.lowest_score ?? fallback)
  if (metric === 'accuracy') return Math.round(topic.accuracy ?? fallback)
  return topic.test_count ?? 0
}

export default function TopicScoreChart({ topics }: Props) {
  const [metric, setMetric] = useState<MetricKey>('average')
  const selected = METRICS.find((item) => item.key === metric) ?? METRICS[0]

  const data = useMemo(
    () =>
      topics.map((topic) => ({
        topic: topic.topic,
        value: metricValue(topic, metric),
        tests: topic.test_count ?? 0,
      })),
    [topics, metric],
  )

  const maxValue = data.reduce((max, row) => Math.max(max, row.value), 0)
  const crowded = data.length > 6

  return (
    <Card className="p-5 sm:p-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2 className="text-base font-semibold text-gray-900">Topic-wise Performance Overview</h2>
          <p className="text-sm text-gray-400 mt-0.5">{selected.hint}</p>
        </div>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Topic metric">
          {METRICS.map((item) => {
            const active = item.key === metric
            return (
              <button
                key={item.key}
                type="button"
                aria-pressed={active}
                onClick={() => setMetric(item.key)}
                className={cn(
                  'px-3 py-1.5 rounded-full text-xs font-semibold border transition-colors',
                  active
                    ? 'bg-violet-600 text-white border-violet-600'
                    : 'bg-white text-gray-600 border-gray-200 hover:border-violet-300 hover:text-violet-700',
                )}
              >
                {item.label}
              </button>
            )
          })}
        </div>
      </div>

      {data.length > 0 ? (
        <div className={cn('mt-4', crowded ? 'h-80' : 'h-72')}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} barSize={data.length > 10 ? 22 : 42} margin={{ top: 8, right: 8, left: -12, bottom: crowded ? 24 : 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" vertical={false} />
              <XAxis
                dataKey="topic"
                tick={{ fontSize: 12, fill: '#64748b' }}
                axisLine={false}
                tickLine={false}
                interval={0}
                angle={crowded ? -32 : 0}
                textAnchor={crowded ? 'end' : 'middle'}
                height={crowded ? 72 : 30}
                tickFormatter={(value: string) => (value.length > 18 ? `${value.slice(0, 16)}…` : value)}
              />
              {selected.percent ? (
                <YAxis
                  domain={[0, 100]}
                  ticks={[0, 25, 50, 75, 100]}
                  tick={{ fontSize: 12, fill: '#94a3b8' }}
                  axisLine={false}
                  tickLine={false}
                />
              ) : (
                <YAxis
                  allowDecimals={false}
                  domain={[0, Math.max(4, Math.ceil(maxValue * 1.15))]}
                  tick={{ fontSize: 12, fill: '#94a3b8' }}
                  axisLine={false}
                  tickLine={false}
                />
              )}
              <Tooltip
                cursor={{ fill: '#f8fafc' }}
                contentStyle={{
                  borderRadius: '12px',
                  fontSize: '13px',
                  border: '1px solid #e2e8f0',
                  boxShadow: '0 4px 12px rgba(0,0,0,0.08)',
                }}
                formatter={(value) => {
                  const shown = Number(value ?? 0)
                  if (!selected.percent) {
                    return [`${shown} test${shown === 1 ? '' : 's'}`, selected.label]
                  }
                  return [`${shown}%`, selected.label]
                }}
              />
              <Bar dataKey="value" fill={BAR} radius={[8, 8, 0, 0]} name={selected.label} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      ) : (
        <div className="h-64 flex items-center justify-center text-sm text-gray-400">
          No test data yet
        </div>
      )}
    </Card>
  )
}
