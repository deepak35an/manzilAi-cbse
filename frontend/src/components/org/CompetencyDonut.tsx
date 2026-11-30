import { Cell, Pie, PieChart, ResponsiveContainer } from 'recharts'
import Card from '../ui/Card'
import type { CompetencyDistribution } from '../../services/orgApi'

const BANDS: { key: keyof CompetencyDistribution; name: string; color: string }[] = [
  { key: 'beginner', name: 'Beginner', color: '#ef4444' },
  { key: 'intermediate', name: 'Intermediate', color: '#f97316' },
  { key: 'advanced', name: 'Advanced', color: '#22c55e' },
  { key: 'expert', name: 'Expert', color: '#3b82f6' },
]

interface Props {
  data: CompetencyDistribution
}

export default function CompetencyDonut({ data }: Props) {
  const slices = BANDS.map((band) => ({
    name: band.name,
    value: data[band.key] || 0,
    color: band.color,
  }))
  const total = slices.reduce((sum, slice) => sum + slice.value, 0)
  const plotted = slices.filter((slice) => slice.value > 0)

  return (
    <Card className="p-5 sm:p-6 h-full">
      <h2 className="text-base font-semibold text-gray-900">Competency Distribution</h2>
      <p className="text-sm text-gray-400 mt-0.5 mb-2">Student skill levels</p>
      {total > 0 ? (
        <div className="flex flex-col items-center">
          <div className="h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={plotted}
                  dataKey="value"
                  nameKey="name"
                  innerRadius="62%"
                  outerRadius="82%"
                  paddingAngle={2}
                  stroke="none"
                >
                  {plotted.map((slice) => (
                    <Cell key={slice.name} fill={slice.color} />
                  ))}
                </Pie>
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div className="grid grid-cols-2 gap-x-6 gap-y-2 w-full max-w-xs mt-1">
            {slices.map((slice) => (
              <div key={slice.name} className="flex items-center gap-2 text-sm text-gray-600">
                <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: slice.color }} />
                <span className="truncate">{slice.name}</span>
                <span className="ml-auto font-semibold text-gray-900 tabular-nums">{slice.value}</span>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="h-64 flex items-center justify-center text-sm text-gray-400">
          No test data yet
        </div>
      )}
    </Card>
  )
}
