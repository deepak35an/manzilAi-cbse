import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import Card from '../ui/Card'
import type { OrgTopicItem } from '../../services/orgApi'

const BAR = '#7c6af7'

interface Props {
  topics: OrgTopicItem[]
}

export default function TopicScoreChart({ topics }: Props) {
  const data = topics.slice(0, 8).map((topic) => ({
    topic: topic.topic,
    score: topic.avg_score <= 10 ? Math.round(topic.avg_score * 10) : Math.round(Math.min(topic.avg_score, 100)),
    attempts: topic.attempts,
  }))

  return (
    <Card className="p-5 sm:p-6">
      <h2 className="text-base font-semibold text-gray-900">Topic-wise Performance Overview</h2>
      <p className="text-sm text-gray-400 mt-0.5 mb-4">Average scores and test count by topic</p>
      {data.length > 0 ? (
        <div className="h-72">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} barSize={42} margin={{ top: 8, right: 8, left: -12, bottom: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" vertical={false} />
              <XAxis
                dataKey="topic"
                tick={{ fontSize: 12, fill: '#64748b' }}
                axisLine={false}
                tickLine={false}
                interval={0}
                tickFormatter={(value: string) => (value.length > 16 ? `${value.slice(0, 14)}…` : value)}
              />
              <YAxis
                domain={[0, 100]}
                ticks={[0, 25, 50, 75, 100]}
                tick={{ fontSize: 12, fill: '#94a3b8' }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip
                cursor={{ fill: '#f8fafc' }}
                contentStyle={{
                  borderRadius: '12px',
                  fontSize: '13px',
                  border: '1px solid #e2e8f0',
                  boxShadow: '0 4px 12px rgba(0,0,0,0.08)',
                }}
                formatter={(value, _name, item) => {
                  const attempts = Number((item as { payload?: { attempts?: number } })?.payload?.attempts ?? 0)
                  return [`${value}% · ${attempts} attempt${attempts === 1 ? '' : 's'}`, 'Avg score']
                }}
              />
              <Bar dataKey="score" fill={BAR} radius={[8, 8, 0, 0]} />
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
