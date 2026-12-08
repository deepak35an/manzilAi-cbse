import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Sparkles } from 'lucide-react'
import Card from '../ui/Card'
import Spinner from '../ui/Spinner'
import { getOrgStudentAiUsage } from '../../services/orgApi'
import { featureLabel, formatTokens, USAGE_PERIODS } from '../../lib/aiUsage'
import { cn, formatDateTime } from '../../lib/utils'

/** One student's AI context-length usage (input / output tokens) for the org admin. */
export default function StudentAiUsageCard({ studentId }: { studentId: string }) {
  const [days, setDays] = useState<number>(30)

  const { data, isLoading, isError } = useQuery({
    queryKey: ['org-student-ai-usage', studentId, days],
    queryFn: () => getOrgStudentAiUsage(studentId, days),
    enabled: !!studentId,
  })

  const stats = [
    { label: 'Input tokens', value: data?.totals.input_tokens },
    { label: 'Output tokens', value: data?.totals.output_tokens },
    { label: 'Total tokens', value: data?.totals.total_tokens },
    { label: 'Requests', value: data?.totals.calls },
  ]

  return (
    <Card className="p-6 shadow-sm space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-xl bg-primary-100 flex items-center justify-center text-primary-600">
            <Sparkles className="w-4 h-4" />
          </div>
          <div>
            <h2 className="font-bold text-gray-900 text-base">AI Usage</h2>
            <p className="text-xs text-gray-500">Context length used by this student</p>
          </div>
        </div>

        <div className="inline-flex rounded-xl border border-gray-200 bg-white p-1">
          {USAGE_PERIODS.map((p) => (
            <button
              key={p.days}
              type="button"
              onClick={() => setDays(p.days)}
              className={cn(
                'px-2.5 py-1 text-xs font-semibold rounded-lg transition-colors',
                days === p.days ? 'bg-primary-600 text-white' : 'text-gray-600 hover:bg-gray-50',
              )}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {isLoading ? (
        <div className="flex justify-center py-8"><Spinner /></div>
      ) : isError || !data ? (
        <p className="text-sm text-gray-400 text-center py-6">Couldn't load AI usage.</p>
      ) : (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {stats.map((s) => (
              <div key={s.label} className="rounded-xl bg-gray-50 border border-gray-100 p-3">
                <p className="text-[10px] font-semibold text-gray-400 uppercase tracking-wide">{s.label}</p>
                <p className="text-lg font-extrabold text-gray-900 mt-0.5 tabular-nums">{formatTokens(s.value ?? 0)}</p>
              </div>
            ))}
          </div>

          {data.by_feature.length === 0 ? (
            <p className="text-sm text-gray-400 text-center py-4">No AI usage in this period.</p>
          ) : (
            <>
              <div>
                <h3 className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-2">By feature</h3>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-xs text-gray-400 uppercase tracking-wide">
                        <th className="text-left font-semibold py-1.5">Feature</th>
                        <th className="text-right font-semibold py-1.5">Input</th>
                        <th className="text-right font-semibold py-1.5">Output</th>
                        <th className="text-right font-semibold py-1.5">Total</th>
                        <th className="text-right font-semibold py-1.5">Req</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-50">
                      {data.by_feature.map((f) => (
                        <tr key={f.feature}>
                          <td className="py-2 font-medium text-gray-700">{featureLabel(f.feature)}</td>
                          <td className="py-2 text-right tabular-nums text-gray-600">{formatTokens(f.input_tokens)}</td>
                          <td className="py-2 text-right tabular-nums text-gray-600">{formatTokens(f.output_tokens)}</td>
                          <td className="py-2 text-right tabular-nums font-semibold text-gray-900">{formatTokens(f.total_tokens)}</td>
                          <td className="py-2 text-right tabular-nums text-gray-600">{f.calls}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div>
                <h3 className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-2">Latest requests</h3>
                <div className="space-y-1.5">
                  {data.recent.slice(0, 8).map((r, i) => (
                    <div
                      key={`${r.created_at}-${i}`}
                      className="flex flex-wrap items-center justify-between gap-x-4 text-xs text-gray-500 py-1"
                    >
                      <span className="font-medium text-gray-700">{featureLabel(r.feature)}</span>
                      <span className="tabular-nums">
                        {formatTokens(r.input_tokens)} in · {formatTokens(r.output_tokens)} out
                      </span>
                      <span>{formatDateTime(`${r.created_at}Z`)}</span>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}

          <Link
            to="/org/ai-usage"
            className="block text-center text-sm font-bold text-primary-700 hover:text-primary-800"
          >
            View usage for all students &gt;
          </Link>
        </>
      )}
    </Card>
  )
}
