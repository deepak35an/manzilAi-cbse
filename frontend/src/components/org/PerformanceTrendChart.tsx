import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import Card from '../ui/Card'
import type { PerformanceTrendPoint } from '../../services/orgApi'

const STROKE = '#7c3aed'

interface Props {
  data: PerformanceTrendPoint[]
}

export default function PerformanceTrendChart({ data }: Props) {
  const hasData = data.some((point) => point.avg_score > 0)

  return (
    <Card className="p-5 sm:p-6 h-full">
      <h2 className="text-base font-semibold text-gray-900">Average Performance Trend</h2>
      <p className="text-sm text-gray-400 mt-0.5 mb-4">Monthly average scores across all tests</p>
      {hasData ? (
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" vertical={false} />
              <XAxis
                dataKey="month"
                tick={{ fontSize: 12, fill: '#94a3b8' }}
                axisLine={false}
                tickLine={false}
              />
              <YAxis
                domain={[0, 100]}
                ticks={[0, 25, 50, 75, 100]}
                tick={{ fontSize: 12, fill: '#94a3b8' }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip
                contentStyle={{
                  borderRadius: '12px',
                  fontSize: '13px',
                  border: '1px solid #e2e8f0',
                  boxShadow: '0 4px 12px rgba(0,0,0,0.08)',
                }}
                formatter={(value: number) => [`${value}%`, 'Avg score']}
              />
              <Line
                type="monotone"
                dataKey="avg_score"
                stroke={STROKE}
                strokeWidth={2.5}
                dot={{ r: 4, fill: STROKE, strokeWidth: 0 }}
                activeDot={{ r: 6 }}
              />
            </LineChart>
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
